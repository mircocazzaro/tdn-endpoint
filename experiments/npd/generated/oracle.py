"""Independent reference semantics for the Phase 1 federations.

Nothing here decomposes a query, classifies it or looks at components: the
oracle answers a query the way a single graph database holding every site would,
and, separately, the way each site alone would.

* The graph of a site is built by applying its mapping assertions to its tables
  (``site_graph``); the global graph is the union of the sites' graphs.
* The ontology is applied by *materialisation* (a restricted chase over the
  positive inclusions), not by query rewriting; queries are then evaluated with
  RDFLib's SPARQL engine. The engine under test rewrites the query (PerfectRef)
  and evaluates its own homomorphism search, so the two share no code.
* Answers with an invented (anonymous) individual in a projected position are
  dropped: they are not certain answers.

``local_answer`` gives the "HDN as it is" result: each site answers on its own
graph and the central node merges the answers naively (union; for aggregates
the local aggregates are combined by sum, mean of means, median of medians,
min, max, with HAVING applied at the sites).

``check_assumptions`` re-derives, from the data and the profile alone, which of
the federation assumptions (A3(a)(b)(c), A4) hold, to be compared with the
verdict of the classifier.
"""
import re
from decimal import Decimal
from functools import lru_cache

from rdflib import BNode, Graph, Literal, Namespace, URIRef
from rdflib.namespace import RDF, XSD

NPDV = Namespace("http://sws.ifi.uio.no/vocab/npd-v2#")
IRI_BASE = "urn:npd:"
ATOM_RE = re.compile(r"([A-Za-z]\w*)\(([^)]*)\)")


# --- terms -------------------------------------------------------------------

def iri(value):
    return URIRef(IRI_BASE + str(value))


def literal(value):
    if isinstance(value, bool):
        return Literal(value)
    if isinstance(value, int):
        return Literal(value, datatype=XSD.integer)
    if isinstance(value, float):
        return Literal(Decimal(repr(value)), datatype=XSD.decimal)
    return Literal(str(value))


def term(value, kind):
    return iri(value) if kind == "iri" else literal(value)


def pred(name):
    return NPDV[name]


def to_py(t):
    """Back to the plain values the engine uses (IRIs without the base, numbers, strings)."""
    if t is None:
        return None
    if isinstance(t, URIRef):
        s = str(t)
        return s[len(IRI_BASE):] if s.startswith(IRI_BASE) else s
    v = t.toPython()
    if isinstance(v, Decimal):
        v = float(v)
    return v


def norm(v):
    """Comparable form of a result value: integral floats are ints, floats rounded to 3 places."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, (int, float)):
        r = round(float(v), 3)
        return int(r) if r == int(r) else r
    return v


def norm_rows(rows, ordered=False):
    out = [[norm(x) for x in r] for r in rows]
    return out if ordered else sorted(out, key=lambda r: [("" if x is None else str(x)) for x in r])


# --- graphs ------------------------------------------------------------------

def arg_value(arg, row, cols):
    if "tpl" in arg:
        return re.sub(r"\{(\w+)\}", lambda m: str(row[cols.index(m.group(1))]), arg["tpl"])
    return row[cols.index(arg["col"])]


def signature_of(fed):
    """``{predicate: [kind, ...]}``; kind is ``iri`` or ``lit``."""
    return fed["signature"]


def site_graph(fed, site):
    g = Graph()
    info = fed["siteInfo"][site]
    sig = signature_of(fed)
    for m in info["mappings"]:
        t = info["tables"][m["table"]]
        kinds = sig[m["pred"]]
        for row in t["rows"]:
            vals = [term(arg_value(a, row, t["cols"]), k) for a, k in zip(m["args"], kinds)]
            if len(vals) == 1:
                g.add((vals[0], RDF.type, pred(m["pred"])))
            else:
                g.add((vals[0], pred(m["pred"]), vals[1]))
    return g


def union(graphs):
    g = Graph()
    for x in graphs:
        for t in x:
            g.add(t)
    return g


# --- ontology: restricted chase ----------------------------------------------

def _holds(g, b, x):
    """Does individual ``x`` satisfy the basic concept ``b``?"""
    if b["k"] == "A":
        return (x, RDF.type, pred(b["n"])) in g
    if b["inv"]:
        return (None, pred(b["r"]), x) in g
    return (x, pred(b["r"]), None) in g


def chase(g, axioms, rounds=6):
    """A copy of ``g`` closed under the positive inclusions (anonymous individuals are blank nodes)."""
    out = Graph()
    for t in g:
        out.add(t)
    individuals = lambda: {s for s, _, _ in out if not isinstance(s, Literal)} | {   # noqa: E731
        o for _, _, o in out if not isinstance(o, Literal)}
    for _ in range(rounds):
        added = False
        for ax in axioms:
            lhs, rhs = ax["lhs"], ax["rhs"]
            if lhs["k"] == "A":
                xs = {s for s, _, _ in out.triples((None, RDF.type, pred(lhs["n"])))}
            elif lhs["inv"]:
                xs = {o for _, _, o in out.triples((None, pred(lhs["r"]), None)) if not isinstance(o, Literal)}
            else:
                xs = {s for s, _, _ in out.triples((None, pred(lhs["r"]), None))}
            for x in xs:
                if _holds(out, rhs, x):
                    continue
                if rhs["k"] == "A":
                    out.add((x, RDF.type, pred(rhs["n"])))
                elif rhs["inv"]:
                    out.add((BNode(), pred(rhs["r"]), x))
                else:
                    out.add((x, pred(rhs["r"]), BNode()))
                added = True
        if not added:
            break
    return out


def consistent(g, negative):
    """Violations of the negative inclusions in the (chased) graph: ``[(a, b, individual)]``."""
    bad = []
    for n in negative:
        xs = {s for s, _, _ in g.triples((None, RDF.type, pred(n["a"])))}
        ys = {s for s, _, _ in g.triples((None, RDF.type, pred(n["b"])))}
        bad += [(n["a"], n["b"], str(x)) for x in sorted(xs & ys, key=str)]
    return bad


# --- query -> SPARQL ---------------------------------------------------------

def parse_atoms(body):
    out = []
    for m in ATOM_RE.finditer(body):
        args = [a.strip() for a in m.group(2).split(",")]
        out.append((m.group(1), [float(a) if re.fullmatch(r"-?\d+\.\d+", a) else int(a)
                                 if re.fullmatch(r"-?\d+", a) else a for a in args]))
    return out


def _t(arg, kind):
    return arg if isinstance(arg, str) and arg.startswith("?") else term(arg, kind).n3()


def _body_sparql(body, filters, sig):
    lines = []
    for p, args in parse_atoms(body):
        kinds = sig[p]
        if len(args) == 1:
            lines.append(f"  {_t(args[0], kinds[0])} a <{pred(p)}> .")
        else:
            lines.append(f"  {_t(args[0], kinds[0])} <{pred(p)}> {_t(args[1], kinds[1])} .")
    for f in filters or []:
        def v(x):
            return x if isinstance(x, str) and x.startswith("?") else literal(x).n3()
        lines.append(f"  FILTER({v(f['l'])} {f['op']} {v(f['r'])})")
    return "\n".join(lines)


def to_sparql(q, sig, guard=True):
    """SPARQL of a query given as bodies (a union of conjunctive queries), head, filters, aggregate."""
    bodies = [_body_sparql(b, q.get("filters"), sig) for b in q["bodies"]]
    where = bodies[0] if len(bodies) == 1 else " UNION ".join("{\n" + b + "\n}" for b in bodies)
    agg, gb, head = q.get("agg"), q.get("groupBy") or [], q.get("head") or []
    if not agg:
        if not head:
            return f"ASK {{\n{where}\n}}"
        return f"SELECT DISTINCT {' '.join(head)} WHERE {{\n{where}\n}}"
    arg = agg["arg"]
    nulls = [v for v in gb + ([arg] if arg != "*" else [])]
    guard_text = "".join(f"\n  FILTER(!isBlank({v}))" for v in nulls) if guard else ""
    if agg["fn"] == "MEDIAN":
        cols = " ".join(gb + [arg])
        return f"SELECT {cols} WHERE {{\n{where}{guard_text}\n}}"
    inner = "*" if arg == "*" else arg
    expr = f"{agg['fn']}({'DISTINCT ' if agg.get('distinct') else ''}{inner})"
    sel = " ".join(gb + [f"({expr} AS {agg['as']})"])
    having = ""
    if q.get("having"):
        having = f"\nHAVING ({expr} {q['having']['op']} {q['having']['val']})"
    group = f"\nGROUP BY {' '.join(gb)}" if gb else ""
    return f"SELECT {sel} WHERE {{\n{where}{guard_text}\n}}{group}{having}"


# --- evaluation --------------------------------------------------------------

def lower_median(xs):
    if not xs:
        return 0
    s = sorted(xs)
    return s[(len(s) - 1) // 2]


def _agg_value(fn, vals, distinct):
    v = sorted(set(vals)) if distinct else vals
    if fn == "COUNT":
        return len(v)
    if fn == "SUM":
        return sum(v)
    if fn == "AVG":
        return sum(v) / len(v) if v else 0
    if fn == "MIN":
        return min(v) if v else None
    if fn == "MAX":
        return max(v) if v else None
    if fn == "MEDIAN":
        return lower_median(v)
    raise ValueError(fn)


def _having_ok(h, value):
    if not h:
        return True
    return {"<": value < h["val"], "<=": value <= h["val"], ">": value > h["val"],
            ">=": value >= h["val"], "=": value == h["val"], "!=": value != h["val"]}[h["op"]]


def evaluate(q, g, sig):
    """Answer of query ``q`` on graph ``g`` (already chased). Rows of plain values."""
    text = to_sparql(q, sig)
    res = g.query(text)
    agg, gb = q.get("agg"), q.get("groupBy") or []
    if not agg:
        if not q.get("head"):
            return [[]] if res.askAnswer else []
        rows = []
        for r in res:
            if any(isinstance(x, BNode) for x in r):
                continue                    # not a certain answer
            rows.append([to_py(x) for x in r])
        return rows
    if agg["fn"] == "MEDIAN":
        groups = {}
        for r in res:
            key = tuple(to_py(x) for x in r[:len(gb)])
            groups.setdefault(key, []).append(to_py(r[len(gb)]))
        out = [list(k) + [_agg_value("MEDIAN", vs, agg.get("distinct"))] for k, vs in groups.items()]
        if not gb and not out:
            out = [[0]]
        return [r for r in out if _having_ok(q.get("having"), r[-1])]
    rows = [[to_py(x) for x in r] for r in res]
    if not gb and not rows:
        # SPARQL 1.1, 18.5: without GROUP BY the solutions form one group, even when there are none
        # (RDFLib returns no row); COUNT, SUM and AVG of nothing are 0, MIN and MAX are unbound
        rows = [[None if agg["fn"] in ("MIN", "MAX") else 0]]
    return rows


def _has_solution(q, g, sig):
    """Does the body of ``q`` (any disjunct, filters included) have a solution on ``g``?"""
    body = {**q, "agg": None, "head": []}
    return bool(g.query(to_sparql(body, sig)).askAnswer)


def global_answer(fed, q, ontology=True):
    """The query on the union of the sites' graphs, with the ontology applied by materialisation."""
    g = union(site_graph(fed, s) for s in fed["sites"])
    if ontology:
        g = chase(g, fed.get("ontology") or [])
    return norm_rows(evaluate(q, g, fed["signature"]), ordered=bool(q.get("ordered")))


def local_answer(fed, q, ontology=True):
    """HDN as it is: each site answers alone, the central node merges naively."""
    sig = fed["signature"]
    per = {}
    agg = q.get("agg")
    for s in fed["sites"]:
        g = site_graph(fed, s)
        if ontology:
            g = chase(g, fed.get("ontology") or [])
        rows = evaluate(q, g, sig)
        if agg and not (q.get("groupBy") or []) and not _has_solution(q, g, sig):
            rows = []          # a site with no solution gives no row (the engine's HDN-as-is model)
        per[s] = rows
    agg = q.get("agg")
    if not agg:
        seen, rows = set(), []
        for s in fed["sites"]:
            for r in per[s]:
                k = repr(r)
                if k not in seen:
                    seen.add(k)
                    rows.append(r)
        return norm_rows(rows), per
    gb = q.get("groupBy") or []
    groups = {}
    for s in fed["sites"]:
        for r in per[s]:
            groups.setdefault(tuple(r[:len(gb)]), []).append(r[-1])
    rows = []
    for k, vs in groups.items():
        fn = agg["fn"]
        vs = [v for v in vs if v is not None]
        if fn == "AVG":
            v = sum(vs) / len(vs)
        elif fn == "MEDIAN":
            v = lower_median(vs)
        elif fn == "MIN":
            v = min(vs) if vs else None
        elif fn == "MAX":
            v = max(vs) if vs else None
        else:
            v = sum(vs)
        rows.append(list(k) + [v])
    if not rows and not gb and not q.get("having"):
        rows = [[None if agg["fn"] in ("MIN", "MAX") else 0]]
    return norm_rows(rows), per


# --- independent check of the federation assumptions --------------------------

def _check_vertical(fed, ontology):
    """Vertical federation: every fact of a group is at its host (F1); the reference layer is replicated (F4)."""
    bad = []
    host = {p: d["host"] for d in fed["groups"].values() for p in d["preds"]}
    for s in fed["sites"]:
        for m in fed["siteInfo"][s]["mappings"]:
            if m["pred"] in host and host[m["pred"]] != s:
                bad.append(("F1", f"{m['pred']} is mapped at {s}, its host is {host[m['pred']]}"))
    refs = set(fed.get("refPreds", []))
    layers = []
    for s in fed["sites"]:
        g = site_graph(fed, s)
        layers.append({(str(a), str(p), str(b)) for a, p, b in g
                       if (p == RDF.type and str(b).rsplit("#", 1)[-1] in refs)
                       or str(p).rsplit("#", 1)[-1] in refs})
    if any(layer != layers[0] for layer in layers[1:]):
        bad.append(("F4", "the reference layer differs between sites"))
    if ontology and fed.get("negative"):
        g = chase(union(site_graph(fed, s) for s in fed["sites"]), fed.get("ontology") or [])
        bad += [("A4", f"{x} is both {a} and {b}") for a, b, x in consistent(g, fed["negative"])]
    return bad


def check_assumptions(fed, ontology=True):
    """Assumptions that do not hold, derived from the data and the profile: ``[(id, why)]``.

    A3(a) every local position is filled only by IRI templates with the prefix of the site;
    A3(b) the prefixes are pairwise incomparable and no value in a non-local position starts with one;
    A3(c) the replicated reference layer is the same at every site;
    A4     the global graph, with the ontology applied, satisfies the negative inclusions.
    """
    bad = []
    prefixes = {s: fed["siteInfo"][s].get("prefix", "") for s in fed["sites"]}
    local = set(fed.get("localPositions", []))
    if fed["kind"] == "V":
        return _check_vertical(fed, ontology)
    for s in fed["sites"]:
        for m in fed["siteInfo"][s]["mappings"]:
            for i, a in enumerate(m["args"], start=1):
                if f"{m['pred']}/{i}" in local:
                    tpl = a.get("tpl", "")
                    if not tpl or not prefixes[s] or not tpl.startswith(prefixes[s]):
                        bad.append(("A3(a)", f"{s}: ({m['pred']}, {i}) is not filled by a template with prefix "
                                             f"{prefixes[s]!r}"))
    ps = [p for p in prefixes.values()]
    if any(p == "" for p in ps) or any(a != b and b.startswith(a) for a in ps for b in ps):
        bad.append(("A3(b)", "site prefixes are empty or comparable"))
    if any(b[0] == "A3(a)" for b in bad):
        # without the prefix a local constant of one site can coincide with one of another site
        bad.append(("A3(b)", "local constants of different sites can coincide (A3(a) fails)"))
    if fed["kind"] == "H":
        for s in fed["sites"]:
            for m in fed["siteInfo"][s]["mappings"]:
                t = fed["siteInfo"][s]["tables"][m["table"]]
                for i, a in enumerate(m["args"], start=1):
                    if f"{m['pred']}/{i}" in local:
                        continue
                    for row in t["rows"]:
                        v = arg_value(a, row, t["cols"])
                        if isinstance(v, str) and any(pr and v.startswith(pr) for pr in ps):
                            bad.append(("A3(b)", f"shared value {v!r} starts with a site prefix"))
    refs = set(fed.get("refPreds", []))
    layers = []
    for s in fed["sites"]:
        g = site_graph(fed, s)
        layers.append({(str(a), str(p), str(b)) for a, p, b in g
                       if (p == RDF.type and str(b).rsplit("#", 1)[-1] in refs)
                       or str(p).rsplit("#", 1)[-1] in refs})
    if any(layer != layers[0] for layer in layers[1:]):
        bad.append(("A3(c)", "the reference layer differs between sites"))
    if ontology and fed.get("negative"):
        g = chase(union(site_graph(fed, s) for s in fed["sites"]), fed.get("ontology") or [])
        for a, b, x in consistent(g, fed["negative"]):
            bad.append(("A4", f"{x} is both {a} and {b}"))
    seen, out = set(), []
    for item in bad:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out
