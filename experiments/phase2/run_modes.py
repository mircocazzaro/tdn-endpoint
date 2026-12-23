"""Phases 3-4: latency and data leaving the sites, for three ways of answering the same queries.
Runs INSIDE the Central container:

    python /tmp/p2/run_modes.py --dir /tmp/p2 --out /tmp/modes_base_x100.json --sites A,B,C --central ALL --repeat 10

Modes, all measured from Central through the same HTTP stack:

  v1       the protocol under test: Central sends the query once, each site answers with the solutions of the
           components it planned, Central rebuilds the result.
  legacy   HDN as it is: each site answers the whole query on its own data and Central unites the answers (union;
           naive merge of the aggregates: sum, mean of the means, min, max).
  central  the centralised reference (OBDF): ONE endpoint that holds the data of every site answers the whole query.

The endpoints answer in the historic format when the request carries an ``analytics_key`` (the endpoint keeps that
path for the analytics pages); the experiments use it to get the legacy and the central answers without restarting
anything. For every query the modes are run in turn, ``warmup`` times unrecorded and then ``repeat`` times recorded,
so that a drift of the machine's load touches the three alike. Recorded per run: wall time as Central sees it, the
bytes of every endpoint's answer (what leaves the site), rows/tuples, and the timings Central reports for v1.
Correctness against the independent oracle is recorded too: equal answers are what makes the comparison fair.
"""
import argparse
import json
import os
import statistics as st
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--sites", required=True, help="names of the site endpoints, e.g. A,B,C")
ap.add_argument("--central", default="", help="name of the centralised endpoint, e.g. ALL")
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
LEGACY_FIELD = "analytics_key"      # any value but 'klDiv' selects the historic answer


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


def v1_rows(result):
    if result is None:
        return None
    if result["form"] == "ASK":
        return [[]] if result["boolean"] else []
    rows = []
    for r in result["rows"]:
        rows += [[plain(c) for c in r["cells"]]] * r["count"]
    return oracle.norm_rows(rows)


def sparql_json_rows(data):
    """Rows of a SPARQL JSON answer, in the order of its head variables (a boolean answer gives ``[[]]``/``[]``)."""
    if not isinstance(data, dict):
        return None
    if "boolean" in data:
        return [[]] if data["boolean"] else []
    head = data.get("head", {}).get("vars", [])
    return [[plain(b.get(v)) for v in head] for b in data.get("results", {}).get("bindings", [])]


def merge_naive(q, per_site):
    """What HDN as it is gives: the union of the local answers; for an aggregate, the naive merge of the local values."""
    agg = q.get("agg")
    if per_site and any(r is None for r in per_site):
        return None
    if not agg:
        if not q.get("head"):
            return [[]] if any(r for r in per_site) else []
        seen, rows = set(), []
        for rs in per_site:
            for r in rs:
                if repr(r) not in seen:
                    seen.add(repr(r))
                    rows.append(r)
        return oracle.norm_rows(rows)
    groups = {}
    for rs in per_site:
        for r in rs:
            groups.setdefault(tuple(r[:-1]), []).append(r[-1])
    out = []
    for key, vs in groups.items():
        vs = [v for v in vs if v is not None]
        fn = agg["fn"]
        if fn == "AVG":
            v = sum(vs) / len(vs) if vs else None
        elif fn == "MIN":
            v = min(vs) if vs else None
        elif fn == "MAX":
            v = max(vs) if vs else None
        else:
            v = sum(vs)
        out.append(list(key) + [v])
    return oracle.norm_rows(out)


def load():
    try:
        return float(open("/proc/loadavg").read().split()[0])
    except OSError:
        return None


fed = json.loads((Path(a.dir) / "federation.json").read_text(encoding="utf-8"))
queries = json.loads((Path(a.dir) / "queries.json").read_text(encoding="utf-8"))
if a.only:
    queries = [q for q in queries if q["id"] in a.only.split(",")]
site_eps = [Endpoint.objects.get(name=n) for n in a.sites.split(",")]
central_ep = Endpoint.objects.get(name=a.central) if a.central else None
moved_once = sum(len(",".join(map(str, r)) + "\n") for s in fed["sites"]
                 for n, t in fed["siteInfo"][s]["tables"].items() if n != "company" for r in t["rows"])
data_rows = sum(len(t["rows"]) for s in fed["sites"] for n, t in fed["siteInfo"][s]["tables"].items() if n != "company")


def one_v1(sparql):
    got = []

    def dispatch(fields, accept=None):
        got[:] = dispatch_detailed(fields, accept, endpoints=site_eps)
        return got
    t0 = time.monotonic()
    run = run_v1(sparql, local_views=False, dispatch=dispatch)
    wall = (time.monotonic() - t0) * 1000
    payload = sum(len(json.dumps(r.data.get("tuple_pool"))) + len(json.dumps(r.data.get("memberships")))
                  for r in got if isinstance(r.data, dict) and "tuple_pool" in r.data)
    ex = run.explain
    return {"wall_ms": round(wall, 1), "central_ms": ex["timings"], "error": run.error,
            "bytes": sum(r.bytes for r in got), "payload_bytes": payload,
            "tuples": sum(e["tuples"] for e in ex["endpoints"]), "memberships": sum(e["memberships"] for e in ex["endpoints"]),
            "endpoints": [{"name": e["name"], "elapsed_ms": e["elapsed_ms"], "bytes": e["bytes"], "tuples": e["tuples"],
                           "status": e["status"]} for e in ex["endpoints"]]}, v1_rows(run.result)


def one_legacy(q):
    t0 = time.monotonic()
    replies = dispatch_detailed({"query": q["sparql"], LEGACY_FIELD: "legacy"}, endpoints=site_eps)
    per_site = [sparql_json_rows(r.data) if not r.error else None for r in replies]
    merged = merge_naive(q["query"], per_site)
    wall = (time.monotonic() - t0) * 1000
    return {"wall_ms": round(wall, 1), "bytes": sum(r.bytes for r in replies),
            "rows_per_site": [len(r) if r is not None else None for r in per_site],
            "endpoints": [{"name": r.endpoint.name, "elapsed_ms": r.elapsed_ms, "bytes": r.bytes, "error": r.error}
                          for r in replies]}, merged, per_site


def one_central(q):
    t0 = time.monotonic()
    r = dispatch_detailed({"query": q["sparql"], LEGACY_FIELD: "legacy"}, endpoints=[central_ep])[0]
    rows = sparql_json_rows(r.data) if not r.error else None
    wall = (time.monotonic() - t0) * 1000
    return {"wall_ms": round(wall, 1), "bytes": r.bytes, "rows": None if rows is None else len(rows),
            "elapsed_ms": r.elapsed_ms, "error": r.error}, (oracle.norm_rows(rows) if rows is not None else None)


def med(runs, key):
    vals = [r[key] for r in runs if r.get(key) is not None]
    return st.median(vals) if vals else None


out = []
for q in queries:
    t0 = time.monotonic()
    glob = oracle.global_answer(fed, q["query"], True)
    local, _ = oracle.local_answer(fed, q["query"], True)
    oracle_s = round(time.monotonic() - t0, 1)
    rec = {"v1": [], "legacy": [], "central": []}
    last = {}
    load0 = load()
    for i in range(a.warmup + a.repeat):
        r1, rows1 = one_v1(q["sparql"])
        r2, rows2, _per = one_legacy(q)
        r3, rows3 = one_central(q) if central_ep else (None, None)
        last = {"v1": rows1, "legacy": rows2, "central": rows3}
        if i >= a.warmup:
            rec["v1"].append(r1)
            rec["legacy"].append(r2)
            if r3 is not None:
                rec["central"].append(r3)
    item = {"id": q["id"], "title": q["title"], "category": q["category"], "oracle_seconds": oracle_s,
            "global_rows": len(glob), "oracle_local_rows": len(local), "load_before": load0, "load_after": load(),
            "v1": {"equal_to_global": last["v1"] == glob, "rows": None if last["v1"] is None else len(last["v1"]),
                   "median_wall_ms": med(rec["v1"], "wall_ms"), "median_bytes": med(rec["v1"], "bytes"),
                   "median_payload_bytes": med(rec["v1"], "payload_bytes"), "tuples": rec["v1"][-1]["tuples"],
                   "runs": rec["v1"]},
            "legacy": {"equal_to_global": last["legacy"] == glob, "equal_to_oracle_local": last["legacy"] == local,
                       "rows": None if last["legacy"] is None else len(last["legacy"]),
                       "median_wall_ms": med(rec["legacy"], "wall_ms"), "median_bytes": med(rec["legacy"], "bytes"),
                       "runs": rec["legacy"]}}
    if central_ep:
        item["central"] = {"equal_to_global": last["central"] == glob, "rows": rec["central"][-1]["rows"],
                           "median_wall_ms": med(rec["central"], "wall_ms"), "median_bytes": med(rec["central"], "bytes"),
                           "runs": rec["central"]}
    out.append(item)
    c = item.get("central", {})
    print(f"{q['id']:36s} v1 {item['v1']['median_wall_ms']:>7.0f} ms {item['v1']['median_bytes']:>8.0f} B {str(item['v1']['equal_to_global']):5s} | "
          f"legacy {item['legacy']['median_wall_ms']:>7.0f} ms {item['legacy']['median_bytes']:>8.0f} B {str(item['legacy']['equal_to_global']):5s} | "
          f"central {c.get('median_wall_ms') or 0:>7.0f} ms {c.get('median_bytes') or 0:>8.0f} B {str(c.get('equal_to_global')):5s}", flush=True)
Path(a.out).write_text(json.dumps({"federation": fed["name"], "sites": a.sites, "central": a.central,
                                   "repeat": a.repeat, "warmup": a.warmup, "data_rows": data_rows,
                                   "centralization_csv_bytes": moved_once, "queries": out}, ensure_ascii=False),
                       encoding="utf-8")
ok = lambda m: sum(1 for x in out if m in x and x[m]["equal_to_global"])   # noqa: E731
print(f"equal to the global answer: v1 {ok('v1')}/{len(out)}, legacy {ok('legacy')}/{len(out)}, "
      f"central {ok('central')}/{len(out) if central_ep else 0}; saved {a.out}")
