"""Larger copies of the base federation, built from its generated files (no other dependency): run it where the experiments run.

    python3 make_scaled.py 1000 10000          ->  generated/base_x1000, generated/base_x10000

Every wellbore row of every site is repeated K times under new ids (a1 -> a1_0 ... a1_{K-1}), as ``scale_federation`` of
site_files.py does for base_x100; the company master data (the replicated reference layer) is not repeated. The rows are written
as multi-row INSERTs, so that millions of rows load quickly. The oracle cannot answer these (it is far too slow on them), so
federation.json carries no rows and ``scaled_from``: run_obdf.py then uses OBDF's answer as the reference (OBDF agreed with the
oracle on every query of base_x100). These directories are not committed (see .gitignore).
"""
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE = HERE / "generated" / "base"
BATCH = 2000
INSERT = re.compile(r"^INSERT INTO (\w+) VALUES \('([^']*)', (.*)\)$")


def scaled_sql(text, k):
    out, tables = [], {}
    for line in text.splitlines():
        if not line.strip():
            continue
        m = INSERT.match(line)
        if not m or m.group(1) == "company":
            out.append(line)           # CREATE TABLE and the company rows stay as they are
            continue
        tables.setdefault(m.group(1), []).append((m.group(2), m.group(3)))
    result = []
    for line in out:
        result.append(line)
    for name, rows in tables.items():
        values = (f"('{rid}_{i}', {rest})" for i in range(k) for rid, rest in rows)
        batch = []
        for v in values:
            batch.append(v)
            if len(batch) == BATCH:
                result.append(f"INSERT INTO {name} VALUES " + ", ".join(batch))
                batch = []
        if batch:
            result.append(f"INSERT INTO {name} VALUES " + ", ".join(batch))
    return result, {n: len(r) * k for n, r in tables.items()}


def make(k):
    dest = HERE / "generated" / f"base_x{k}"
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    fed = json.loads((BASE / "federation.json").read_text(encoding="utf-8"))
    counts = {}
    for site in fed["sites"]:
        lines, counts[site] = scaled_sql((BASE / f"site_{site}.sql").read_text(encoding="utf-8"), k)
        (dest / f"site_{site}.sql").write_text("\n".join(lines) + "\n", encoding="utf-8")
        shutil.copy(BASE / f"site_{site}.obda", dest / f"site_{site}.obda")
    for name in ("ontology.ttl", "catalog.json", "profile.json", "queries.json", "oracle.py"):
        shutil.copy(BASE / name, dest / name)
    fed["name"] = f"{fed['name']} x{k}"
    fed["scaled_from"] = "base"
    fed["k"] = k
    for s in fed["sites"]:
        for t in fed["siteInfo"][s]["tables"].values():
            t["rows"] = []
    (dest / "federation.json").write_text(json.dumps(fed, indent=1) + "\n", encoding="utf-8")
    sys.path.insert(0, str(HERE / "obdf"))
    import obdf_files
    obdf_files.build(dest)
    total = sum(sum(c.values()) for c in counts.values())
    print(f"base_x{k}: {total} wellbore rows ({counts}) -> {dest.relative_to(HERE)}")


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        make(int(arg))
