"""Generate, from a Phase 1 federation, the files that configure real HDN endpoints and Central.

For each federation ("decisive", "base") it writes to generated/<name>/:

  site_<S>.sql      the tables of site S (DuckDB statements)
  site_<S>.obda     the Ontop mapping of site S (same IRIs as the Phase 1 oracle: "urn:npd:" + template)
  ontology.ttl      the NPD DL-Lite fragment as OWL (Turtle), loaded by every endpoint
  catalog.json      the catalog of query templates every endpoint installs (one template per query)
  profile.json      the federation profile of the planner: local positions, reference predicates, site prefixes
  queries.json      the queries (SPARQL text, the CQ they come from, what the theory predicts)
  federation.json   the federation in the engine/oracle format, to compute the reference answers
  oracle.py         a copy of the independent oracle (it needs only rdflib)

    python experiments/phase2/site_files.py
"""
import copy
import json
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHASE1 = HERE.parent / "phase1"
sys.path.insert(0, str(PHASE1))
from lib import cases as suite, npd, oracle   # noqa: E402

OUT = HERE / "generated"
NPDV = "http://sws.ifi.uio.no/vocab/npd-v2#"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
SLUGS = {"NPD decisive example (2 sites)": "decisive", "NPD base federation (3 sites)": "base",
         "NPD base federation with duplicated source rows": "duplicates",
         "NPD vertical federation": "vertical",
         # negative controls: the federation breaks an assumption the real endpoint never checks
         "NPD base federation, violating A3a": "violating_A3a",
         "NPD base federation, violating A3b_comparable": "violating_A3b_comparable",
         "NPD base federation, violating A3b_leak": "violating_A3b_leak",
         "NPD base federation, violating A3c": "violating_A3c",
         "NPD base federation, violating A4": "violating_A4"}
SCALES = [100]          # extra scaled copies of the base federation, for the latency and data-volume experiments
PLACEHOLDER = re.compile(r"\{[A-Za-z_][A-Za-z0-9_]*\}")


def eligible(case):
    """Queries a real HDN endpoint can take part in.

    Left out: MEDIAN (not SPARQL); queries with a Company or Field class atom (the endpoint's profile is per
    predicate, and a class atom is an rdf:type atom: it cannot say that companies are shared while wellbores are
    local); the regression cases (they test the prototype)."""
    if case["federation"]["name"] not in SLUGS or case["category"] == "regression":
        return False
    q = case["query"]
    if (q.get("agg") or {}).get("fn") == "MEDIAN":
        return False
    predicates = [p for b in q["bodies"] for p, _ in oracle.parse_atoms(b)]
    return not any(p in ("Company", "Field") for p in predicates)


# --- data and mapping ----------------------------------------------------------------------------------------------

def sql_value(v):
    return str(v) if isinstance(v, (int, float)) else "'" + str(v).replace("'", "''") + "'"


def site_sql(info):
    out = []
    for name, t in info["tables"].items():
        cols = []
        for i, c in enumerate(t["cols"]):
            isint = bool(t["rows"]) and all(isinstance(r[i], int) for r in t["rows"])
            cols.append(f"{c} {'INTEGER' if isint else 'VARCHAR'}")
        out.append(f"CREATE TABLE {name} ({', '.join(cols)})")
        out += [f"INSERT INTO {name} VALUES ({', '.join(sql_value(v) for v in r)})" for r in t["rows"]]
    return out


MAP_HEAD = """[PrefixDeclaration]
:\t\thttp://sws.ifi.uio.no/vocab/npd-v2#
owl:\t\thttp://www.w3.org/2002/07/owl#
rdf:\t\thttp://www.w3.org/1999/02/22-rdf-syntax-ns#
rdfs:\t\thttp://www.w3.org/2000/01/rdf-schema#
xsd:\t\thttp://www.w3.org/2001/XMLSchema#

[MappingDeclaration] @collection [[
"""


def site_mapping(fed, site):
    info = fed["siteInfo"][site]
    sig = fed["signature"]
    blocks = []
    for i, m in enumerate(info["mappings"]):
        t = info["tables"][m["table"]]

        def term(a):
            if "tpl" in a:
                return f"<urn:npd:{a['tpl']}>"
            idx = t["cols"].index(a["col"])
            isint = bool(t["rows"]) and all(isinstance(r[idx], int) for r in t["rows"])
            return f'"{{{a["col"]}}}"^^xsd:{"integer" if isint else "string"}'
        subj = term(m["args"][0])
        target = f"{subj} a :{m['pred']} ." if len(m["args"]) == 1 else f"{subj} :{m['pred']} {term(m['args'][1])} ."
        assert len(sig[m["pred"]]) == len(m["args"])
        blocks.append(f"mappingId\tm{i}_{m['pred']}\ntarget\t\t{target}\nsource\t\tSELECT * FROM {m['table']}\n")
    return MAP_HEAD + "\n".join(blocks) + "]]\n"


def ontology_ttl(fed):
    doc = json.loads(npd.ONTOLOGY_FILE.read_text(encoding="utf-8"))
    obj = set(doc["roles"])
    lines = ["@prefix : <http://sws.ifi.uio.no/vocab/npd-v2#> .", "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
             "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", ""]
    lines += [f":{c} a owl:Class ." for c in doc["classes"]]
    lines += [f":{r} a owl:ObjectProperty ." for r in doc["roles"]]
    lines += [f":{a} a owl:DatatypeProperty ." for a in doc["attributes"]]
    for ax in doc["axioms"]:
        l, r = ax["lhs"], ax["rhs"]
        if l["k"] == "A" and r["k"] == "A":
            lines.append(f":{l['n']} rdfs:subClassOf :{r['n']} .")
        elif l["k"] == "E" and r["k"] == "A":
            lines.append(f":{l['r']} {'rdfs:range' if l['inv'] else 'rdfs:domain'} :{r['n']} .")
        elif l["k"] == "A" and r["k"] == "E":
            filler = "owl:Thing" if r["r"] in obj else "rdfs:Literal"
            lines.append(f":{l['n']} rdfs:subClassOf [ a owl:Restriction ; owl:onProperty :{r['r']} ; "
                         f"owl:someValuesFrom {filler} ] .")
    lines += [f":{n['a']} owl:disjointWith :{n['b']} ." for n in doc["negative"]]
    return "\n".join(lines) + "\n"


# --- catalog, profile, queries ---------------------------------------------------------------------------------------

def hdn_sparql(case):
    return oracle.to_sparql(case["query"], case["federation"]["signature"], guard=False)


def catalog(selected):
    templates, seen = [], {}
    for c in selected:
        text = hdn_sparql(c)
        assert not PLACEHOLDER.search(text), (c["id"], "looks like a template placeholder")
        if text in seen:
            continue
        seen[text] = c["id"]
        templates.append({"key": c["id"][:40], "level": 1, "description": c["title"][:500], "params": {}, "sparql": text})
    return {"version": 1, "prologue": "", "templates": templates}


def profile(fed):
    if fed["kind"] == "V":
        # a vertical federation has no local positions: every wellbore IRI is the same pseudonym at both sites
        return {"version": 1, "reference_predicates": [NPDV + "shortName"], "local_positions": [], "site_prefixes": []}
    local = []
    for pos in fed["localPositions"]:
        name, idx = pos.split("/")
        if name in npd.CLASSES:
            entry = {"predicate": RDF_TYPE, "index": int(idx)}      # class atoms are rdf:type atoms
        else:
            entry = {"predicate": NPDV + name, "index": int(idx)}
        if entry not in local:
            local.append(entry)
    prefixes = [{"site": i, "prefix": "urn:npd:" + fed["siteInfo"][s]["prefix"]}
                for i, s in enumerate(fed["sites"], start=1)]
    # Company is a class: a reference atom is identified by its predicate, so only shortName can be declared
    return {"version": 1, "reference_predicates": [NPDV + "shortName"], "local_positions": local,
            "site_prefixes": prefixes}


def scale_federation(fed, k):
    """The federation with every wellbore row repeated ``k`` times under new ids (a1 -> a1_0 ... a1_{k-1}).

    The company master data (the replicated reference layer) is not repeated. Answers that count wellbores
    grow with ``k``; answers about companies, fields or values stay the same."""
    out = copy.deepcopy(fed)
    out["name"] = f"{fed['name']} x{k}"
    for s_ in out["sites"]:
        for name, t in out["siteInfo"][s_]["tables"].items():
            if name == "company":
                continue
            t["rows"] = [[f"{r[0]}_{i}"] + r[1:] for i in range(k) for r in t["rows"]]
    return out


def centralized(fed):
    """The 'site' ALL that holds the data of every site in one database: the centralised (OBDF) baseline.

    Its tables are the union of the sites' tables with a ``site`` column, and its mapping builds the same IRIs
    (``{site}:wellbore/{id}``), so it answers every query of the federation with the same terms as the sites."""
    first = fed["sites"][0]
    prefix = fed["siteInfo"][first]["prefix"]
    tables = {}
    for s_ in fed["sites"]:
        for name, t in fed["siteInfo"][s_]["tables"].items():
            if name == "company":
                known = {r[0] for r in tables.get(name, {"rows": []})["rows"]}
                tab = tables.setdefault(name, {"cols": t["cols"], "rows": []})
                tab["rows"] += [r for r in t["rows"] if r[0] not in known]
            else:
                tab = tables.setdefault(name, {"cols": t["cols"] + ["site"], "rows": []})
                tab["rows"] += [r + [s_] for r in t["rows"]]
    mappings = copy.deepcopy(fed["siteInfo"][first]["mappings"])
    for m in mappings:
        for a in m["args"]:
            if a.get("tpl", "").startswith(prefix):
                a["tpl"] = "{site}:" + a["tpl"][len(prefix):]
    return {"name": "centralised", "prefix": "", "tables": tables, "mappings": mappings}


def write_federation(slug, fed, selected, with_all=False):
    d = OUT / slug
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    for s in fed["sites"]:
        (d / f"site_{s}.sql").write_text("\n".join(site_sql(fed["siteInfo"][s])) + "\n", encoding="utf-8")
        (d / f"site_{s}.obda").write_text(site_mapping(fed, s), encoding="utf-8")
    if with_all:
        info = centralized(fed)
        (d / "site_ALL.sql").write_text("\n".join(site_sql(info)) + "\n", encoding="utf-8")
        (d / "site_ALL.obda").write_text(site_mapping({"siteInfo": {"ALL": info}, "signature": fed["signature"]}, "ALL"),
                                         encoding="utf-8")
    (d / "ontology.ttl").write_text(ontology_ttl(fed), encoding="utf-8")
    (d / "catalog.json").write_text(json.dumps(catalog(selected), indent=1) + "\n", encoding="utf-8")
    (d / "profile.json").write_text(json.dumps(profile(fed), indent=1) + "\n", encoding="utf-8")
    (d / "federation.json").write_text(json.dumps(fed, indent=1) + "\n", encoding="utf-8")
    (d / "queries.json").write_text(json.dumps([{
        "id": c["id"], "title": c["title"], "category": c["category"], "phase1_ontology": c["ontology"],
        "query": c["query"], "sparql": hdn_sparql(c), "expect": c.get("expect", {}),
    } for c in selected], indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    shutil.copy(PHASE1 / "lib" / "oracle.py", d / "oracle.py")
    return d


def collision_federation():
    """The base federation where sites A and C give their wellbores no site prefix (A3(a) fails) and both hold a
    wellbore named x1, which therefore is the same IRI: one entity to the global graph, two unrelated wellbores to the
    sites. This is what A3 protects against, and it is invisible to a system that does not check the assumptions."""
    sites = npd.base_sites()
    sites["A"] = npd.site("A", "A:", well_prefix="",
                          exploration=sites["A"]["tables"]["wellbore_exploration"]["rows"] + [["x1", "WILDCAT", 40, 5, 11]],
                          development=sites["A"]["tables"]["wellbore_development"]["rows"])
    sites["C"] = npd.site("C", "C:", well_prefix="",
                          exploration=sites["C"]["tables"]["wellbore_exploration"]["rows"] + [["x1", "APPRAISAL", 60, 6, 12]],
                          development=sites["C"]["tables"]["wellbore_development"]["rows"])
    fed = npd.horizontal(sites, "NPD base federation, A3(a) violated and a colliding wellbore IRI")
    cq = lambda cid, title, query: {"id": cid, "category": "assumption violated (exposed)", "title": title,   # noqa: E731
                                    "federation": fed, "query": query, "ontology": True, "expect": {}}
    return fed, [
        cq("X01_count_exploration_wells", "COUNT(*) of exploration wellbores: x1 is one entity globally, two at the sites",
           {"head": [], "bodies": ["ExplorationWellbore(?w)"], "filters": [], "agg": {"fn": "COUNT", "arg": "*", "as": "?n"}}),
        cq("X02_purpose_and_days", "(purpose, days) pairs of one wellbore: the global graph combines the two sites' values of x1",
           {"head": ["?w", "?p", "?d"], "bodies": ["wellborePurpose(?w,?p), wellboreDrillingDays(?w,?d)"], "filters": []}),
    ]


if __name__ == "__main__":
    all_cases = [c for c in suite.build() if eligible(c)]
    OUT.mkdir(exist_ok=True)
    for name, slug in SLUGS.items():
        selected = [c for c in all_cases if c["federation"]["name"] == name]
        fed = next((c["federation"] for c in selected if c["federation"]["ontology"]), None)   # the variant with the axioms
        if fed is None:        # Phase 1 ran these without the ontology; the endpoints always have it
            fed = copy.deepcopy(selected[0]["federation"])
            fed["ontology"], fed["negative"] = npd.ontology()
        d = write_federation(slug, fed, selected, with_all=(slug == "base"))
        print(f"{slug}: {len(selected)} queries, {len(fed['sites'])} sites -> {d.relative_to(HERE)}")
        if slug == "base":
            for k in SCALES:
                big = scale_federation(fed, k)
                d = write_federation(f"base_x{k}", big, selected, with_all=True)
                print(f"base_x{k}: {len(selected)} queries, {sum(len(t['rows']) for s_ in big['sites'] for n, t in big['siteInfo'][s_]['tables'].items() if n != 'company')} wellbore rows -> {d.relative_to(HERE)}")
    fed, extra = collision_federation()
    d = write_federation("violating_A3a_collision", fed, extra)
    print(f"violating_A3a_collision: {len(extra)} queries, {len(fed['sites'])} sites -> {d.relative_to(HERE)}")
