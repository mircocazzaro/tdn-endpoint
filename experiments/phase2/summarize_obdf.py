"""Summary of the phases 3-4 results: python3 summarize_obdf.py results/obdf_base_x100.json [more files]
Prints one line per query and the totals; writes results/phase34_<federation>.csv next to the input."""
import csv
import json
import statistics as st
import sys
from pathlib import Path

for path in sys.argv[1:]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    qs = d["queries"]
    ref = d.get("reference", "oracle")
    print(f"\n== {d['federation']}  ({len(qs)} queries, repeat {d['repeat']}, warmup {d['warmup']}, reference: {ref})")
    print(f"{'query':36s} {'HDN ms':>7} {'OBDF ms':>7} | {'HDN tup':>7} {'OBDF rows':>9} | {'HDN B':>8} {'(data)':>8} {'OBDF B':>8} | eq")
    rows = []
    for q in qs:
        v, o = q["v1"], q["obdf"]
        err = next((r["error"] for r in v["runs"] if r["error"]), None)
        rows.append({"id": q["id"], "category": q["category"], "hdn_ms": v["median_wall_ms"], "obdf_ms": o["median_wall_ms"],
                     "hdn_tuples": v["tuples"], "obdf_rows": o["tuples"], "hdn_bytes": v["bytes"], "hdn_payload_bytes": v["payload_bytes"],
                     "obdf_bytes": o["bytes"], "hdn_equal": v["equal_to_global"], "obdf_equal": o["equal_to_global"],
                     "hdn_error": err or ""})
        print(f"{q['id'][:36]:36s} {v['median_wall_ms']:7.0f} {o['median_wall_ms']:7.0f} | {v['tuples']:7d} {o['tuples']:9d} | "
              f"{v['bytes']:8.0f} {v['payload_bytes']:8.0f} {o['bytes']:8d} | HDN {'ok' if v['equal_to_global'] else 'NO'} OBDF {'ok' if o['equal_to_global'] else 'NO'}"
              + (f"  [{err[:60]}]" if err else ""))
    both = [r for r in rows if r["hdn_equal"] and r["obdf_equal"]]
    print(f"-- equal to the {ref}: HDN {sum(r['hdn_equal'] for r in rows)}/{len(rows)}, OBDF {sum(r['obdf_equal'] for r in rows)}/{len(rows)}")
    print(f"-- on the {len(both)} queries both answer correctly:")
    for name, a, b in [("latency (ms)", "hdn_ms", "obdf_ms"), ("tuples out of the sites", "hdn_tuples", "obdf_rows"),
                       ("bytes: HDN total vs OBDF", "hdn_bytes", "obdf_bytes"), ("bytes: HDN data only vs OBDF", "hdn_payload_bytes", "obdf_bytes")]:
        less = sum(1 for r in both if r[a] < r[b])
        print(f"   {name:30s} HDN lower in {less:2d}/{len(both)};  median HDN {st.median(r[a] for r in both):9.0f}  median OBDF {st.median(r[b] for r in both):9.0f};"
              f"  sum HDN {sum(r[a] for r in both):10.0f}  sum OBDF {sum(r[b] for r in both):10.0f}")
    out = Path(path).with_name(f"phase34_{d['federation']}.csv")
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print("saved", out)
