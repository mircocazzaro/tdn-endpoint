"""The hand-written Phase 1 suite: NPD queries over small federations.

Each case has a federation, a query (a union of conjunctive queries with filters and an optional
aggregate, in the engine's atom notation) and what the theory predicts. ``expect`` holds only what
the theory justifies, never what a run happened to print:

``class``                exact | decomposed | empty | rejected, from the structure of the query's core;
``local_equals_global``  True for exact non-aggregate queries (the union of local answers is complete,
                         Theorem 4.5); False only where the data were built to lose an answer locally;
``plan_equals_global``   True wherever the classifier accepts the federation;
``violated``             ids of the assumptions the federation breaks (the template must be rejected);
``divergence``           a known difference between the semantics of the two evaluators, documented.
"""
from . import npd

W = "ExplorationWellbore(?w)"
EXP = "ExplorationWellbore(?w1)"
DEV = "DevelopmentWellbore(?w2)"
CO1 = "drillingOperatorCompany(?w1,?c)"
CO2 = "drillingOperatorCompany(?w2,?c)"


def q(head, *bodies, **kw):
    return {"head": head, "bodies": [", ".join(b) if isinstance(b, (list, tuple)) else b for b in bodies], **kw}


def case(cid, category, title, fed, query, ontology=True, **expect):
    return {"id": cid, "category": category, "title": title, "federation": fed, "query": query,
            "ontology": ontology, "expect": expect}


def build():
    base, base0 = npd.base(), npd.base(with_ontology=False)
    cases = []

    # --- 1. local queries: one component, the union of the sites' answers is the answer ---------
    cases += [
        case("L01_wildcat_wells", "local", "Exploration wellbores with purpose WILDCAT", base,
             q(["?w"], f"{W}, wellborePurpose(?w,WILDCAT)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("L02_wells_of_company", "local", "Wellbores drilled by company 5", base,
             q(["?w"], "drillingOperatorCompany(?w,npd:company/5)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("L03_purpose_and_operator", "local", "Appraisal exploration wellbores and their operator", base,
             q(["?w", "?c"], f"{W}, drillingOperatorCompany(?w,?c), wellborePurpose(?w,APPRAISAL)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("L04_join_through_reference", "local", "Operator short name: the join goes through the replicated reference layer",
             base, q(["?w", "?s"], "drillingOperatorCompany(?w,?c), shortName(?c,?s)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("L05_company_via_ontology", "local", "Company(?c): rewritten through range and domain axioms into a UCQ",
             base, q(["?c"], "Company(?c)"),
             **{"plan_equals_global": True}),
        case("L06_wellbore_via_ontology", "local", "Wellbore(?w): the subclasses of Wellbore answer through the ontology",
             base, q(["?w"], "Wellbore(?w)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("L07_field_via_range", "local", "Wells with a field: range axioms rewrite Field(?f)", base,
             q(["?f"], "Field(?f)"),
             **{"plan_equals_global": True}),
    ]

    # --- 2. joins between sites: the decisive example and its relatives -------------------------
    both = q(["?c"], f"{EXP}, {CO1}, {DEV}, {CO2}")
    cases += [
        case("J01_decisive", "cross-site join",
             "Decisive: companies with an exploration AND a development wellbore; company 9 has one at A and one at B",
             npd.decisive(), both,
             **{"class": "decomposed", "local_equals_global": False, "plan_equals_global": True}),
        case("J02_both_kinds_three_sites", "cross-site join", "The same query on the three-site base federation",
             base, both, **{"class": "decomposed", "plan_equals_global": True}),
        case("J03_shared_field", "cross-site join", "Fields that have both an exploration and a development wellbore",
             base, q(["?f"], "explorationWellboreForField(?w1,?f), developmentWellboreForField(?w2,?f)"),
             **{"class": "decomposed", "plan_equals_global": True}),
        case("J04_three_components", "cross-site join",
             "Companies with a WILDCAT exploration, an OIL development and an APPRAISAL exploration wellbore",
             base, q(["?c"], f"{EXP}, {CO1}, wellborePurpose(?w1,WILDCAT), {DEV}, {CO2}, "
                              "wellborePlannedContent(?w2,OIL), ExplorationWellbore(?w3), "
                              "drillingOperatorCompany(?w3,?c), wellborePurpose(?w3,APPRAISAL)"),
             **{"class": "decomposed", "plan_equals_global": True}),
        case("J05_join_and_reference", "cross-site join",
             "Short names of companies with both kinds of wellbore: two components and a reference atom",
             base, q(["?s"], f"{EXP}, {CO1}, {DEV}, {CO2}, shortName(?c,?s)"),
             **{"class": "decomposed", "plan_equals_global": True}),
        case("J06_same_drilling_days", "cross-site join",
             "Pairs of exploration wellbores with the same drilling days (join on a shared literal)",
             base, q(["?w1", "?w2"], "wellboreDrillingDays(?w1,?d), wellboreDrillingDays(?w2,?d)"),
             **{"class": "decomposed", "local_equals_global": False, "plan_equals_global": True}),
        case("J07_two_kinds_exist", "cross-site join",
             "ASK: is there a WILDCAT exploration wellbore and a GAS development wellbore? (no shared variable)",
             base, q([], "ExplorationWellbore(?w1), wellborePurpose(?w1,WILDCAT), DevelopmentWellbore(?w2), "
                          "wellborePlannedContent(?w2,GAS)"),
             **{"class": "decomposed", "plan_equals_global": True}),
    ]

    # --- 3. UNION --------------------------------------------------------------------------------
    cases += [
        case("U01_union_local", "union", "Companies with a WILDCAT exploration or a GAS development wellbore",
             base, q(["?c"], f"{W}, drillingOperatorCompany(?w,?c), wellborePurpose(?w,WILDCAT)",
                     "DevelopmentWellbore(?w), drillingOperatorCompany(?w,?c), wellborePlannedContent(?w,GAS)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("U02_union_with_cross_site_disjunct", "union",
             "A local disjunct and a disjunct that needs two sites", npd.decisive(),
             q(["?c"], "ExplorationWellbore(?w), drillingOperatorCompany(?w,?c), wellborePurpose(?w,APPRAISAL)",
               f"{EXP}, {CO1}, {DEV}, {CO2}"),
             **{"class": "decomposed", "local_equals_global": False, "plan_equals_global": True}),
    ]

    # --- 4. filters ------------------------------------------------------------------------------
    f_local = q(["?w", "?d"], f"{W}, wellboreDrillingDays(?w,?d)", filters=[{"l": "?d", "op": ">=", "r": 50}])
    f_cross = q(["?w1", "?w2"], f"{CO1}, wellboreDrillingDays(?w1,?d1), {CO2}, wellboreDrillingDays(?w2,?d2)",
                filters=[{"l": "?d1", "op": "<", "r": "?d2"}])
    cases += [
        case("F01_filter_inside_component", "filter", "Exploration wellbores drilled for at least 50 days", base,
             f_local, **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("F02_filter_across_components", "filter",
             "Pairs of wellbores of the same company where the first took fewer drilling days than the second",
             base, f_cross, **{"class": "decomposed", "plan_equals_global": True}),
        case("F03_filter_across_components_decisive", "filter",
             "The cross-component filter where the two wells are at different sites (company 6: 30 days at B, 80 at A)",
             npd.decisive(),
             q(["?w1", "?w2"], f"{CO1}, wellboreDrillingDays(?w1,?d1), {CO2}, wellboreDrillingDays(?w2,?d2)",
               filters=[{"l": "?d1", "op": "<", "r": "?d2"}]),
             **{"class": "decomposed", "local_equals_global": False, "plan_equals_global": True}),
    ]

    # --- 5. empty results ------------------------------------------------------------------------
    cases += [
        case("Z01_no_such_company", "empty", "Wellbores of a company that appears nowhere", base,
             q(["?w"], "drillingOperatorCompany(?w,npd:company/99)"),
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("Z02_empty_cross_site_join", "empty",
             "A join across components that has no answer (no INJECTION purpose anywhere)", base,
             q(["?c"], f"{EXP}, {CO1}, wellborePurpose(?w1,INJECTION), {DEV}, {CO2}"),
             **{"class": "decomposed", "plan_equals_global": True}),
        case("Z03_unsatisfiable_reference", "empty",
             "Company(?w) with ?w a wellbore: no federation has an answer (Lemma 4.6(i)); minimisation removes it",
             base0, q(["?w"], f"Company(?w), {W}"), ontology=False,
             **{"class": "empty", "plan_equals_global": True}),
        case("Z04_unsatisfiable_reference_with_ontology", "empty",
             "The same query with the ontology on: the rewritten disjuncts are not pruned, the answer is still empty",
             base, q(["?w"], f"Company(?w), {W}"),
             **{"plan_equals_global": True}),
    ]

    # --- 6. aggregates and bags (ontology off: see the notes on G12) -------------------------------
    avg = {"fn": "AVG", "arg": "?d", "as": "?avg"}
    days = f"{W}, wellboreDrillingDays(?w,?d)"
    cases += [
        case("G01_avg_unequal_sites", "aggregate", "Mean drilling days: sites of size 5, 2 and 1", base0,
             q([], days, agg=avg), ontology=False,
             **{"class": "exact", "local_equals_global": False, "plan_equals_global": True}),
        case("G02_count_distinct_shared_values", "aggregate", "Number of distinct operator companies (shared codes)",
             base0, q([], "drillingOperatorCompany(?w,?c)", agg={"fn": "COUNT", "arg": "?c", "distinct": True, "as": "?n"}),
             ontology=False, **{"class": "exact", "local_equals_global": False, "plan_equals_global": True}),
        case("G03_count_distinct_local", "aggregate", "Number of distinct exploration wellbores (local codes)", base0,
             q([], W, agg={"fn": "COUNT", "arg": "?w", "distinct": True, "as": "?n"}), ontology=False,
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("G04_count_per_purpose", "aggregate", "COUNT of drilling-day values per purpose", base0,
             q([], f"{W}, wellborePurpose(?w,?p), wellboreDrillingDays(?w,?d)", groupBy=["?p"],
               agg={"fn": "COUNT", "arg": "?d", "as": "?n"}), ontology=False,
             **{"class": "exact", "plan_equals_global": True}),
        case("G05_sum_per_purpose", "aggregate", "SUM of drilling days per purpose", base0,
             q([], f"{W}, wellborePurpose(?w,?p), wellboreDrillingDays(?w,?d)", groupBy=["?p"],
               agg={"fn": "SUM", "arg": "?d", "as": "?s"}), ontology=False,
             **{"class": "exact", "plan_equals_global": True}),
        case("G06_min_per_purpose", "aggregate", "MIN of drilling days per purpose", base0,
             q([], f"{W}, wellborePurpose(?w,?p), wellboreDrillingDays(?w,?d)", groupBy=["?p"],
               agg={"fn": "MIN", "arg": "?d", "as": "?m"}), ontology=False,
             **{"class": "exact", "plan_equals_global": True}),
        case("G07_max_per_purpose", "aggregate", "MAX of drilling days per purpose", base0,
             q([], f"{W}, wellborePurpose(?w,?p), wellboreDrillingDays(?w,?d)", groupBy=["?p"],
               agg={"fn": "MAX", "arg": "?d", "as": "?m"}), ontology=False,
             **{"class": "exact", "plan_equals_global": True}),
        case("G08_median", "aggregate", "Median drilling days (holistic: no bounded summary); local medians 2 and 20, global 10", npd.uneven_days(),
             q([], days, agg={"fn": "MEDIAN", "arg": "?d", "as": "?med"}), ontology=False,
             **{"class": "exact", "local_equals_global": False, "plan_equals_global": True}),
        case("G09_having", "aggregate",
             "Companies with at least 2 wellbores: each has one per site, so a local HAVING removes them",
             base0, q([], "drillingOperatorCompany(?w,?c)", groupBy=["?c"],
                      agg={"fn": "COUNT", "arg": "?w", "distinct": True, "as": "?n"},
                      having={"op": ">=", "val": 2}),
             ontology=False, **{"class": "exact", "plan_equals_global": True}),
        case("G10_count_over_join", "aggregate",
             "Number of (exploration, development) wellbore pairs of the same company: eager counting",
             base0, q([], f"{CO1}, {EXP}, {CO2}, {DEV}", agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             ontology=False, **{"class": "decomposed", "plan_equals_global": True}),
        case("G11_avg_over_join", "aggregate",
             "Mean drilling days over those pairs: no merge is exact, the join is rebuilt",
             base0, q([], f"{CO1}, {EXP}, wellboreDrillingDays(?w1,?d), {CO2}, {DEV}",
                      agg={"fn": "AVG", "arg": "?d", "as": "?avg"}),
             ontology=False, **{"class": "decomposed", "plan_equals_global": True}),
        case("G12_replicated_reference_in_a_bag", "aggregate",
             "Wellbores per operator short name: the replicated reference layer must not multiply the count",
             base0, q([], "drillingOperatorCompany(?w,?c), shortName(?c,?s)", groupBy=["?s"],
                      agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             ontology=False, **{"plan_equals_global": True}),
        case("G13_core_keeps_the_bag", "aggregate",
             "Wellbore pairs per company with COUNT(*): the core folds the second wellbore onto the first, "
             "the bag semantics must still count pairs",
             base0, q([], "drillingOperatorCompany(?w1,?c), drillingOperatorCompany(?w2,?c)", groupBy=["?c"],
                      agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             ontology=False, **{"plan_equals_global": True}),
    ]

    # --- 7. federations that break an assumption: the template must be rejected ---------------------
    viol = {"A3a": "A3(a)", "A3b_comparable": "A3(b)", "A3b_leak": "A3(b)", "A3c": "A3(c)", "A4": "A4"}
    # A3(a) implies A3(b) (no prefix: local constants of different sites can coincide); the leaking company
    # template is also used by the replicated Company table, so the reference layer of B differs too.
    violated = {"A3a": ["A3(a)", "A3(b)"], "A3b_comparable": ["A3(b)"], "A3b_leak": ["A3(b)", "A3(c)"],
                "A3c": ["A3(c)"], "A4": ["A4"]}
    for kind, ident in viol.items():
        cases.append(case(f"V_{kind}", "assumption violated",
                          f"The decisive query on a federation that breaks {ident} ({kind})", npd.broken(kind), both,
                          **{"class": "rejected", "violated": violated[kind]}))

    # --- 8. vertical federation -----------------------------------------------------------------------
    vert = npd.vertical(operations=[("v1", 5, 11), ("v2", 6, 11), ("v3", 5, 12), ("v4", 7, 13)],
                        geology=[("v1", "WILDCAT", 40), ("v2", "APPRAISAL", 30), ("v3", "WILDCAT", 60),
                                 ("v4", "WILDCAT", 80)])
    vert0 = npd.vertical(operations=[("v1", 5, 11), ("v2", 6, 11), ("v3", 5, 12), ("v4", 7, 13)],
                         geology=[("v1", "WILDCAT", 40), ("v2", "APPRAISAL", 30), ("v3", "WILDCAT", 60),
                                  ("v4", "WILDCAT", 80)], with_ontology=False)
    cases += [
        case("W01_vertical_join", "vertical", "WILDCAT wellbores of company 5: the operator is at O, the purpose at G",
             vert, q(["?w"], f"{W}, drillingOperatorCompany(?w,npd:company/5), wellborePurpose(?w,WILDCAT)"),
             **{"class": "decomposed", "local_equals_global": False, "plan_equals_global": True}),
        case("W02_vertical_per_company", "vertical", "Purposes of the wellbores of each company", vert,
             q(["?c", "?p"], f"{W}, drillingOperatorCompany(?w,?c), wellborePurpose(?w,?p)"),
             **{"class": "decomposed", "local_equals_global": False, "plan_equals_global": True}),
        case("W03_vertical_aggregate", "vertical", "Mean drilling days of the wellbores of company 5", vert0,
             q([], f"{W}, drillingOperatorCompany(?w,npd:company/5), wellboreDrillingDays(?w,?d)",
               agg={"fn": "AVG", "arg": "?d", "as": "?avg"}), ontology=False,
             **{"plan_equals_global": True}),
        case("W04_vertical_single_group", "vertical", "Operators of exploration wellbores: one group, one site", vert0,
             q(["?c"], f"{W}, drillingOperatorCompany(?w,?c)"), ontology=False,
             **{"class": "exact", "local_equals_global": True, "plan_equals_global": True}),
        case("W05_vertical_ontology_crosses_groups", "vertical",
             "The same query with the ontology: wellboreDrillingDays implies ExplorationWellbore, a disjunct that "
             "crosses the groups, so the query is no longer exact", vert,
             q(["?c"], f"{W}, drillingOperatorCompany(?w,?c)"),
             **{"class": "decomposed", "plan_equals_global": True}),
    ]
    # --- 9. duplicates in the sources ------------------------------------------------------------------
    dup_sites = npd.base_sites()
    dup_sites["A"]["tables"]["wellbore_exploration"]["rows"] += [list(r) for r in
                                                                 dup_sites["A"]["tables"]["wellbore_exploration"]["rows"][:3]]
    dup = npd.horizontal(dup_sites, "NPD base federation with duplicated source rows", with_ontology=False)
    cases += [
        case("D01_duplicate_source_rows", "duplicates",
             "Rows repeated in a site's table are one fact in the virtual graph: COUNT(*) counts solutions, not rows",
             dup, q([], f"{W}, wellboreDrillingDays(?w,?d)", agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             ontology=False, **{"class": "exact", "plan_equals_global": True}),
        case("D02_same_value_at_every_site", "duplicates",
             "The same drilling-day value at several sites: DISTINCT must keep one, the bag must keep them all",
             base0, q([], "wellboreDrillingDays(?w,?d)", agg={"fn": "COUNT", "arg": "?d", "distinct": True, "as": "?n"}),
             ontology=False, **{"class": "exact", "local_equals_global": False, "plan_equals_global": True}),
    ]

    # --- 9b. bag aggregates with the ontology on: Section 6.5 (mult(q, sat(G)), as Ontop computes it) ----------
    exp_days = f"{W}, wellboreDrillingDays(?w,?d)"
    note = ("P5: before the fix the prototype summed the disjuncts of the rewriting; Ontop 5.3.0 gives the "
            "value of the oracle")
    cases += [
        case("DV01_bag_count_with_ontology", "aggregate",
             "COUNT(*) of exploration wellbores with drilling days, ontology on: 8 (Ontop 8; 104 before P5). " + note,
             base, q([], exp_days, agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             **{"plan_equals_global": True}),
        case("DV02_bag_sum_with_ontology", "aggregate",
             "SUM of drilling days, ontology on: 355 (Ontop 355; 1775 before P5). " + note, base,
             q([], exp_days, agg={"fn": "SUM", "arg": "?d", "as": "?s"}),
             **{"plan_equals_global": True}),
        case("DV03_count_company_with_ontology", "aggregate",
             "COUNT(*) of companies, derived through the range axiom: 5 (Ontop 5; 78 before P5)", base,
             q([], "Company(?c)", agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             **{"plan_equals_global": True}),
        case("DV04_count_over_join_with_ontology", "aggregate",
             "COUNT(*) of (exploration, development) pairs of the same company, ontology on: components joined "
             "through the saturated graphs", base,
             q([], f"{CO1}, {EXP}, {CO2}, {DEV}", agg={"fn": "COUNT", "arg": "*", "as": "?n"}),
             **{"plan_equals_global": True}),
        case("G14_avg_with_ontology", "aggregate",
             "AVG is unaffected by the duplicated solutions of the rewriting (they weigh every value alike)", base,
             q([], exp_days, agg=avg),
             **{"plan_equals_global": True}),
        case("G15_min_with_ontology", "aggregate", "MIN ignores duplicated solutions", base,
             q([], exp_days, agg={"fn": "MIN", "arg": "?d", "as": "?m"}),
             **{"plan_equals_global": True}),
    ]

    # --- 10. regressions: the two errors found in the engine (see engine/engine.patch, P3 and P4) ----------
    two = {"A": npd.site("A", "A:"), "B": npd.site("B", "B:", exploration=[("b0", "APPRAISAL", 50, 5, 12)])}
    p3 = case("E01_head_variable_unified_by_rewriting", "regression",
              "P3: COUNT DISTINCT over a rewriting whose head variable PerfectRef renamed counted an extra undefined value",
              npd.horizontal(two, "NPD, one exploration wellbore at B"),
              q([], "wellboreDrillingDays(?w1,?d1), drillingOperatorCompany(?w2,?c)",
                agg={"fn": "COUNT", "arg": "?w1", "distinct": True, "as": "?r"}),
              **{"plan_equals_global": True, "bug": "P3: the engine answered 2, the correct answer is 1"})
    big = {"A": npd.site("A", "A:", exploration=[(f"a{i}", "WILDCAT", 20 + i % 40, 5, 11) for i in range(70)]),
           "B": npd.site("B", "B:", exploration=[("b0", "APPRAISAL", 25, 6, 12)])}
    p4 = case("E02_cartesian_product_overflow", "regression",
              "P4: MIN over three unconnected components (70 x 70 x 70 solutions): Math.min(...array) overflowed the stack",
              npd.horizontal(big, "NPD, 71 exploration wellbores", with_ontology=False),
              q([], "wellboreDrillingDays(?w1,?d1), wellboreDrillingDays(?w2,?d2), wellboreDrillingDays(?w3,?d3)",
                agg={"fn": "MIN", "arg": "?d1", "as": "?m"}), ontology=False,
              **{"plan_equals_global": True, "bug": "P4: the engine raised RangeError (stack overflow)"})
    cases += [p3, p4]
    ids = [c["id"] for c in cases]
    assert len(ids) == len(set(ids)), "duplicate case id"
    return cases
