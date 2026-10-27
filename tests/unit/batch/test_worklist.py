import pandas as pd

from rcm.batch import worklist as wl
from rcm.rules.engine import Rule

RULES = {
    "AD-DUP-SERVICE-IN-REQUEST": Rule("AD-DUP-SERVICE-IN-REQUEST", "Duplicate service", "AD", "soft", "Repeated.", (),
                                      stats={"precision": 0.52, "lift": 2.06}, pack="learned", chi_code="AD-2-4"),
    "AD-PA-NOT-REQUIRED": Rule("AD-PA-NOT-REQUIRED", "No PA needed", "AD", "info", "Give the service without PA.", (),
                               pack="national", title_ar="لا يحتاج موافقة"),
    "AD-ICD-FORMAT-INVALID": Rule("AD-ICD-FORMAT-INVALID", "ICD format", "AD", "info", "Check the ICD format.", ()),
}
MISSING = {"feature": "icd_present", "label": "Diagnosis documented", "detail": "missing", "direction": "up", "kind": "actionable"}


def line(row, request_id, light="green", p_cut=0.1, amount=100.0, rules=(), factors=(), family=None, code=None,
         outlier=False, service="CBC"):
    return {"row": row, "request_id": request_id, "light": light, "p_cut": p_cut, "amount": amount, "payer": "BUPA",
            "payer_label": "BUPA", "department": "IM", "service_name": service, "service_code": f"C{row}",
            "service_date": f"2026-01-{row:02d}", "rules": [{"id": r, "message": RULES[r].message} for r in rules],
            "factors": list(factors), "reason_family": family, "reason_code": code, "outlier": outlier,
            "explanation": {"bullets": [f"Estimated chance of a cut: {round(p_cut * 100)}%.", "Why it may be cut."],
                            "next_steps": ["Add the complaint."]}, "advice": []}


def build(lines, lang="en"):
    return wl.build_requests(lines, lang, RULES, 0.74)


def test_requests_group_lines_and_rank_by_money_at_risk():
    requests = build([
        line(2, "R1", "yellow", 0.4, 1000.0, family="MN", code="MN-1-1"), line(3, "R1"),
        line(4, "R2", "yellow", 0.9, 500.0, factors=[MISSING]), line(5, "R3"),
    ])
    assert [r["request_id"] for r in requests] == ["R2", "R1"]  # 450 expected cut before 400; R3 has nothing to fix
    r1 = next(r for r in requests if r["request_id"] == "R1")
    assert r1["amount"] == 1100.0 and r1["at_risk"] == 400.0 and len(r1["lines"]) == 2
    assert r1["risk"] == wl.RISK_MID and r1["kinds"] == [wl.DOCUMENTATION]
    r2 = requests[0]
    assert r2["risk"] == wl.RISK_HIGH  # more likely cut than not
    issue = r2["issues"][0]
    assert issue["title"] == "No diagnosis on the request" and issue["source"] == "model" and issue["precision"] == 0.74
    assert issue["fix"] == "Add the complaint." and issue["key"] == "4:model"
    assert issue["why"] == "Why it may be cut."  # the chance is on the request already, not repeated as the reason


def test_ties_are_broken_by_amount_then_request_id():
    requests = build([line(2, "B", "yellow", 0.5, 100.0), line(3, "A", "yellow", 0.5, 100.0)])
    assert [r["request_id"] for r in requests] == ["A", "B"]


def test_rule_issue_carries_its_measured_precision_and_replaces_the_model_issue():
    requests = build([line(2, "R1", "yellow", 0.3, rules=["AD-DUP-SERVICE-IN-REQUEST"], factors=[MISSING])])
    issues = requests[0]["issues"]
    assert len(issues) == 1
    assert issues[0]["kind"] == wl.DUPLICATE and issues[0]["code"] == "AD-2-4" and issues[0]["precision"] == 0.52
    assert issues[0]["pack"] == "learned"


def test_info_rules_are_notes_but_pa_not_required_is_on_the_list():
    requests = build([line(2, "R1", rules=["AD-ICD-FORMAT-INVALID"]), line(3, "R2", rules=["AD-PA-NOT-REQUIRED"])])
    assert [r["request_id"] for r in requests] == ["R2"]
    assert requests[0]["risk"] == wl.RISK_SKIP and requests[0]["kinds"] == [wl.NO_PA]
    arabic = build([line(3, "R2", rules=["AD-PA-NOT-REQUIRED"])], "ar")
    assert arabic[0]["issues"][0]["title"] == "لا يحتاج موافقة"


def test_flagged_line_with_only_an_info_rule_still_gets_the_model_issue():
    requests = build([line(2, "R1", "yellow", 0.6, rules=["AD-ICD-FORMAT-INVALID"], family="BE")])
    assert [i["source"] for i in requests[0]["issues"]] == ["model"] and requests[0]["kinds"] == [wl.PRICE]


def test_outlier_line_is_a_price_issue_and_present_diagnosis_is_not_a_cause():
    outlier = build([line(2, "R1", "yellow", 0.3, outlier=True, family="CV")])[0]["issues"]
    assert [(i["source"], i["kind"]) for i in outlier] == [("check", wl.PRICE)]  # the value explains the flag
    present = {**MISSING, "detail": "present"}
    issues = build([line(2, "R1", "yellow", 0.3, factors=[present], family="CV")])[0]["issues"]
    assert [(i["source"], i["kind"]) for i in issues] == [("model", wl.REVIEW)]
    assert issues[0]["title"] == "The payer may question the coverage"


def test_marks_selection_and_summary():
    requests = build([line(2, "R1", "yellow", 0.6, 300.0, factors=[MISSING]),
                      line(3, "R2", "yellow", 0.3, 100.0, rules=["AD-DUP-SERVICE-IN-REQUEST"]),
                      line(4, "R3", rules=["AD-PA-NOT-REQUIRED"])])
    marked = wl.apply_marks(requests, {"2:model": {"status": "done", "reason": None}})
    assert [r["corrected"] for r in marked] == [True, False, False]
    assert requests[0]["issues"][0].get("mark") is None  # the cached requests are never changed
    s = wl.summary(marked)
    assert s["requests"] == 3 and s["corrected"] == 1 and s["at_risk"] == 30.0
    assert s["by_kind"][wl.DUPLICATE] == 1 and s["by_risk"] == {"high": 1, "mid": 1, "skip": 1}
    assert [r["request_id"] for r in wl.select(marked, kind=wl.DUPLICATE)] == ["R2"]
    assert [r["request_id"] for r in wl.select(marked, open_only=True)] == ["R2", "R3"]
    assert [r["request_id"] for r in wl.select(marked, q="c4")] == ["R3"]
    assert [r["request_id"] for r in wl.select(marked, q="ad-2-4")] == ["R2"]


def test_worklist_rows_keep_every_line_of_a_request_with_an_issue():
    lines = pd.DataFrame({
        "row": [2, 3, 4, 5], "request_id": ["R1", "R1", "R2", ""], "light": ["yellow", "green", "green", "red"],
        "rules_json_en": ["[]", "[]", '[{"id": "AD-PA-NOT-REQUIRED"}]', "[]"],
    })
    assert wl.worklist_rows(lines)["row"].tolist() == [2, 3, 4, 5]
    assert wl.request_keys(lines).tolist() == ["R1", "R1", "R2", "row-5"]
