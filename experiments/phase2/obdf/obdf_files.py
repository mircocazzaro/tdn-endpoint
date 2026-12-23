"""Files of the OBDF side of phases 3-4, derived from the files of a generated federation:

    python obdf_files.py base        ->  generated/base/obdf/{obdf.obda, views.json}

The OBDF system is Ontop on Dremio. Dremio sees one DuckDB file per site (the same data the HDN endpoints hold) and exposes
a virtual schema ``hdn`` with the table names every site uses; each table is ``SELECT * FROM A UNION ALL ... B ... C``.
The one exception is the reference layer (here ``company``), which is replicated at every site (assumption A3(c)) and is
read from ONE site: a union of replicas would count every company once per site, which no federation does.

The mapping is the sites' mapping with two changes: the table names are qualified with the Dremio schema, and the site
segment of the wellbore IRIs is dropped (``urn:npd:A:wellbore/{id}`` -> ``urn:npd:wellbore/{id}``): the union view has no
site column, and the ids already carry the site (A3(a)). The comparison with HDN normalises the same segment.
"""
import json
import re
import sys
from pathlib import Path

SHARED = ("company",)
SCHEMA = "hdn"


def build(fed_dir, shared=SHARED):
    fed_dir = Path(fed_dir)
    fed = json.loads((fed_dir / "federation.json").read_text(encoding="utf-8"))
    sites = fed["sites"]
    mappings = {}
    for s in sites:
        text = (fed_dir / f"site_{s}.obda").read_text(encoding="utf-8")
        text = text.replace(f"urn:npd:{s}:", "urn:npd:")
        text = re.sub(r"(source\s+SELECT \* FROM )(\w+)", lambda m: f'{m.group(1)}"{SCHEMA}"."{m.group(2)}"', text)
        mappings[s] = text
    first = mappings[sites[0]]
    for s in sites[1:]:
        if mappings[s] != first:
            raise SystemExit(f"the mapping of site {s} differs from that of {sites[0]} beyond the site prefix")
    tables = {}
    for s in sites:
        for t in fed["siteInfo"][s]["tables"]:
            tables.setdefault(t, []).append(s)
    views = {t: ([ss[0]] if t in shared else ss) for t, ss in tables.items()}
    out = fed_dir / "obdf"
    out.mkdir(exist_ok=True)
    (out / "obdf.obda").write_text(first, encoding="utf-8")
    (out / "views.json").write_text(json.dumps({"schema": SCHEMA, "sites": sites, "views": views}, indent=1), encoding="utf-8")
    return views


if __name__ == "__main__":
    here = Path(__file__).resolve().parent.parent
    for name in sys.argv[1:]:
        print(name, build(here / "generated" / name))
