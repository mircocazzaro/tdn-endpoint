"""The real NPD database (ontop/npd-benchmark, data/postgres/npd.psql) into a DuckDB file, plus a description of its keys.

    python3 convert_npd.py <npd-benchmark checkout> <out dir>

writes <out dir>/npd_x1.duckdb (the 70 tables of the dump, every row) and <out dir>/schema.json:
``{"tables": {name: {"columns": [[name, type]...], "pk": [cols]}}, "fks": [{"table", "cols", "ref_table", "ref_cols"}]}``.

The dump is SQL written by a converter from MySQL (backslash escapes inside strings, ``''`` too): its INSERT lines are parsed
here instead of being executed, so that the values arrive exactly as MySQL stored them.
"""
import csv
import json
import re
import shutil
import sys
from pathlib import Path

import duckdb

NULL = "\\N"
TOKEN = re.compile(r"""(?P<str>'(?:[^'\\]|\\.|'')*')|(?P<null>NULL)|(?P<num>-?[0-9][0-9.eE+-]*)|(?P<lp>\()|(?P<rp>\))|(?P<comma>,)|(?P<end>;)|(?P<ws>\s+)""",
                   re.S)
ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "0": "\0", "b": "\b", "Z": "\x1a"}
UNESCAPE = re.compile(r"\\(.)|''", re.S)


def unquote(s):
    return UNESCAPE.sub(lambda m: "'" if m.group(0) == "''" else ESCAPES.get(m.group(1), m.group(1)), s[1:-1])


def number(s):
    try:
        return int(s)
    except ValueError:
        return float(s)


def parse_insert(line):
    """``(table, rows)`` of one ``INSERT INTO "t" VALUES (...),(...);`` line."""
    m = re.match(r'INSERT INTO "([^"]+)" VALUES ', line)
    table, pos = m.group(1), m.end()
    rows, row = [], None
    while True:
        t = TOKEN.match(line, pos)
        if t is None:
            raise ValueError(f"cannot read {line[pos:pos + 60]!r} in a row of {table}")
        pos = t.end()
        kind = t.lastgroup
        if kind == "lp":
            row = []
        elif kind == "rp":
            rows.append(tuple(row))
            row = None
        elif kind == "str":
            row.append(unquote(t.group()))
        elif kind == "null":
            row.append(None)
        elif kind == "num":
            row.append(number(t.group()))
        elif kind == "end":
            return table, rows


def schema_of(text):
    tables = {}
    for name, body in re.findall(r'CREATE TABLE "([^"]+)" \((.*?)\n\);', text, re.S):
        cols, pk, unique = [], [], []
        for line in body.splitlines():
            line = line.strip().rstrip(",")
            m = re.match(r'"([^"]+)"\s+(.*)$', line)
            if m:
                cols.append([m.group(1), re.sub(r"\s+NOT NULL.*|\s+DEFAULT.*", "", m.group(2)).strip()])
            elif line.startswith("PRIMARY KEY"):
                pk = re.findall(r'"([^"]+)"', line)
            elif line.startswith("UNIQUE"):
                unique.append(re.findall(r'"([^"]+)"', line))
        tables[name] = {"columns": cols, "pk": pk, "unique": unique}
    return tables


def foreign_keys(text):
    out = []
    for m in re.finditer(r'ALTER TABLE "([^"]+)" ADD CONSTRAINT "[^"]+" FOREIGN KEY \(([^)]*)\) REFERENCES "([^"]+)" \(([^)]*)\)', text):
        out.append({"table": m.group(1), "cols": re.findall(r'"([^"]+)"', m.group(2)),
                    "ref_table": m.group(3), "ref_cols": re.findall(r'"([^"]+)"', m.group(4))})
    return out


def main(repo, out_dir):
    repo, out_dir = Path(repo), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dump = (repo / "data/postgres/npd.psql").read_text(encoding="utf-8", errors="replace")
    fk_text = (repo / "data/postgres/schema_only/npd-fkeys.psql").read_text(encoding="utf-8", errors="replace")
    schema = {"tables": schema_of(dump), "fks": foreign_keys(fk_text)}
    db = out_dir / "npd_x1.duckdb"
    db.unlink(missing_ok=True)
    con = duckdb.connect(str(db))
    for m in re.finditer(r'(CREATE TABLE "[^"]+" \(.*?\n\);)', dump, re.S):
        con.execute(m.group(1))
    counts, files, writers = {}, {}, {}
    tmp = out_dir / "csv"
    tmp.mkdir(exist_ok=True)
    for line in dump.splitlines():
        if not line.startswith("INSERT INTO"):
            continue
        table, rows = parse_insert(line)
        ncols = len(schema["tables"][table]["columns"])
        bad = [r for r in rows if len(r) != ncols]
        if bad:
            raise ValueError(f"{table}: {len(bad)} rows do not have {ncols} values, first {bad[0][:5]}")
        if table not in writers:
            files[table] = open(tmp / f"{table}.csv", "w", newline="", encoding="utf-8")
            writers[table] = csv.writer(files[table])
        writers[table].writerows([[NULL if v is None else v for v in r] for r in rows])
        counts[table] = counts.get(table, 0) + len(rows)
    for f in files.values():
        f.close()
    for table in counts:      # a CSV per table and COPY: row by row INSERTs of 250k rows take a quarter of an hour
        con.execute(f"COPY \"{table}\" FROM '{tmp / (table + '.csv')}' (FORMAT csv, HEADER false, NULL '{NULL}', QUOTE '\"', ESCAPE '\"')")
    shutil.rmtree(tmp)
    con.close()
    schema["rows"] = counts
    (out_dir / "schema.json").write_text(json.dumps(schema, indent=1), encoding="utf-8")
    print(f"{len(schema['tables'])} tables, {sum(counts.values())} rows, {len(schema['fks'])} foreign keys -> {db}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
