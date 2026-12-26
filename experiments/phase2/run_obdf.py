"""Phases 3-4: HDN (protocol v1 through Central) against OBDF (Ontop on Dremio over the same DuckDB data, same ontology).
Runs INSIDE the Central container:

    python /tmp/p2/run_obdf.py --dir /tmp/p2 --out /tmp/obdf_base_x100.json --sites A,B,C --obdf http://ep-obdf:8080 --repeat 10

For each query, both systems answer the same SPARQL text; the answers are compared with the independent oracle (equal
answers are what makes the comparison fair). Latency is the wall time of the call, warm-up runs unrecorded, systems
interleaved so a drift of the machine's load touches both alike. Data leaving the sites:

  HDN   tuples and bytes of the answers the sites send to Central: ``bytes`` = the HTTP bodies as received (they include the
        plan, a fixed cost of about 2 KB per site), ``payload_bytes`` = the tuple pool and memberships alone (the data).
  OBDF  rows and bytes Dremio reads from the sites' DuckDB sources for the query (Dremio's job details: stats.inputRecords,
        stats.inputBytes), measured in one extra, untimed run per query. The sources are embedded DuckDB files, so there is no
        network hop to count: the scan figures are what the virtualization layer pulls out of each site's database. Dremio's
        byte figure is the in-memory (Arrow) size of those rows, not a wire size: compare tuples first, bytes with that caveat.
"""
import argparse
import json
import os
import re
import statistics as st
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--sites", required=True)
ap.add_argument("--obdf", default="http://ep-obdf:8080")
ap.add_argument("--dremio", default="http://dremio:9047")
ap.add_argument("--repeat", type=int, default=10)
ap.add_argument("--warmup", type=int, default=2)
ap.add_argument("--only", default="")
ap.add_argument("--no-oracle", action="store_true", help="use OBDF's answer as the reference (the oracle is too slow on the scaled federations)")
ap.add_argument("--query-timeout", type=float, default=0, help="seconds: a query whose first run is slower is measured once and not repeated")
ap.add_argument("--skip", default="", help="ids of queries to leave out, comma separated")
ap.add_argument("--oracle-cache", default="", help="JSON file with the oracle's answers (default: in Central's state volume)")
a = ap.parse_args()
APP = os.environ.get("HDN_APP", "/app")
os.chdir(APP)
sys.path.insert(0, APP)
sys.path.insert(0, a.dir)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "centralproject.settings")
import django   # noqa: E402

django.setup()
import oracle   # noqa: E402
from catalogapp.dispatch import dispatch_detailed   # noqa: E402
from catalogapp.models import Endpoint   # noqa: E402
from catalogapp.v1 import run_v1   # noqa: E402

BASE = "urn:npd:"
SITE_SEG = re.compile(r"^[A-Z]:(?=wellbore/)")      # OBDF's IRIs have no site segment (see obdf_files.py)


def plain(cell):
    if cell is None:
        return None
    v = cell["value"]
    if cell["type"] == "uri":
        return v[len(BASE):] if v.startswith(BASE) else v
    dt = cell.get("datatype", "")
    if dt.endswith(("#integer", "#int", "#long", "#short", "#nonNegativeInteger", "#positiveInteger")):
        return int(v)
    if dt.endswith(("#decimal", "#double", "#float")):
        return float(v)
    if dt.endswith("#boolean"):
        return v == "true"
    return v


def canon(rows):
    if rows is None:
        return None
    return oracle.norm_rows([[SITE_SEG.sub("", x) if isinstance(x, str) else x for x in r] for r in rows])


def v1_rows(result):
    if result is None:
        return None
    if result["form"] == "ASK":
        return [[]] if result["boolean"] else []
    order = sorted(range(len(result["vars"])), key=lambda i: result["vars"][i])     # SELECT * lists the columns in an order of its own
    rows = []
    for r in result["rows"]:
        rows += [[plain(r["cells"][i]) for i in order]] * r["count"]
    return rows


def sparql_json_rows(data):
    if "boolean" in data:
        return [[]] if data["boolean"] else []
    head = sorted(data.get("head", {}).get("vars", []))
    return [[plain(b.get(v)) for v in head] for b in data.get("results", {}).get("bindings", [])]


fed = json.loads((Path(a.dir) / "federation.json").read_text(encoding="utf-8"))
queries = json.loads((Path(a.dir) / "queries.json").read_text(encoding="utf-8"))
if a.only:
    queries = [q for q in queries if q["id"] in a.only.split(",")]
if a.skip:
    queries = [q for q in queries if q["id"] not in a.skip.split(",")]
site_eps = [Endpoint.objects.get(name=n) for n in a.sites.split(",")]


def one_v1(sparql):
    got = []

    def dispatch(fields, accept=None):
        got[:] = dispatch_detailed(fields, accept, endpoints=site_eps)
        return got
    t0 = time.monotonic()
    run = run_v1(sparql, local_views=False, dispatch=dispatch)
    wall = (time.monotonic() - t0) * 1000
    ex = run.explain
    payload = sum(len(json.dumps(r.data.get("tuple_pool"))) + len(json.dumps(r.data.get("memberships")))
                  for r in got if isinstance(r.data, dict) and "tuple_pool" in r.data)
    return {"wall_ms": round(wall, 1), "error": run.error, "bytes": sum(r.bytes for r in got), "payload_bytes": payload,
            "tuples": sum(e["tuples"] for e in ex["endpoints"]),
            "central_ms": ex["timings"],
            "endpoints": [{"name": e["name"], "bytes": e["bytes"], "tuples": e["tuples"], "status": e["status"],
                           "elapsed_ms": e["elapsed_ms"]}
                          for e in ex["endpoints"]]}, v1_rows(run.result)


def one_obdf(sparql):
    t0 = time.monotonic()
    req = urllib.request.Request(a.obdf + "/sparql", data=urllib.parse.urlencode({"query": sparql}).encode(),
                                 headers={"Accept": "application/sparql-results+json"})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            body = r.read()
        rows, err = sparql_json_rows(json.loads(body)), None
    except Exception as e:   # noqa: BLE001
        body, rows, err = b"", None, str(e)[:300]
    return {"wall_ms": round((time.monotonic() - t0) * 1000, 1), "error": err, "answer_bytes": len(body)}, rows


# --- what Dremio read from the sites -------------------------------------------------------------------------------

def dremio(method, path, body=None, token=None):
    req = urllib.request.Request(a.dremio + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"_dremio{token}" if token else "_dremionull"})
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read()
    return json.loads(raw) if raw else {}


TOKEN = dremio("POST", "/apiv2/login", {"userName": "hdnadmin", "password": os.environ["DREMIO_PASSWORD"]})["token"]


def jdbc_job_ids():
    """Ids of the jobs Ontop sent to Dremio over JDBC (the job listing of the UI; the REST jobs of the set-up are of another type)."""
    listing = dremio("GET", "/apiv2/jobs-listing/v1.0?limit=500&sort=st&order=DESCENDING", token=TOKEN)
    return [j["id"] for j in listing.get("jobs", []) if j.get("queryType") == "JDBC"]


def job_stats(jid):
    return dremio("GET", f"/apiv2/job/{jid}/details?detailLevel=2&attempt=0", token=TOKEN).get("stats") or {}


def scanned_by_one_run(sparql):
    """Rows and bytes the sources delivered to Dremio for one run of the query: the input of the JDBC jobs the run caused."""
    before = set(jdbc_job_ids())
    one_obdf(sparql)
    seen, totals = None, None
    for _ in range(30):                     # the job record is complete a little after the answer
        time.sleep(0.5)
        new = [j for j in jdbc_job_ids() if j not in before]
        stats = [job_stats(j) for j in new]
        totals = {"jobs": len(new), "rows_scanned": sum(int(x.get("inputRecords") or 0) for x in stats),
                  "bytes_scanned": sum(int(x.get("inputBytes") or 0) for x in stats),
                  "rows_returned": sum(int(x.get("outputRecords") or 0) for x in stats)}
        if new and totals == seen:          # unchanged over two polls
            break
        seen = totals
    return totals


def med(runs, key):
    vals = [r[key] for r in runs if r.get(key) is not None]
    return st.median(vals) if vals else None


out = []
def log(msg):
    print(f"   .. {msg}", file=sys.stderr, flush=True)


# The oracle's answer to a query on a federation never changes, and on the large federation some queries take it very long
# (three wellbores per company: millions of combinations): it is computed once and kept, keyed by the query text.
no_oracle = a.no_oracle or bool(fed.get("scaled_from"))     # the scaled federations carry no rows: nothing for the oracle
slug = "".join(ch if ch.isalnum() else "_" for ch in fed["name"])
cache_file = Path(a.oracle_cache or f"{APP}/state/oracle_cache_{slug}.json")
try:
    cache = json.loads(cache_file.read_text(encoding="utf-8"))
except (OSError, ValueError):
    cache = {}


def oracle_answer(q):
    hit = cache.get(q["id"])
    if hit and hit["sparql"] == q["sparql"]:
        log(f"{q['id']}: oracle answer from the cache ({len(hit['rows'])} rows)")
        return hit["rows"]
    rows = oracle.global_answer(fed, q["query"], True)
    try:
        json.dumps(rows)
        cache[q["id"]] = {"sparql": q["sparql"], "rows": rows}
        cache_file.write_text(json.dumps(cache), encoding="utf-8")
    except (TypeError, OSError) as exc:
        log(f"oracle answer not cached: {exc}")
    return rows


for q in queries:
    t_q = time.monotonic()
    glob = None if no_oracle else canon(oracle_answer(q))
    if glob is not None:
        log(f"{q['id']}: oracle {time.monotonic() - t_q:.1f} s, {len(glob)} rows")
    rec = {"v1": [], "obdf": []}
    last = {}
    for i in range(a.warmup + a.repeat):
        r1, rows1 = one_v1(q["sparql"])
        log(f"{q['id']}: run {i + 1} HDN {r1['wall_ms']:.0f} ms (Central {r1['central_ms'].get('algebra_ms')} ms algebra, {r1['central_ms'].get('expanded_rows')} rows)")
        r2, rows2 = one_obdf(q["sparql"])
        log(f"{q['id']}: run {i + 1} OBDF {r2['wall_ms']:.0f} ms")
        last = {"v1": canon(rows1), "obdf": canon(rows2)}
        if i >= a.warmup:
            rec["v1"].append(r1)
            rec["obdf"].append(r2)
        if a.query_timeout and max(r1["wall_ms"], r2["wall_ms"]) > a.query_timeout * 1000:
            if i < a.warmup:                                  # keep the slow run as the one measurement
                rec["v1"].append(r1)
                rec["obdf"].append(r2)
            log(f"{q['id']}: first run slower than {a.query_timeout:.0f} s, not repeated")
            break
    if glob is None:
        glob = last["obdf"]          # the reference is OBDF's own answer; HDN must equal it
    scan = scanned_by_one_run(q["sparql"])
    item = {"id": q["id"], "title": q["title"], "category": q["category"], "global_rows": len(glob),
            "v1": {"equal_to_global": last["v1"] == glob, "median_wall_ms": med(rec["v1"], "wall_ms"),
                   "tuples": rec["v1"][-1]["tuples"], "bytes": med(rec["v1"], "bytes"),
                   "payload_bytes": med(rec["v1"], "payload_bytes"), "runs": rec["v1"]},
            "obdf": {"equal_to_global": last["obdf"] == glob, "median_wall_ms": med(rec["obdf"], "wall_ms"),
                     "tuples": scan["rows_scanned"], "bytes": scan["bytes_scanned"], "scan": scan,
                     "errors": [r["error"] for r in rec["obdf"] if r["error"]][:1], "runs": rec["obdf"]},
            "obdf_equal_to_v1": last["obdf"] == last["v1"]}
    out.append(item)
    print(f"{q['id']:36s} HDN {item['v1']['median_wall_ms']:>7.0f} ms {item['v1']['tuples']:>6} tup {item['v1']['bytes']:>8.0f} B ({item['v1']['payload_bytes']:.0f} data) "
          f"{str(item['v1']['equal_to_global']):5s} | OBDF {item['obdf']['median_wall_ms']:>7.0f} ms {scan['rows_scanned']:>6} rows "
          f"{scan['bytes_scanned']:>8} B {str(item['obdf']['equal_to_global']):5s}", flush=True)
Path(a.out).write_text(json.dumps({"federation": fed["name"], "sites": a.sites, "repeat": a.repeat, "warmup": a.warmup,
                                   "reference": "obdf" if no_oracle else "oracle", "queries": out}, ensure_ascii=False), encoding="utf-8")
ok = lambda m: sum(1 for x in out if x[m]["equal_to_global"])   # noqa: E731
print(f"equal to the global answer: HDN {ok('v1')}/{len(out)}, OBDF {ok('obdf')}/{len(out)}; saved {a.out}")
