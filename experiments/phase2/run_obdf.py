"""Phases 3-4: HDN (protocol v1 through Central) against OBDF (Ontop on Dremio over the same DuckDB data, same ontology).
Runs INSIDE the Central container:

    python /tmp/p2/run_obdf.py --dir /tmp/p2 --out /tmp/obdf_base_x100.json --sites A,B,C --obdf http://ep-obdf:8080 --repeat 10

For each query, both systems answer the same SPARQL text; the answers are compared with the independent oracle (equal
answers are what makes the comparison fair). Latency is the wall time of the call, warm-up runs unrecorded, systems
interleaved so a drift of the machine's load touches both alike. Data leaving the sites:

  HDN   tuples and bytes of the answers the sites send to Central (the tuple pool; bytes are the HTTP bodies as received).
  OBDF  rows and bytes Dremio reads from the sites' DuckDB sources for the query (Dremio's job record: rows_scanned,
        bytes_scanned), measured in one extra, untimed run per query. The sources are embedded DuckDB files, so there is no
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
    rows = []
    for r in result["rows"]:
        rows += [[plain(c) for c in r["cells"]]] * r["count"]
    return rows


def sparql_json_rows(data):
    if "boolean" in data:
        return [[]] if data["boolean"] else []
    head = data.get("head", {}).get("vars", [])
    return [[plain(b.get(v)) for v in head] for b in data.get("results", {}).get("bindings", [])]


fed = json.loads((Path(a.dir) / "federation.json").read_text(encoding="utf-8"))
queries = json.loads((Path(a.dir) / "queries.json").read_text(encoding="utf-8"))
if a.only:
    queries = [q for q in queries if q["id"] in a.only.split(",")]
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
    return {"wall_ms": round(wall, 1), "error": run.error, "bytes": sum(r.bytes for r in got),
            "tuples": sum(e["tuples"] for e in ex["endpoints"]),
            "endpoints": [{"name": e["name"], "bytes": e["bytes"], "tuples": e["tuples"], "status": e["status"]}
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


def dremio_rows(text):
    jid = dremio("POST", "/api/v3/sql", {"sql": text}, TOKEN)["id"]
    while True:
        j = dremio("GET", f"/api/v3/job/{jid}", token=TOKEN)
        if j["jobState"] in ("COMPLETED", "FAILED", "CANCELED"):
            break
        time.sleep(0.2)
    if j["jobState"] != "COMPLETED":
        raise RuntimeError(j.get("errorMessage"))
    return dremio("GET", f"/api/v3/job/{jid}/results?limit=500", token=TOKEN).get("rows", [])


def jdbc_jobs():
    return {r["job_id"]: r for r in dremio_rows("SELECT * FROM sys.jobs_recent WHERE query_type = 'JDBC'")}


def scanned_by_one_run(sparql):
    """Rows and bytes the sources delivered to Dremio for one run of the query (all the JDBC jobs it caused)."""
    before = set(jdbc_jobs())
    one_obdf(sparql)
    new = {}
    for _ in range(40):                     # the job record is written when the job ends, a little after the answer
        time.sleep(0.5)
        new = {k: v for k, v in jdbc_jobs().items() if k not in before}
        if new and all(v.get("status") in ("COMPLETED", "FAILED", "CANCELED") for v in new.values()):
            break
    return {"jobs": len(new), "rows_scanned": sum(int(v.get("rows_scanned") or 0) for v in new.values()),
            "bytes_scanned": sum(int(v.get("bytes_scanned") or 0) for v in new.values()),
            "rows_returned": sum(int(v.get("rows_returned") or 0) for v in new.values())}


def med(runs, key):
    vals = [r[key] for r in runs if r.get(key) is not None]
    return st.median(vals) if vals else None


out = []
for q in queries:
    glob = canon(oracle.global_answer(fed, q["query"], True))
    rec = {"v1": [], "obdf": []}
    last = {}
    for i in range(a.warmup + a.repeat):
        r1, rows1 = one_v1(q["sparql"])
        r2, rows2 = one_obdf(q["sparql"])
        last = {"v1": canon(rows1), "obdf": canon(rows2)}
        if i >= a.warmup:
            rec["v1"].append(r1)
            rec["obdf"].append(r2)
    scan = scanned_by_one_run(q["sparql"])
    item = {"id": q["id"], "title": q["title"], "category": q["category"], "global_rows": len(glob),
            "v1": {"equal_to_global": last["v1"] == glob, "median_wall_ms": med(rec["v1"], "wall_ms"),
                   "tuples": rec["v1"][-1]["tuples"], "bytes": med(rec["v1"], "bytes"), "runs": rec["v1"]},
            "obdf": {"equal_to_global": last["obdf"] == glob, "median_wall_ms": med(rec["obdf"], "wall_ms"),
                     "tuples": scan["rows_scanned"], "bytes": scan["bytes_scanned"], "scan": scan,
                     "errors": [r["error"] for r in rec["obdf"] if r["error"]][:1], "runs": rec["obdf"]},
            "obdf_equal_to_v1": last["obdf"] == last["v1"]}
    out.append(item)
    print(f"{q['id']:36s} HDN {item['v1']['median_wall_ms']:>7.0f} ms {item['v1']['tuples']:>6} tup {item['v1']['bytes']:>8.0f} B "
          f"{str(item['v1']['equal_to_global']):5s} | OBDF {item['obdf']['median_wall_ms']:>7.0f} ms {scan['rows_scanned']:>6} rows "
          f"{scan['bytes_scanned']:>8} B {str(item['obdf']['equal_to_global']):5s}", flush=True)
Path(a.out).write_text(json.dumps({"federation": fed["name"], "sites": a.sites, "repeat": a.repeat, "warmup": a.warmup,
                                   "queries": out}, ensure_ascii=False), encoding="utf-8")
ok = lambda m: sum(1 for x in out if x[m]["equal_to_global"])   # noqa: E731
print(f"equal to the global answer: HDN {ok('v1')}/{len(out)}, OBDF {ok('obdf')}/{len(out)}; saved {a.out}")
