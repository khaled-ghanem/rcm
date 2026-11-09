"""The correction worklist: a batch's lines grouped by request, each request with the issues to fix before sending.

The batch report is line by line, but people correct requests. A request is on the list when one of its lines needs
action (yellow or red) or when it does not need prior authorization at all (the national info rule AD-PA-NOT-REQUIRED).
Every issue names the action it asks for (`KINDS`), the code the payer would use, why, the fix, and its source with the
measured precision behind it: the rule's precision on the tenant's history, or the model's alert precision on months it
never saw. Info rules are notes, not issues. A line the model flags with no rule behind it gets one issue whose cause
is the model's first actionable factor (diagnosis or complaint missing, price, duplicate), else its reason family.

Marks (done / not a problem) are stored per tenant in `worklist_marks`; a request counts as corrected when every issue
is marked. Built from the lines file only, so it needs no patient data.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import pandas as pd

from rcm.batch.report import FLAGGED_LIGHTS
from rcm.explain.lang import strings
from rcm.rules.engine import ACTION_INFO, Rule

DOCUMENTATION, PRICE, DUPLICATE, NO_PA, DATA, REVIEW = "documentation", "price", "duplicate", "no_pa", "data", "review"
KINDS = (DOCUMENTATION, PRICE, DUPLICATE, NO_PA, DATA, REVIEW)
RISK_HIGH, RISK_MID, RISK_SKIP = "high", "mid", "skip"
RISKS = (RISK_HIGH, RISK_MID, RISK_SKIP)
EXPECTED_CUT = 0.5  # above this a cut is more likely than not: "expected rejection"
PA_RULE = "AD-PA-NOT-REQUIRED"
MARK_DONE, MARK_DISMISSED = "done", "dismissed"
DISMISS_REASONS = ("already_documented", "payer_accepts", "intended", "data_wrong", "other")

KIND_BY_RULE = {
    PA_RULE: NO_PA, "AD-DUP-SERVICE-IN-REQUEST": DUPLICATE, "AD-REPEAT-SAME-DAY": DUPLICATE, "CV-REPEAT-14D": DUPLICATE,
    "BE-INVALID-QUANTITY": PRICE, "BE-INVALID-AMOUNT": PRICE, "AD-MISSING-FIELD": DATA, "AD-DATE-INCONSISTENT": DATA,
    "AD-ICD-FORMAT-INVALID": DATA, "AD-SBS-NOT-ACTIVE": DATA, "SE-NO-CLINICAL-DOCUMENTATION": DOCUMENTATION,
    "MN-PALLIATIVE-CARE": DOCUMENTATION,
}
KIND_BY_FAMILY = {"MN": DOCUMENTATION, "SE": DOCUMENTATION, "BE": PRICE, "AD": DATA, "CV": REVIEW}
# the model's actionable factors -> (kind, title key); a presence factor counts only when the thing is missing
FACTOR_CAUSES = {
    "icd_present": (DOCUMENTATION, "no_diagnosis"), "text_present": (DOCUMENTATION, "no_complaint"),
    "price_ratio_service": (PRICE, "price"), "price_ratio_payer_service": (PRICE, "price"), "unit_price": (PRICE, "price"),
    "request_amount": (PRICE, "amount"), "dup_service_in_request": (DUPLICATE, "duplicate"),
    "dup_position": (DUPLICATE, "duplicate"),
}
PRESENCE_FACTORS = ("icd_present", "text_present")


def _text(value: Any) -> str | None:
    return value if isinstance(value, str) and value.strip() else None


def _first(items: Any) -> str | None:
    return next((x for x in items if isinstance(x, str) and x.strip()), None) if isinstance(items, list) else None


def _model_cause(line: Mapping[str, Any], lang: str) -> tuple[str, str]:
    """(kind, title key) of a model-only flag: the first actionable factor that raises the risk, else the family."""
    missing = strings(lang).MISSING
    for factor in line.get("factors") or []:
        cause = FACTOR_CAUSES.get(factor.get("feature"))
        if cause is None or factor.get("direction") != "up":
            continue
        if factor["feature"] in PRESENCE_FACTORS and factor.get("detail") != missing:
            continue
        return cause
    family = _text(line.get("reason_family"))
    if family in KIND_BY_FAMILY:
        return KIND_BY_FAMILY[family], f"family_{family}"
    return REVIEW, "review"


def _model_why(line: Mapping[str, Any], bullets: list, lang: str) -> str | None:
    """The explanation's first reason that is not the chance of a cut (the request already shows it) or a rule's text:
    the reason family's sentence when there is one, else the first factor that moves the risk."""
    S = strings(lang)
    p_cut = line.get("p_cut")
    skip = {S.BORDERLINE_BULLET, S.NOT_ASSESSED_BULLET, *(f.get("message") for f in line.get("rules") or [])}
    if isinstance(p_cut, float):
        skip.add(S.PROBABILITY_BULLET.format(pct=round(p_cut * 100)))
    return next((b for b in bullets if isinstance(b, str) and b.strip() and b not in skip), None)


def line_issues(line: Mapping[str, Any], lang: str, rules: Mapping[str, Rule], model_precision: float | None) -> list[dict]:
    """The issues of one line payload (`batch_routes.line_payload`: texts already in `lang`)."""
    S = strings(lang)
    explanation = line.get("explanation") or {}
    raw_bullets = explanation.get("bullets")
    bullets = raw_bullets if isinstance(raw_bullets, list) else []
    why = _model_why(line, bullets, lang)
    fix = _first(explanation.get("next_steps")) or _first(line.get("advice"))
    issues: list[dict] = []
    for fired in line.get("rules") or []:
        rule = rules.get(fired.get("id"))
        rule_id = str(fired.get("id"))
        if rule_id != PA_RULE and (rule is None or rule.action == ACTION_INFO):
            continue  # an info rule is a note on the line, not something to correct
        kind = KIND_BY_RULE.get(rule_id) or KIND_BY_FAMILY.get(rule_id.split("-", 1)[0], REVIEW)
        stats = rule.stats if rule is not None else {}
        issues.append({
            "key": f"{line['row']}:{rule_id}", "kind": kind, "source": "rule", "rule_id": rule_id,
            "pack": rule.pack if rule is not None else None, "action": rule.action if rule is not None else None,
            "code": (rule.chi_code if rule is not None else None) or rule_id,
            "title": rule.title_for(lang) if rule is not None else rule_id,
            "why": fired.get("message"), "fix": fired.get("message"),
            "precision": stats.get("precision"), "lift": stats.get("lift"),
        })
    flagged = line.get("light") in FLAGGED_LIGHTS
    if flagged and line.get("outlier") and not any(i["kind"] == PRICE for i in issues):
        issues.append({"key": f"{line['row']}:outlier", "kind": PRICE, "source": "check", "code": None,
                       "title": S.WORKLIST_TITLES["outlier"], "why": _first(line.get("notes")) or why,
                       "fix": S.WORKLIST_FIX["outlier"], "precision": None, "lift": None})
    if flagged and not any(i["kind"] != NO_PA for i in issues):
        kind, title = _model_cause(line, lang)
        issues.append({"key": f"{line['row']}:model", "kind": kind, "source": "model",
                       "code": _text(line.get("reason_code")) or _text(line.get("reason_family")),
                       "title": S.WORKLIST_TITLES[title], "why": why, "fix": fix or S.WORKLIST_FIX["review"],
                       "precision": model_precision, "lift": None, "p_cut": line.get("p_cut")})
    for issue in issues:
        issue.update(row=line["row"], service=line.get("service_label") or line.get("service_name"),
                     service_code=line.get("service_code"))
    return issues


def worklist_rows(lines: pd.DataFrame) -> pd.DataFrame:
    """Every line of the requests that have something to correct (the other lines are shown with them)."""
    flagged = lines["light"].isin(FLAGGED_LIGHTS)
    no_pa = lines["rules_json_en"].fillna("").str.contains(PA_RULE, regex=False) if "rules_json_en" in lines else flagged & False
    key = request_keys(lines)
    wanted = set(key[flagged | no_pa])
    return lines[key.isin(wanted)]


def request_keys(lines: pd.DataFrame) -> pd.Series:
    """The request a line belongs to; a line without a request id is its own request."""
    ids = lines["request_id"].fillna("").astype(str)
    return ids.where(ids.ne(""), "row-" + lines["row"].astype(str))


def build_requests(payloads: Iterable[Mapping[str, Any]], lang: str, rules: Mapping[str, Rule],
                   model_precision: float | None) -> list[dict]:
    """Requests with their lines and issues, the most money at risk first."""
    grouped: dict[str, dict] = {}
    for line in payloads:
        rid = _text(line.get("request_id")) or f"row-{line['row']}"
        request = grouped.setdefault(rid, {
            "request_id": rid, "payer": line.get("payer_label") or line.get("payer"),
            "department": line.get("department_label") or line.get("department"), "service_date": line.get("service_date"),
            "amount": 0.0, "at_risk": 0.0, "max_p_cut": None, "lines": [], "issues": [], "red": False, "flagged": False,
        })
        amount = float(line.get("amount") or 0.0)
        flagged = line.get("light") in FLAGGED_LIGHTS
        p_cut = line.get("p_cut")
        request["amount"] += amount
        if flagged:
            request["flagged"] = True
            request["red"] = request["red"] or line.get("light") == "red"
            if isinstance(p_cut, float):
                request["at_risk"] += p_cut * amount
                request["max_p_cut"] = max(request["max_p_cut"] or 0.0, p_cut)
        if line.get("service_date") and (request["service_date"] is None or line["service_date"] < request["service_date"]):
            request["service_date"] = line["service_date"]
        issues = line_issues(line, lang, rules, model_precision)
        request["issues"].extend(issues)
        request["lines"].append({"row": line["row"], "service": line.get("service_label") or line.get("service_name"),
                                 "service_code": line.get("service_code"), "amount": amount, "light": line.get("light"),
                                 "p_cut": p_cut, "has_issue": bool(issues)})
    out = []
    for request in grouped.values():
        if not request["issues"]:
            continue
        if request["red"] or (request["max_p_cut"] or 0.0) >= EXPECTED_CUT:
            risk = RISK_HIGH
        elif request["flagged"]:
            risk = RISK_MID
        else:
            risk = RISK_SKIP
        request["risk"] = risk
        request["kinds"] = sorted({i["kind"] for i in request["issues"]}, key=KINDS.index)
        request["at_risk"] = round(request["at_risk"], 2)
        request["amount"] = round(request["amount"], 2)
        del request["red"], request["flagged"]
        out.append(request)
    return sorted(out, key=lambda r: (r["risk"] == RISK_SKIP, -r["at_risk"], -r["amount"], r["request_id"]))


def apply_marks(requests: list[dict], marks: Mapping[str, Mapping[str, Any]]) -> list[dict]:
    """Copies of the requests with each issue's mark and whether the request is corrected."""
    out = []
    for request in requests:
        issues = [{**i, "mark": marks[i["key"]].get("status") if i["key"] in marks else None,
                   "mark_reason": marks[i["key"]].get("reason") if i["key"] in marks else None} for i in request["issues"]]
        out.append({**request, "issues": issues, "corrected": all(i["mark"] for i in issues)})
    return out


def select(requests: list[dict], kind: str | None = None, risk: str | None = None, q: str | None = None,
           open_only: bool = False) -> list[dict]:
    needle = (q or "").strip().lower()

    def searchable(r: dict) -> str:
        words = [r["request_id"], r["payer"], r["department"], *(line["service"] for line in r["lines"]),
                 *(line["service_code"] for line in r["lines"]), *(i["code"] for i in r["issues"])]
        return " ".join(str(w) for w in words if w).lower()

    return [r for r in requests
            if (not kind or kind in r["kinds"]) and (not risk or r["risk"] == risk)
            and (not open_only or not r["corrected"]) and (not needle or needle in searchable(r))]


def summary(requests: list[dict]) -> dict:
    """Counts for the chips and the headline, over every request (before filters)."""
    by_kind = {k: sum(1 for r in requests if k in r["kinds"]) for k in KINDS}
    by_risk = {k: sum(1 for r in requests if r["risk"] == k) for k in RISKS}
    open_requests = [r for r in requests if not r["corrected"]]
    top = max((k for k in KINDS if k != NO_PA), key=lambda k: (by_kind[k], -KINDS.index(k)), default=None)
    return {"requests": len(requests), "corrected": len(requests) - len(open_requests), "by_kind": by_kind,
            "by_risk": by_risk, "at_risk": round(sum(r["at_risk"] for r in open_requests), 2),
            "amount": round(sum(r["amount"] for r in open_requests), 2),
            "top_kind": top if top is not None and by_kind[top] else None}
