"""Extract from npd-v2-ql.owl the DL-Lite fragment over the vocabulary of the Phase 1 federations.

The engine's PerfectRef handles positive inclusions between basic concepts
(``A``, ``exists R``, ``exists R-``) and negative inclusions between named
classes. From the NPD ontology we keep, for the vocabulary below only:

* ``A <= B``                 subclass axioms between named classes;
* ``exists R <= A``          domain of R;      ``exists R- <= A``  range of R;
* ``A <= exists R``          existential restrictions (the filler is dropped: ``exists R.C`` becomes
                             ``exists R``, a weaker axiom; the oracle uses the same fragment);
* ``A disjoint B``           negative inclusions.

Excluded and counted in the output (the engine does not implement them): role inclusions
(``R <= S``), inverse-role axioms, qualified existentials on the left, symmetric roles.

    python experiments/phase1/npd/extract_ontology.py
"""
import json
import sys
from pathlib import Path

from rdflib import BNode, Graph, OWL, RDF, RDFS, URIRef

HERE = Path(__file__).resolve().parent
OWL_FILE = HERE.parents[1] / "npd-benchmark" / "ontology" / "npd-v2-ql.owl"
NPDV = "http://sws.ifi.uio.no/vocab/npd-v2#"

CLASSES = ["Wellbore", "ExplorationWellbore", "DevelopmentWellbore", "ShallowWellbore", "Company", "Field"]
ROLES = ["drillingOperatorCompany", "explorationWellboreForField", "developmentWellboreForField"]
ATTRIBUTES = ["wellborePurpose", "wellboreDrillingDays", "wellborePlannedContent", "shortName"]
VOCAB = set(CLASSES) | set(ROLES) | set(ATTRIBUTES)


def local(x):
    return str(x)[len(NPDV):] if isinstance(x, URIRef) and str(x).startswith(NPDV) else None


def basic(node, g):
    """Basic concept of an OWL node: ``A``, ``exists R`` or ``exists R-`` (None if not expressible)."""
    if isinstance(node, URIRef):
        n = local(node)
        return {"k": "A", "n": n} if n in CLASSES else None
    if isinstance(node, BNode) and (node, RDF.type, OWL.Restriction) in g:
        on = g.value(node, OWL.onProperty)
        if g.value(node, OWL.someValuesFrom) is None:
            return None
        if isinstance(on, BNode):
            inv = g.value(on, OWL.inverseOf)
            return {"k": "E", "r": local(inv), "inv": True}
        return {"k": "E", "r": local(on), "inv": False}
    return None


def in_vocab(b):
    return b is not None and (b["n"] if b["k"] == "A" else b["r"]) in VOCAB


def text(b):
    return b["n"] if b["k"] == "A" else "exists " + b["r"] + ("-" if b["inv"] else "")


def main():
    g = Graph()
    g.parse(str(OWL_FILE), format="xml")
    axioms, seen = [], set()

    def add(lhs, rhs, note):
        key = json.dumps([lhs, rhs], sort_keys=True)
        if key not in seen and lhs != rhs:
            seen.add(key)
            axioms.append({"lhs": lhs, "rhs": rhs, "note": note})

    for s, o in g.subject_objects(RDFS.subClassOf):
        lhs, rhs = basic(s, g), basic(o, g)
        if in_vocab(lhs) and in_vocab(rhs):
            add(lhs, rhs, "subclass" if rhs["k"] == "A" else "existential restriction")
    for p in set(g.subjects(RDF.type, OWL.ObjectProperty)) | set(g.subjects(RDF.type, OWL.DatatypeProperty)):
        r = local(p)
        if r not in VOCAB:
            continue
        d, rg = basic(g.value(p, RDFS.domain), g), basic(g.value(p, RDFS.range), g)
        if in_vocab(d):
            add({"k": "E", "r": r, "inv": False}, d, "domain")
        if in_vocab(rg) and (p, RDF.type, OWL.ObjectProperty) in g:
            add({"k": "E", "r": r, "inv": True}, rg, "range")
    negative = []
    for a, b in g.subject_objects(OWL.disjointWith):
        if local(a) in CLASSES and local(b) in CLASSES and {"a": local(b), "b": local(a)} not in negative:
            negative.append({"a": local(a), "b": local(b), "note": "disjointWith"})
    # an AllDisjointClasses axiom lists its members too
    for ax in g.subjects(RDF.type, OWL.AllDisjointClasses):
        members = [local(m) for m in g.items(g.value(ax, OWL.members))] if g.value(ax, OWL.members) else []
        members = [m for m in members if m in CLASSES]
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                pair = {"a": a, "b": b, "note": "AllDisjointClasses"}
                if pair not in negative and {"a": b, "b": a, "note": "AllDisjointClasses"} not in negative:
                    negative.append(pair)

    excluded = {"role inclusions (subPropertyOf) in the vocabulary": [
        {"sub": local(s), "super": local(o)} for s, o in g.subject_objects(RDFS.subPropertyOf)
        if local(s) in VOCAB and local(o) is not None],
        "inverse-role axioms in the vocabulary": [local(s) for s in g.subjects(OWL.inverseOf, None)
                                                  if local(s) in VOCAB]}
    doc = {"source": "npd-benchmark/ontology/npd-v2-ql.owl (ontop/npd-benchmark, commit of the clone)",
           "namespace": NPDV, "classes": CLASSES, "roles": ROLES, "attributes": ATTRIBUTES,
           "axioms": axioms, "negative": negative, "excluded": excluded}
    out = HERE / "ontology_fragment.json"
    out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(axioms)} positive axioms, {len(negative)} negative; wrote {out.name}")
    for a in axioms:
        print("  ", text(a["lhs"]), "<=", text(a["rhs"]), f"  [{a['note']}]")
    for n in negative:
        print("   disjoint:", n["a"], n["b"])
    print("excluded:", json.dumps(excluded))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
