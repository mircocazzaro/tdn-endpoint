"""Copies of the real NPD database for one site of the federation.

    python3 scale_npd.py <npd_x1.duckdb> <schema.json> <mapping.obda> <out.duckdb> --copies 100 --first 0

writes ``out.duckdb`` holding copies ``first .. first+copies-1`` of the database of ``npd_x1.duckdb``. A site of a federation of S sites
that must hold a total scale of K gets K/S copies, and the copies of the sites do not overlap: site s holds copies s*K/S ..
(s+1)*K/S - 1. Scale 3, 30 and 300 over three sites are therefore 1, 10 and 100 copies per site, the sizes of the single-endpoint
scales 1, 10 and 100 of the deliverable.

A copy is the database with every identifier renamed so that it shares nothing with the others: the integer key columns get
``copy * OFFSET`` added and the text key columns get ``_<copy>`` appended (copy 0 is the original). Key columns are the primary-key,
unique and foreign-key columns of the schema and every column that appears in an IRI template of the mapping, so that the IRIs of
different copies differ, foreign keys keep pointing inside their copy, and a join of the mapping never crosses copies. Everything
else (names, dates, numbers, geometries) is repeated as it is.
"""
import argparse
import json
import re
from pathlib import Path

import duckdb

from npd_mapping import iri_columns

INT_TYPES = ("integer", "bigint", "smallint")


def key_columns(schema, mapping_text):
    keys = set()
    for t in schema["tables"].values():
        keys.update(t["pk"])
        for u in t.get("unique", []):
            keys.update(u)
    for fk in schema["fks"]:
        keys.update(fk["cols"])
        keys.update(fk["ref_cols"])
    # columns that take part in the IRI templates of the mapping (not the columns that are only literal values)
    keys.update(iri_columns(mapping_text))
    return keys


def scale(base_db, schema, mapping_text, out_db, copies, first):
    keys = key_columns(schema, mapping_text)
    base = duckdb.connect(str(base_db), read_only=True)
    maxima = []
    for tname, t in schema["tables"].items():
        for col, typ in t["columns"]:
            if col in keys and typ.strip().lower().startswith(INT_TYPES):
                maxima.append(base.execute(f'SELECT max("{col}") FROM "{tname}"').fetchone()[0] or 0)
    offset = 10 ** len(str(int(max(maxima))))
    base.close()
    out = Path(out_db)
    out.unlink(missing_ok=True)
    con = duckdb.connect(str(out))
    con.execute(f"ATTACH '{base_db}' AS b (READ_ONLY)")
    for tname, t in schema["tables"].items():
        cols_ddl, select = [], []
        for col, typ in t["columns"]:
            low = typ.strip().lower()
            if col in keys and low.startswith(INT_TYPES):
                cols_ddl.append(f'"{col}" BIGINT')
                select.append(f'CAST("{col}" AS BIGINT) + r.i * {offset}')
            elif col in keys and (low.startswith(("varchar", "char", "text"))):
                cols_ddl.append(f'"{col}" {typ}')
                select.append(f"CASE WHEN r.i = 0 THEN \"{col}\" ELSE \"{col}\" || '_' || r.i END")
            else:
                cols_ddl.append(f'"{col}" {typ}')
                select.append(f'"{col}"')
        pk = f', PRIMARY KEY ({", ".join(chr(34) + c + chr(34) for c in t["pk"])})' if t["pk"] else ""
        con.execute(f'CREATE TABLE "{tname}" ({", ".join(cols_ddl)}{pk})')
        con.execute(f'INSERT INTO "{tname}" SELECT {", ".join(select)} FROM b."{tname}" AS t, '
                    f"(SELECT unnest(range({first}, {first + copies})) AS i) AS r")
    n = con.execute("SELECT SUM(estimated_size) FROM duckdb_tables() WHERE database_name = current_database()").fetchone()[0]
    con.execute("DETACH b")
    con.execute("CHECKPOINT")
    con.close()
    return {"offset": offset, "key_columns": len(keys), "rows": n}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("base_db")
    ap.add_argument("schema")
    ap.add_argument("mapping")
    ap.add_argument("out_db")
    ap.add_argument("--copies", type=int, required=True)
    ap.add_argument("--first", type=int, default=0)
    a = ap.parse_args()
    info = scale(a.base_db, json.loads(Path(a.schema).read_text(encoding="utf-8")), Path(a.mapping).read_text(encoding="utf-8"),
                 a.out_db, a.copies, a.first)
    print(info)
