"""Reading the targets of the NPD mapping (``mappings/postgres/npd-v2-ql.obda`` of the benchmark).

A target is ``<subject> <predicate> <object> .`` with the subject an IRI template, the predicate ``a`` or a prefixed name, and
the object a literal (a column with a datatype), a templated IRI (``npd:wellbore/{wlbNpdidWellbore}``) or a constant IRI.
"""
import re

TARGET = re.compile(r"^(\S+)\s+(\S+)\s+(.*?)\s*\.\s*$")
COLUMN = re.compile(r"\{([^}]+)\}")


def parse_targets(mapping_text):
    """``[(subject, predicate, object, kind)]``; ``kind`` is ``class``, ``literal``, ``iri-template`` or ``iri-constant``."""
    out = []
    for line in re.findall(r"^target\t\t(.*)$", mapping_text, re.M):
        m = TARGET.match(line.strip())
        if not m:
            raise ValueError(f"cannot read the target {line[:120]!r}")
        s, p, o = m.groups()
        if p == "a":
            kind = "class"
        elif re.search(r"\^\^|\"|@", o) or o.startswith("{"):
            kind = "literal"
        elif "{" in o:
            kind = "iri-template"
        else:
            kind = "iri-constant"
        out.append((s, p, o, kind))
    return out


def iri_columns(mapping_text):
    """Columns that take part in an IRI (subject and templated object IRIs): the ones whose values are identifiers."""
    cols = set()
    for s, _p, o, kind in parse_targets(mapping_text):
        cols.update(COLUMN.findall(s))
        if kind == "iri-template":
            cols.update(COLUMN.findall(o))
    return cols


def local_object_predicates(mapping_text):
    """Prefixed names of the predicates whose every mapped object is a templated IRI (copy-specific, hence local to a site)."""
    seen = {}
    for _s, p, _o, kind in parse_targets(mapping_text):
        if p == "a" or kind == "literal":
            continue
        seen.setdefault(p, set()).add(kind)
    return sorted(p for p, kinds in seen.items() if kinds == {"iri-template"})
