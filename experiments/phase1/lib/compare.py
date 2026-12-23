"""Compare the engine with the independent oracle and with what the theory predicts."""
import json
import time

from . import oracle


def rows(x):
    return oracle.norm_rows(x)


def close(a, b, tol=0.002):
    """Rows equal, floats within ``tol``: the engine rounds each local average to 3 places before it merges them."""
    if len(a) != len(b):
        return False
    for ra, rb in zip(a, b):
        if len(ra) != len(rb):
            return False
        for x, y in zip(ra, rb):
            if isinstance(x, float) or isinstance(y, float):
                if x is None or y is None or abs(x - y) > tol:
                    return False
            elif x != y:
                return False
    return True


def judge(case, eng):
    """Verdict for one case: the numbers, the checks and whether they all hold."""
    fed, q, onto = case["federation"], case["query"], case.get("ontology", True)
    exp = case.get("expect", {})
    t0 = time.monotonic()
    glob = oracle.global_answer(fed, q, onto)
    local, per_site = oracle.local_answer(fed, q, onto)
    violated = oracle.check_assumptions(fed, onto)
    oracle_ms = round((time.monotonic() - t0) * 1000, 1)
    out = {"id": case["id"], "category": case.get("category", ""), "title": case.get("title", ""),
           "federation": fed["name"], "kind": fed["kind"], "sites": len(fed["sites"]), "ontology": onto,
           "sparql": oracle.to_sparql(q, fed["signature"]),
           "global": glob, "local": local, "oracle_violated": [v[0] for v in violated],
           "oracle_ms": oracle_ms, "checks": {}, "failures": []}
    if "error" in eng:
        out.update(status="ENGINE ERROR", engine_error=eng["error"])
        out["failures"].append("the engine raised: " + eng["error"][:200])
        return out
    out.update({"class_expected": exp.get("class", ""), "class": eng["class"], "plan_kind": eng["planKind"], "rejected": eng["rejected"],
                "engine_violated": [v["id"] for v in eng["violated"]], "Q0": eng["Q0"], "Q": eng["Q"],
                "components": [d["components"] for d in eng["classes"]], "site_unique": eng["siteUnique"],
                "local_certified": eng["local"], "sent": eng["sent"]})
    r_obdf, r_hdn, r_plan = (rows(eng["results"][m]) for m in ("obdf", "hdn", "plan"))
    out.update({"engine_obdf": r_obdf, "engine_hdn": r_hdn, "plan": r_plan})
    c = out["checks"]
    c["local_equals_global"] = local == glob
    if not eng["rejected"]:      # a rejected template runs nothing: there is no result to compare
        c["engine_hdn_equals_oracle_local"] = close(r_hdn, local)
        c["engine_reference_equals_oracle_global"] = r_obdf == glob
    c["assumptions_agree"] = sorted(set(out["engine_violated"])) == sorted(set(out["oracle_violated"]))
    c["rejected_iff_an_assumption_fails"] = eng["rejected"] == bool(out["oracle_violated"])
    if eng["rejected"]:
        c["no_local_certification_when_rejected"] = eng["local"] is None
        c["plan_empty_when_rejected"] = r_plan == []
    else:
        c["plan_equals_global"] = r_plan == glob
    fails = out["failures"]
    for name, ok in c.items():
        if not ok and name in ("engine_hdn_equals_oracle_local", "engine_reference_equals_oracle_global",
                               "assumptions_agree", "no_local_certification_when_rejected", "rejected_iff_an_assumption_fails",
                               "plan_empty_when_rejected", "plan_equals_global"):
            fails.append(name)
    for key, got in (("class", eng["class"]), ("local_equals_global", c["local_equals_global"]),
                     ("plan_equals_global", c.get("plan_equals_global"))):
        if key in exp and exp[key] != got:
            fails.append(f"expected {key}={exp[key]!r}, got {got!r}")
    if "violated" in exp and sorted(exp["violated"]) != sorted(set(out["engine_violated"])):
        fails.append(f"expected violated {exp['violated']}, engine says {sorted(set(out['engine_violated']))}")
    if exp.get("divergence") and fails:
        out["status"] = "DOCUMENTED DIVERGENCE"
    else:
        out["status"] = "pass" if not fails else "FAIL"
    return out


FLAT = ["id", "category", "federation", "ontology", "class_expected", "class", "plan_kind", "rejected", "status",
        "plan_eq_global", "local_eq_global", "hdn_sim_eq_oracle_local", "engine_ref_eq_oracle_global",
        "global_rows", "local_rows", "plan_rows", "sent_obdf", "sent_hdn", "sent_plan", "Q0", "Q",
        "global", "local", "plan", "failures", "title"]


def flat(v):
    """One row of the per-case table."""
    c = v.get("checks", {})
    sent = v.get("sent", {})
    compact = lambda x: json.dumps(x, ensure_ascii=False, separators=(",", ":"))   # noqa: E731
    return {"id": v["id"], "category": v["category"], "federation": v["federation"],
            "ontology": v["ontology"], "class_expected": v.get("class_expected", ""), "class": v.get("class", ""), "plan_kind": v.get("plan_kind", ""),
            "rejected": v.get("rejected", ""), "status": v["status"],
            "plan_eq_global": c.get("plan_equals_global", ""), "local_eq_global": c.get("local_equals_global", ""),
            "hdn_sim_eq_oracle_local": c.get("engine_hdn_equals_oracle_local", ""),
            "engine_ref_eq_oracle_global": c.get("engine_reference_equals_oracle_global", ""),
            "global_rows": len(v["global"]), "local_rows": len(v["local"]), "plan_rows": len(v.get("plan", [])),
            "sent_obdf": sent.get("obdf", ""), "sent_hdn": sent.get("hdn", ""), "sent_plan": sent.get("plan", ""),
            "Q0": v.get("Q0", ""), "Q": v.get("Q", ""),
            "global": compact(v["global"]), "local": compact(v["local"]), "plan": compact(v.get("plan", [])),
            "failures": "; ".join(v["failures"]), "title": v["title"]}
