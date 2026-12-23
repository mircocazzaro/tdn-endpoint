"""Run the queries of a federation through Central (protocol v1) and compare with the independent oracle.
Runs INSIDE the Central container:

    python /tmp/p2/run_queries.py --dir /tmp/p2/decisive --out /tmp/p2/results_decisive.json [--only J01_decisive] [--repeat 3]

For each query: the result Central rebuilds from the endpoints' components, the oracle's answer on the union of the
sites (ontology applied: Ontop's semantics), the oracle's answer with each site on its own (HDN as it is), and the
timings and sizes the inspector reports. Nothing is judged beyond equality: the numbers are saved as they are.
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--dir", required=True)
ap.add_argument("--out", required=True)
ap.add_argument("--only", default="")
ap.add_argument("--repeat", type=int, default=1)
a = ap.parse_args()
APP = os.environ.get("HDN_APP", "/app")
os.chdir(APP)
sys.path.insert(0, APP)
sys.path.insert(0, a.dir)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "centralproject.settings")
import django   # noqa: E402

django.setup()
import oracle   # noqa: E402  (copied next to the data by site_files.py)
from catalogapp.v1 import run_v1   # noqa: E402

BASE = "urn:npd:"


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
    if result["form"] == "ASK":
        return [[]] if result["boolean"] else []
    rows = []
    for r in result["rows"]:
        rows += [[plain(c) for c in r["cells"]]] * r["count"]
    return oracle.norm_rows(rows)


fed = json.loads((Path(a.dir) / "federation.json").read_text(encoding="utf-8"))
queries = json.loads((Path(a.dir) / "queries.json").read_text(encoding="utf-8"))
if a.only:
    queries = [q for q in queries if q["id"] in a.only.split(",")]

violated = [list(v) for v in oracle.check_assumptions(fed, True)]   # what a classifier would reject
out = []
for q in queries:
    glob = oracle.global_answer(fed, q["query"], True)
    local, _ = oracle.local_answer(fed, q["query"], True)
    runs = []
    for _ in range(a.repeat):
        t0 = time.monotonic()
        run = run_v1(q["sparql"], local_views=False)
        wall = int((time.monotonic() - t0) * 1000)
        ex = run.explain
        rows = v1_rows(run.result) if run.result is not None else None
        runs.append({
            "wall_ms": wall, "timings": ex["timings"], "error": run.error,
            "endpoints": [{k: e[k] for k in ("name", "status", "detail", "elapsed_ms", "tuples", "memberships")}
                          for e in ex["endpoints"]],
            "used": ex["used"], "rows": rows,
            "components": [c["id"] for b in (ex["plan"] or {"bgps": []})["bgps"] for c in b["components"]],
        })
    last = runs[-1]
    out.append({"id": q["id"], "title": q["title"], "category": q["category"], "oracle_violated": violated,
                "oracle_global": glob,
                "oracle_local": local, "hdn_v1": last["rows"], "equal_to_global": last["rows"] == glob,
                "local_equals_global": local == glob, "runs": runs})
    print(f"{q['id']:42s} v1==global: {last['rows'] == glob!s:5s} local==global: {local == glob!s:5s} "
          f"{last['timings'].get('total_ms', '-')} ms  {last['error'] or ''}")
Path(a.out).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
print(f"{sum(1 for r in out if r['equal_to_global'])}/{len(out)} equal to the global answer; saved {a.out}")
