"""Small federations in the NPD domain, in the format of the engine (and of the oracle).

Vocabulary (real NPD terms, ``npdv:``): the classes ExplorationWellbore, DevelopmentWellbore
and Wellbore, the roles drillingOperatorCompany, explorationWellboreForField and
developmentWellboreForField, and the attributes wellborePurpose, wellboreDrillingDays,
wellborePlannedContent and shortName. The ontology is the DL-Lite fragment of
``npd-v2-ql.owl`` extracted by ``npd/extract_ontology.py``.

Horizontal federation (``kind: H``): every site holds its own wellbores. Wellbore IRIs are local
to a site (prefix ``A:``, ``B:``, ``C:``); company and field IRIs are shared across sites
(``npd:company/5``); the company master data (``Company``, ``shortName``) is the replicated
reference layer. Vertical federation (``kind: V``): one site hosts the operations of the wells,
another their geology, joined on the (pseudonymous) wellbore IRI.

Tables use the NPD column vocabulary (wlbPurpose, wlbDrillingDays...) in simplified form: each
mapping assertion reads a single table, as the engine requires (assumption A1).
"""
import json
from pathlib import Path

ONTOLOGY_FILE = Path(__file__).resolve().parents[1] / "npd" / "ontology_fragment.json"

CLASSES = ["Wellbore", "ExplorationWellbore", "DevelopmentWellbore", "ShallowWellbore", "Company", "Field"]
SIGNATURE = {
    "Wellbore": ["iri"], "ExplorationWellbore": ["iri"], "DevelopmentWellbore": ["iri"],
    "ShallowWellbore": ["iri"], "Company": ["iri"], "Field": ["iri"],
    "drillingOperatorCompany": ["iri", "iri"],
    "explorationWellboreForField": ["iri", "iri"],
    "developmentWellboreForField": ["iri", "iri"],
    "wellborePurpose": ["iri", "lit"], "wellboreDrillingDays": ["iri", "lit"],
    "wellborePlannedContent": ["iri", "lit"], "shortName": ["iri", "lit"],
}
LOCAL_POSITIONS = ["Wellbore/1", "ExplorationWellbore/1", "DevelopmentWellbore/1", "ShallowWellbore/1",
                   "drillingOperatorCompany/1", "explorationWellboreForField/1",
                   "developmentWellboreForField/1", "wellborePurpose/1", "wellboreDrillingDays/1",
                   "wellborePlannedContent/1"]
REF_PREDS = ["Company", "shortName"]

COMPANIES = [(5, "EQN"), (6, "AKERBP"), (7, "VAR"), (8, "LUNDIN"), (9, "DNO")]


def ontology():
    doc = json.loads(ONTOLOGY_FILE.read_text(encoding="utf-8"))
    return doc["axioms"], doc["negative"]


def _co(x):
    return "npd:company/{%s}" % x


def _fld(x):
    return "npd:field/{%s}" % x


def site(name, prefix, exploration=(), development=(), companies=COMPANIES, well_prefix=None,
         company_tpl=None):
    """Tables and mappings of one site.

    ``exploration``: rows ``(id, purpose, days, operator, field)``; ``development``:
    ``(id, operator, field, content)``. ``well_prefix`` overrides the prefix of the wellbore IRI
    templates (to build federations that break the typing assumption).
    """
    wp = prefix if well_prefix is None else well_prefix
    w = wp + "wellbore/{id}"
    comp = company_tpl or "npd:company/{id}"
    tables = {
        "wellbore_exploration": {"cols": ["id", "wlbPurpose", "wlbDrillingDays", "wlbOperator", "wlbField"],
                                 "rows": [list(r) for r in exploration]},
        "wellbore_development": {"cols": ["id", "wlbOperator", "wlbField", "wlbPlannedContent"],
                                 "rows": [list(r) for r in development]},
        "company": {"cols": ["id", "cmpShortName"], "rows": [list(r) for r in companies]},
    }
    op = comp.replace("{id}", "{wlbOperator}")
    mappings = [
        {"pred": "ExplorationWellbore", "table": "wellbore_exploration", "args": [{"tpl": w}]},
        {"pred": "wellborePurpose", "table": "wellbore_exploration", "args": [{"tpl": w}, {"col": "wlbPurpose"}]},
        {"pred": "wellboreDrillingDays", "table": "wellbore_exploration",
         "args": [{"tpl": w}, {"col": "wlbDrillingDays"}]},
        {"pred": "drillingOperatorCompany", "table": "wellbore_exploration", "args": [{"tpl": w}, {"tpl": op}]},
        {"pred": "explorationWellboreForField", "table": "wellbore_exploration",
         "args": [{"tpl": w}, {"tpl": _fld("wlbField")}]},
        {"pred": "DevelopmentWellbore", "table": "wellbore_development", "args": [{"tpl": w}]},
        {"pred": "drillingOperatorCompany", "table": "wellbore_development", "args": [{"tpl": w}, {"tpl": op}]},
        {"pred": "developmentWellboreForField", "table": "wellbore_development",
         "args": [{"tpl": w}, {"tpl": _fld("wlbField")}]},
        {"pred": "wellborePlannedContent", "table": "wellbore_development",
         "args": [{"tpl": w}, {"col": "wlbPlannedContent"}]},
        {"pred": "Company", "table": "company", "args": [{"tpl": comp}]},
        {"pred": "shortName", "table": "company", "args": [{"tpl": comp}, {"col": "cmpShortName"}]},
    ]
    return {"name": f"Site {name}", "prefix": prefix, "engine": "PostgreSQL", "tables": tables,
            "mappings": mappings}


def horizontal(sites, name="NPD horizontal federation", with_ontology=True):
    """``sites``: ``{name: siteInfo}``."""
    axioms, negative = ontology()
    fed = {"kind": "H", "name": name, "sites": list(sites), "siteInfo": dict(sites),
           "localPositions": list(LOCAL_POSITIONS), "refPreds": list(REF_PREDS),
           "signature": dict(SIGNATURE)}
    if with_ontology:
        fed["ontology"], fed["negative"] = axioms, negative
    else:
        fed["ontology"], fed["negative"] = [], []
    return fed


def vertical(operations, geology, name="NPD vertical federation", with_ontology=True,
             companies=COMPANIES):
    """One site hosts the operations of the wells, the other their geology; both hold the company master data.

    ``operations``: rows ``(id, operator, field)`` of exploration wells; ``geology``: rows
    ``(id, purpose, days)``. Wellbore IRIs are the same pseudonym at both sites (no prefix).
    """
    w = "npd:wellbore/{id}"
    comp = "npd:company/{id}"
    ref_tables = {"company": {"cols": ["id", "cmpShortName"], "rows": [list(r) for r in companies]}}
    ref_maps = [{"pred": "Company", "table": "company", "args": [{"tpl": comp}]},
                {"pred": "shortName", "table": "company", "args": [{"tpl": comp}, {"col": "cmpShortName"}]}]
    ops = {"name": "Operations site O", "prefix": "", "engine": "PostgreSQL",
           "tables": {"wellbore_operations": {"cols": ["id", "wlbOperator", "wlbField"],
                                              "rows": [list(r) for r in operations]}, **ref_tables},
           "mappings": [
               {"pred": "ExplorationWellbore", "table": "wellbore_operations", "args": [{"tpl": w}]},
               {"pred": "drillingOperatorCompany", "table": "wellbore_operations",
                "args": [{"tpl": w}, {"tpl": "npd:company/{wlbOperator}"}]},
               {"pred": "explorationWellboreForField", "table": "wellbore_operations",
                "args": [{"tpl": w}, {"tpl": "npd:field/{wlbField}"}]}, *ref_maps]}
    geo = {"name": "Geology site G", "prefix": "", "engine": "DuckDB",
           "tables": {"wellbore_geology": {"cols": ["id", "wlbPurpose", "wlbDrillingDays"],
                                           "rows": [list(r) for r in geology]}, **ref_tables},
           "mappings": [
               {"pred": "wellborePurpose", "table": "wellbore_geology", "args": [{"tpl": w}, {"col": "wlbPurpose"}]},
               {"pred": "wellboreDrillingDays", "table": "wellbore_geology",
                "args": [{"tpl": w}, {"col": "wlbDrillingDays"}]}, *ref_maps]}
    axioms, negative = ontology()
    fed = {"kind": "V", "name": name, "sites": ["O", "G"], "siteInfo": {"O": ops, "G": geo},
           "groups": {"operations": {"host": "O", "preds": ["ExplorationWellbore", "drillingOperatorCompany",
                                                            "explorationWellboreForField"]},
                      "geology": {"host": "G", "preds": ["wellborePurpose", "wellboreDrillingDays"]}},
           "localPositions": [], "refPreds": list(REF_PREDS), "signature": dict(SIGNATURE)}
    fed["ontology"], fed["negative"] = (axioms, negative) if with_ontology else ([], [])
    return fed


# --- the base three-site federation -------------------------------------------

def base_sites():
    """Three sites with a few dozen facts; companies and fields recur across sites."""
    return {
        "A": site("A", "A:",
                  exploration=[("a1", "WILDCAT", 40, 5, 11), ("a2", "WILDCAT", 55, 6, 11),
                               ("a3", "APPRAISAL", 30, 5, 12), ("a4", "WILDCAT", 70, 7, 13),
                               ("a5", "APPRAISAL", 25, 8, 15)],
                  development=[("a6", 5, 11, "OIL"), ("a7", 6, 12, "GAS")]),
        "B": site("B", "B:",
                  exploration=[("b1", "WILDCAT", 60, 6, 11), ("b2", "APPRAISAL", 30, 9, 14)],
                  development=[("b3", 5, 12, "OIL"), ("b4", 7, 13, "OIL"), ("b5", 7, 13, "GAS")]),
        "C": site("C", "C:",
                  exploration=[("c1", "WILDCAT", 45, 5, 12)],
                  development=[("c2", 6, 11, "OIL"), ("c3", 8, 16, "OIL")]),
    }


def base(with_ontology=True):
    return horizontal(base_sites(), "NPD base federation (3 sites)", with_ontology)


def uneven_days(with_ontology=False):
    """Two sites whose local medians differ from the global one: days 1,2,3 at A and 10,20,30,40 at B."""
    sites = {"A": site("A", "A:", exploration=[(f"a{i}", "WILDCAT", d, 5, 11) for i, d in enumerate((1, 2, 3), 1)]),
             "B": site("B", "B:", exploration=[(f"b{i}", "WILDCAT", d, 5, 11) for i, d in enumerate((10, 20, 30, 40), 1)])}
    return horizontal(sites, "NPD, uneven drilling days (2 sites)", with_ontology)


# --- the decisive example ------------------------------------------------------

def decisive(with_ontology=True):
    """Company 9 has an exploration wellbore at A and a development wellbore at B, and nothing else.

    No site alone holds an exploration and a development wellbore of company 9, so the answer
    'companies with both kinds of wellbore' lives only in the join across the sites. Company 7 has only
    a development wellbore (it must not be in the answer: it makes a wrong join visible), and company 6
    has exploration wellbores at both sites (for filters across sites).
    """
    sites = {
        "A": site("A", "A:", exploration=[("a1", "WILDCAT", 40, 9, 11), ("a2", "WILDCAT", 50, 5, 12),
                                          ("a4", "APPRAISAL", 80, 6, 11)],
                  development=[("a3", 5, 12, "OIL"), ("a5", 7, 13, "GAS")]),
        "B": site("B", "B:", exploration=[("b1", "APPRAISAL", 30, 6, 13)],
                  development=[("b2", 9, 11, "OIL"), ("b3", 6, 13, "GAS")]),
    }
    return horizontal(sites, "NPD decisive example (2 sites)", with_ontology)


# --- federations that break an assumption --------------------------------------

def broken(kind):
    """The base federation with one assumption violated. ``kind`` names the violation."""
    sites = base_sites()
    if kind == "A3a":     # site C fills a local position without its prefix
        sites["C"] = site("C", "C:", exploration=[("c1", "WILDCAT", 45, 5, 12)],
                          development=[("c2", 6, 11, "OIL"), ("c3", 8, 14, "OIL")], well_prefix="")
    elif kind == "A3b_comparable":    # the prefix of C extends the prefix of A
        sites["C"] = site("C", "A:C:", exploration=[("c1", "WILDCAT", 45, 5, 12)],
                          development=[("c2", 6, 11, "OIL"), ("c3", 8, 14, "OIL")])
    elif kind == "A3b_leak":      # a shared company code is spelled with the prefix of a site
        sites["B"] = site("B", "B:", exploration=[("b1", "WILDCAT", 60, 6, 11), ("b2", "APPRAISAL", 30, 9, 14)],
                          development=[("b3", 5, 12, "OIL"), ("b4", 7, 13, "OIL"), ("b5", 7, 13, "GAS")],
                          company_tpl="A:company/{id}")
    elif kind == "A3c":           # the replicated reference layer differs at site B
        sites["B"] = site("B", "B:", exploration=[("b1", "WILDCAT", 60, 6, 11), ("b2", "APPRAISAL", 30, 9, 14)],
                          development=[("b3", 5, 12, "OIL"), ("b4", 7, 13, "OIL"), ("b5", 7, 13, "GAS")],
                          companies=COMPANIES[:3])
    elif kind == "A4":            # a wellbore that is both exploration and development: disjoint classes
        sites["A"] = site("A", "A:",
                          exploration=[("a1", "WILDCAT", 40, 5, 11), ("a2", "WILDCAT", 55, 6, 11),
                                       ("a3", "APPRAISAL", 30, 5, 12), ("a4", "WILDCAT", 70, 7, 13),
                                       ("a5", "APPRAISAL", 25, 8, 12)],
                          development=[("a6", 5, 11, "OIL"), ("a7", 6, 12, "GAS"), ("a1", 5, 11, "OIL")])
    else:
        raise ValueError(kind)
    return horizontal(sites, f"NPD base federation, violating {kind}")
