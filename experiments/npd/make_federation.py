"""Files of the NPD federation of phases 3-4, from a checkout of ontop/npd-benchmark:

    python3 make_federation.py <npd-benchmark checkout> [out dir, default ./generated]

* ``mapping.obda``   the 1,176 mappings of the benchmark for PostgreSQL (DuckDB reads its quoted identifiers as they are)
* ``ontology.ttl``   the complete NPD ontology (npd-v2-ql.owl), in Turtle for the endpoint
* ``queries.json`` / ``catalog.json``   the benchmark queries Ontop can answer (Q12 and Q24 raise an exception in Ontop, as in D3.2)
* ``profile.json``   the federation profile: the subject of every predicate is local to its site, and so is the object of the
  predicates whose every mapped object is a templated IRI (the copies of the scaler give every site its own identifiers);
  predicates with constant IRI objects (``npd:ncs/mainarea/1``) are shared across sites, so they stay unanchored there
* ``federation.json``, ``obdf/{obdf.obda,views.json}``, ``oracle.py``  what run_obdf.py and obdf.sh read
"""
import json
import re
import shutil
import sys
from pathlib import Path

from rdflib import Graph, Namespace, RDF, RDFS, OWL, URIRef

sys.path.insert(0, str(Path(__file__).resolve().parent))
import npd_mapping   # noqa: E402

HERE = Path(__file__).resolve().parent
EXCLUDED = {"12", "24"}          # Ontop raises an exception on them (D3.2, section 2.5.2)
SITES = ["A", "B", "C"]
RDF_TYPE = str(RDF.type)


def prefixes(mapping_text):
    return dict(re.findall(r"^(\w*):\t+(\S+)$", mapping_text.split("[MappingDeclaration]")[0], re.M))


def expand(name, pre):
    p, _, local = name.partition(":")
    return pre[p] + local


def super_closure(onto, mapped_local, mapped_other):
    """Properties of the ontology whose every mapped sub-property is local: they are local too."""
    subs = {}
    for s, o in onto.subject_objects(RDFS.subPropertyOf):
        subs.setdefault(o, set()).add(s)
    for a, b in onto.subject_objects(OWL.equivalentProperty):
        subs.setdefault(a, set()).add(b)
        subs.setdefault(b, set()).add(a)
    inverse = {x for pair in onto.subject_objects(OWL.inverseOf) for x in pair}
    props = set(subs) | {s for ss in subs.values() for s in ss} | {URIRef(p) for p in mapped_local | mapped_other}
    local = set()
    for q in props:
        if q in inverse:
            continue
        seen, todo = set(), [q]
        while todo:
            x = todo.pop()
            if x in seen:
                continue
            seen.add(x)
            todo.extend(subs.get(x, ()))
        names = {str(x) for x in seen}
        if names & mapped_other:
            continue
        if names & mapped_local:
            local.add(str(q))
    return local


def main(bench, out):
    bench, out = Path(bench), Path(out)
    if out.exists():
        shutil.rmtree(out)
    (out / "obdf").mkdir(parents=True)
    mapping = (bench / "mappings/postgres/npd-v2-ql.obda").read_text(encoding="utf-8")
    (out / "mapping.obda").write_text(mapping, encoding="utf-8")
    onto = Graph()
    onto.parse(str(bench / "ontology/npd-v2-ql.owl"), format="xml")
    onto.serialize(str(out / "ontology.ttl"), format="turtle")

    pre = prefixes(mapping)
    local_names = npd_mapping.local_object_predicates(mapping)
    mapped_local = {expand(n, pre) for n in local_names}
    mapped_other = {expand(p, pre) for _s, p, _o, kind in npd_mapping.parse_targets(mapping)
                    if p != "a" and kind != "literal"} - mapped_local
    local_objects = sorted(super_closure(onto, mapped_local, mapped_other) | mapped_local)
    profile = {"version": 1, "reference_predicates": [],
               "local_positions": [{"predicate": "*", "index": 1}] + [{"predicate": p, "index": 2} for p in local_objects],
               "site_prefixes": []}
    (out / "profile.json").write_text(json.dumps(profile, indent=1) + "\n", encoding="utf-8")

    decl = re.compile(r"\s*PREFIX\s+([A-Za-z][A-Za-z0-9_-]*)?:\s*<([^<>\"{}|^`\\\x00-\x20]*)>", re.I)
    prologue = {}
    queries, templates = [], []
    for f in sorted((bench / "queries").glob("*.rq")):
        n = f.stem
        if n in EXCLUDED:
            continue
        text = f.read_text(encoding="utf-8").strip()
        if re.search(r"(?m)^[ \t]*PREFIX[ \t]*:", text):
            # the catalog's prologue cannot declare the empty prefix; these queries declare it and never use it
            text = re.sub(r"(?m)^[ \t]*PREFIX[ \t]*:[ \t]*<[^>]*>[ \t]*\n?", "", text).strip()
            assert not re.search(r"(^|[\s(,;\[]):[A-Za-z]", text), f"query {n} uses the default prefix"
        feats = [k for k, rx in (("union", r"\bUNION\b"), ("optional", r"\bOPTIONAL\b"), ("aggregate", r"GROUP BY|COUNT\(|SUM\(|AVG\(|MIN\(|MAX\("),
                                 ("order", r"ORDER BY"), ("filter", r"\bFILTER\b")) if re.search(rx, text)]
        pos = 0
        while True:                        # the PREFIX declarations of the query: the endpoint only admits those of the catalog's prologue
            m = decl.match(text, pos)
            if not m:
                break
            name, iri = m.group(1) or "", m.group(2)
            if prologue.setdefault(name, iri) != iri:
                raise SystemExit(f"query {n} redefines the prefix {name!r}")
            pos = m.end()
        body = text[pos:].strip()
        queries.append({"id": f"q{n}", "title": f"NPD benchmark query {n}", "category": "+".join(feats) or "bgp", "sparql": text})
        templates.append({"key": f"q{n}", "level": 1, "description": f"NPD benchmark query {n}", "params": {}, "sparql": body})
    (out / "queries.json").write_text(json.dumps(queries, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "catalog.json").write_text(json.dumps({"version": 1, "prologue": "".join(f"PREFIX {k}: <{v}>\n" for k, v in sorted(prologue.items())),
                                                  "templates": templates}, indent=1,
                                                 ensure_ascii=False) + "\n", encoding="utf-8")

    schema = json.loads((HERE / "generated_schema.json").read_text(encoding="utf-8")) if (HERE / "generated_schema.json").exists() else None
    tables = sorted(set(re.findall(r'FROM "([^"]+)"', mapping)) | set(re.findall(r'JOIN "([^"]+)"', mapping)))
    if schema:
        tables = sorted(schema["tables"])
    fed = {"name": "NPD benchmark (real data, scaled copies)", "scaled_from": "npd", "sites": SITES,
           "siteInfo": {s: {"tables": {t: {"rows": []} for t in tables}} for s in SITES}}
    (out / "federation.json").write_text(json.dumps(fed, indent=1) + "\n", encoding="utf-8")
    (out / "obdf" / "obdf.obda").write_text(mapping, encoding="utf-8")
    (out / "obdf" / "views.json").write_text(json.dumps({"schema": "hdn", "sites": SITES, "views": {t: SITES for t in tables},
                                                         "jdbc_url_suffix": ";schema=hdn", "db_dir": "/sitedb"}, indent=1), encoding="utf-8")
    shutil.copy(HERE.parent / "phase2" / "generated" / "base" / "oracle.py", out / "oracle.py")
    print(f"{len(queries)} queries, {len(tables)} tables, {len(local_objects)} predicates with a local object, "
          f"{len(mapped_other)} mapped predicates with shared objects -> {out}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else HERE / "generated")
