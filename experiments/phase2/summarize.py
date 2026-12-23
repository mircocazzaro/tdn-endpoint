"""Collect the results of every federation of Phase 2 into one summary and one per-query table.

    python experiments/phase2/summarize.py

Reads results/results_<federation>.json (written by smoke.sh on the server, brought back with scp) and writes
results/phase2_summary.json and results/phase2_queries.csv. The first query of each run is flagged cold: Ontop has just
started and its first answer is slower, so timings are summarised without it.
"""
import csv
import json
import statistics as st
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
ORDER = ["decisive", "base", "duplicates", "vertical", "violating_A3a", "violating_A3b_comparable", "violating_A3b_leak",
         "violating_A3c", "violating_A4", "violating_A3a_collision"]


def main():
    rows, summary = [], {}
    for fed in ORDER:
        f = RESULTS / f"results_{fed}.json"
        if not f.exists():
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        for i, q in enumerate(data):
            run = q["runs"][-1]
            ep = run["endpoints"]
            rows.append({
                "federation": fed, "id": q["id"], "category": q["category"], "cold": i == 0,
                "equal_to_global": q["equal_to_global"], "local_equals_global": q["local_equals_global"],
                "components": len(run["components"]), "endpoints_used": len(run["used"]), "endpoints": len(ep),
                "tuples": sum(e["tuples"] for e in ep), "memberships": sum(e["memberships"] for e in ep),
                "total_ms": run["timings"]["total_ms"], "dispatch_ms": run["timings"]["dispatch_ms"],
                "algebra_ms": run["timings"]["algebra_ms"], "slowest_endpoint_ms": max(e["elapsed_ms"] for e in ep),
                "global_rows": len(q["oracle_global"]), "hdn_rows": len(q["hdn_v1"] or []),
                "oracle_violated": ",".join(sorted({v[0] for v in q.get("oracle_violated", [])})),
                "error": run["error"]})
        mine = [r for r in rows if r["federation"] == fed]
        warm = [r["total_ms"] for r in mine if not r["cold"]] or [r["total_ms"] for r in mine]
        summary[fed] = {"queries": len(mine), "equal_to_global": sum(r["equal_to_global"] for r in mine),
                        "local_differs_from_global": sum(not r["local_equals_global"] for r in mine),
                        "median_total_ms_warm": st.median(warm),
                        "median_tuples": st.median(r["tuples"] for r in mine),
                        "assumptions_violated_per_oracle": sorted({v for r in mine for v in r["oracle_violated"].split(",") if v})}
    allq = [r for r in rows]
    summary["overall"] = {"federations": len([k for k in summary]), "queries": len(allq),
                          "equal_to_global": sum(r["equal_to_global"] for r in allq),
                          "different_from_global": [r["id"] for r in allq if not r["equal_to_global"]],
                          "errors": [r["id"] for r in allq if r["error"]]}
    (RESULTS / "phase2_summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    with open(RESULTS / "phase2_queries.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for k, v in summary.items():
        print(k, v if k == "overall" else {a: v[a] for a in ("queries", "equal_to_global", "local_differs_from_global", "median_total_ms_warm")})


if __name__ == "__main__":
    main()
