"""Random federations and queries in the NPD vocabulary, with fixed seeds, and the shrinker.

``random_case(seed, index)`` always gives the same case: the generator is seeded with ``(seed, index)``.
Federations are valid (they satisfy the assumptions); the violations are the hand-written V cases.

Queries are unions of conjunctive queries made of one to three "wellbore components" (a wellbore variable
with a class, an operator company, a purpose, drilling days, a planned content, a field), joined through a
shared company, field, drilling-days or purpose variable, with optional reference atom, filters,
and an optional aggregate (with grouping and HAVING). Aggregates run with or without the ontology: with it, the multiplicity is mult(q, sat(G), t) (Section 6.5, patch P5).
"""
import copy
import random

from . import npd

PURPOSES = ["WILDCAT", "APPRAISAL"]
CONTENTS = ["OIL", "GAS"]
COMPANIES = [5, 6, 7]
FIELDS = [11, 12, 13]
DAYS = [20, 30, 40, 50]


def random_federation(rnd, ontology):
    names = ["A", "B", "C"][:rnd.choice([2, 2, 3])]
    sites = {}
    for n in names:
        low = n.lower()
        exploration = [(f"{low}{i}", rnd.choice(PURPOSES), rnd.choice(DAYS), rnd.choice(COMPANIES), rnd.choice(FIELDS))
                       for i in range(rnd.randint(0, 5))]
        development = [(f"{low}d{i}", rnd.choice(COMPANIES), rnd.choice(FIELDS), rnd.choice(CONTENTS))
                       for i in range(rnd.randint(0, 4))]
        sites[n] = npd.site(n, n + ":", exploration, development)
    return npd.horizontal(sites, "random federation", ontology)


def _component(rnd, i, shared):
    """Atoms of wellbore component ``i``; ``shared`` is the join variable (or None) among the components."""
    w = f"?w{i}"
    kind = rnd.choice(["exp", "exp", "dev", "none"])
    atoms = []
    if kind != "none" and rnd.random() < 0.7:
        atoms.append(("ExplorationWellbore" if kind == "exp" else "DevelopmentWellbore") + f"({w})")
    company = shared if shared == "?c" else (rnd.choice([f"npd:company/{c}" for c in COMPANIES]) if rnd.random() < 0.3
                                             else f"?c{i}")
    if rnd.random() < 0.8 or shared == "?c":
        atoms.append(f"drillingOperatorCompany({w},{company})")
    if kind == "exp":
        if rnd.random() < 0.6:
            atoms.append(f"wellborePurpose({w},{shared if shared == '?p' else rnd.choice(PURPOSES + [f'?p{i}'])})")
        if rnd.random() < 0.6 or shared == "?d":
            atoms.append(f"wellboreDrillingDays({w},{shared if shared == '?d' else f'?d{i}'})")
        if rnd.random() < 0.3 or shared == "?f":
            atoms.append(f"explorationWellboreForField({w},{shared if shared == '?f' else f'?f{i}'})")
    elif kind == "dev":
        if rnd.random() < 0.5:
            atoms.append(f"wellborePlannedContent({w},{rnd.choice(CONTENTS + [f'?t{i}'])})")
        if rnd.random() < 0.3 or shared == "?f":
            atoms.append(f"developmentWellboreForField({w},{shared if shared == '?f' else f'?f{i}'})")
    if not atoms:
        atoms.append(f"drillingOperatorCompany({w},{company})")
    return atoms


def _vars(body):
    out = []
    for token in body.replace("(", " ").replace(")", " ").replace(",", " ").split():
        if token.startswith("?") and token not in out:
            out.append(token)
    return out


def random_query(rnd):
    ncomp = rnd.choice([1, 1, 2, 2, 3])
    shared = rnd.choice(["?c", "?f", "?d", "?p", None]) if ncomp > 1 else None
    atoms = []
    for i in range(1, ncomp + 1):
        atoms += _component(rnd, i, shared)
    if rnd.random() < 0.2:
        atoms.append("shortName(?c,?s)" if "?c" in " ".join(atoms) else "shortName(npd:company/5,?s)")
    body = ", ".join(atoms)
    variables = _vars(body)
    day_vars = [v for v in variables if v.startswith("?d")]
    filters = []
    if day_vars and rnd.random() < 0.3:
        filters.append({"l": rnd.choice(day_vars), "op": rnd.choice(["<", ">=", ">"]), "r": rnd.choice([30, 40])})
    if len(day_vars) > 1 and rnd.random() < 0.3:
        filters.append({"l": day_vars[0], "op": "<", "r": day_vars[1]})
    query = {"bodies": [body], "filters": filters}
    ontology = rnd.random() < 0.6
    if rnd.random() < 0.35:        # an aggregate
        fn = rnd.choice(["COUNT", "COUNT", "SUM", "AVG", "MIN", "MAX", "MEDIAN", "COUNT_DISTINCT"])
        if fn in ("SUM", "AVG", "MIN", "MAX", "MEDIAN") and not day_vars:
            fn = "COUNT"
        numeric = fn in ("SUM", "AVG", "MIN", "MAX", "MEDIAN")
        if fn == "COUNT_DISTINCT":
            agg = {"fn": "COUNT", "arg": rnd.choice(variables), "distinct": True, "as": "?r"}
        elif numeric:
            agg = {"fn": fn, "arg": rnd.choice(day_vars), "as": "?r"}
        else:
            agg = {"fn": "COUNT", "arg": "*", "as": "?r"}
        groupable = [v for v in variables if v not in day_vars and v != agg["arg"]]
        query.update(head=[], agg=agg)
        if groupable and rnd.random() < 0.5:
            query["groupBy"] = [rnd.choice(groupable)]
            if rnd.random() < 0.3:
                query["having"] = {"op": ">=", "val": rnd.choice([1, 2])}
    else:
        head = [v for v in variables if rnd.random() < 0.5] or variables[:1]
        query["head"] = [] if rnd.random() < 0.1 else head
        if rnd.random() < 0.2:     # a second disjunct: same variables, other constants and classes
            b2 = body.replace("ExplorationWellbore", "DevelopmentWellbore") if rnd.random() < 0.5 else \
                body.replace("WILDCAT", "APPRAISAL").replace("OIL", "GAS")
            if b2 != body and all(v in _vars(b2) for v in query["head"]):
                query["bodies"].append(b2)
    return query, ontology


def random_case(seed, index):
    rnd = random.Random(seed * 100003 + index)
    query, ontology = random_query(rnd)
    fed = random_federation(rnd, ontology)
    return {"id": f"R{seed}_{index:04d}", "category": "random", "title": "random case", "federation": fed,
            "query": query, "ontology": ontology, "expect": {}}


# --- random federations that break one assumption -----------------------------------

BREAKS = ["A3a", "A3b_comparable", "A3b_leak", "A3c", "A4"]
BOTH = {"head": ["?c"], "bodies": ["ExplorationWellbore(?w1), drillingOperatorCompany(?w1,?c), "
                                   "DevelopmentWellbore(?w2), drillingOperatorCompany(?w2,?c)"]}


def _retemplate(info, old, new):
    for m in info["mappings"]:
        for a in m["args"]:
            if a.get("tpl", "").startswith(old):
                a["tpl"] = new + a["tpl"][len(old):]


def random_violation_case(seed, index):
    """A valid random federation with one assumption broken, and the query 'companies with both kinds of wellbore'."""
    rnd = random.Random(seed * 100003 + index + 7)
    fed = random_federation(rnd, True)
    kind = rnd.choice(BREAKS)
    names = fed["sites"]
    s = rnd.choice(names)
    info = fed["siteInfo"][s]
    if kind == "A3a":                      # local positions of site s without its prefix
        _retemplate(info, info["prefix"], "")
    elif kind == "A3b_comparable":         # the prefix of s extends the prefix of another site
        other = rnd.choice([n for n in names if n != s])
        new = fed["siteInfo"][other]["prefix"] + s + ":"
        _retemplate(info, info["prefix"], new)
        info["prefix"] = new
    elif kind == "A3b_leak":               # the shared company IRIs of s start with another site's prefix
        other = rnd.choice([n for n in names if n != s])
        _retemplate(info, "npd:company/", fed["siteInfo"][other]["prefix"] + "company/")
    elif kind == "A3c":                    # one company missing from the replicated table of s
        info["tables"]["company"]["rows"] = info["tables"]["company"]["rows"][:-1]
    elif kind == "A4":                     # a wellbore that is both exploration and development (disjoint classes)
        exp = info["tables"]["wellbore_exploration"]["rows"]
        if not exp:
            exp.append([f"{s.lower()}x", "WILDCAT", 30, 5, 11])
        info["tables"]["wellbore_development"]["rows"].append([exp[0][0], exp[0][3], exp[0][4], "OIL"])
    fed["name"] = f"random federation breaking {kind}"
    return {"id": f"X{seed}_{index:04d}_{kind}", "category": "random violation", "title": f"random, breaks {kind}",
            "federation": fed, "query": BOTH, "ontology": True, "expect": {"class": "rejected"}}


# --- shrinking -------------------------------------------------------------------

def _reductions(case):
    """Cases that are one step smaller than ``case``."""
    out = []
    q = case["query"]
    if len(q["bodies"]) > 1:
        for i in range(len(q["bodies"])):
            c = copy.deepcopy(case)
            del c["query"]["bodies"][i]
            out.append(c)
    for bi, body in enumerate(q["bodies"]):
        atoms = [a.strip() + ")" for a in body.split("),") if a.strip()]
        atoms = [a if a.endswith(")") else a + ")" for a in atoms]
        atoms = [a.replace("))", ")") for a in atoms]
        if len(atoms) > 1:
            for k in range(len(atoms)):
                rest = atoms[:k] + atoms[k + 1:]
                c = copy.deepcopy(case)
                c["query"]["bodies"][bi] = ", ".join(rest)
                if all(v in _vars(c["query"]["bodies"][bi]) for v in
                       c["query"].get("head", []) + c["query"].get("groupBy", []) +
                       ([c["query"]["agg"]["arg"]] if c["query"].get("agg") and c["query"]["agg"]["arg"] != "*" else [])):
                    out.append(c)
    for key in ("having", "groupBy"):
        if q.get(key):
            c = copy.deepcopy(case)
            del c["query"][key]
            out.append(c)
    for i in range(len(q.get("filters", []))):
        c = copy.deepcopy(case)
        del c["query"]["filters"][i]
        out.append(c)
    fed = case["federation"]
    for s in fed["sites"]:
        for t, tab in fed["siteInfo"][s]["tables"].items():
            for r in range(len(tab["rows"])):
                if t == "company":
                    continue
                c = copy.deepcopy(case)
                del c["federation"]["siteInfo"][s]["tables"][t]["rows"][r]
                out.append(c)
    return out


def shrink(case, still_fails, max_rounds=60):
    """Smallest case reachable by single reductions that ``still_fails`` (a batch predicate)."""
    cur = case
    for _ in range(max_rounds):
        cands = _reductions(cur)
        if not cands:
            break
        flags = still_fails(cands)
        nxt = next((c for c, f in zip(cands, flags) if f), None)
        if nxt is None:
            break
        cur = nxt
    return cur
