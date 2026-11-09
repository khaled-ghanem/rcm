"""The verifier: nothing leaves the agent that its own evidence does not support.

Before a package is handed to a person it is checked against what the tools returned for it:

0. no route cancels a claim the payer paid part of (a hard block: NPHIES reverses a cancelled claim's adjudication);
1. every appeal has at least one assertion, every assertion a known key and at least one evidence id, and every id is
   one the tools returned (an id the agent did not read is an invented citation);
2. every number, date, code and reference in the letters appears in the case or in the cited evidence.

An appeal that fails (1) becomes a human review; a letter line that fails (2) is removed and the reviewer is told.
The same token rule is what the evaluation uses to count invented content.
"""

from __future__ import annotations

import re
from dataclasses import replace

from rcm.recovery_agent.intake import DeniedItem
from rcm.recovery_agent.playbooks import Finding
from rcm.recovery_agent.sheet import action_sheet
from rcm.recovery_agent.tools import CaseView, Evidence
from rcm.recovery_agent.types import ACTION_APPEAL, ACTION_REVIEW, Package
from rcm.world.mechanisms import ASSERTIONS, ROUTE_CORRECTED

TOKEN = re.compile(r"\b\d{4}-\d{2}-\d{2}\b|\b[A-Z]{2}-\d-\d{1,2}\b|\b[A-Z]{2,4}-[A-Z0-9]+(?:-[A-Z0-9]+)*\b|\b\d+(?:\.\d+)?\b")


def tokens(text: str) -> list[str]:
    return TOKEN.findall(text or "")


def _num(value) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return str(value)
    return f"{v:.2f} {v:g} {round(v)}"


def _pool(case: CaseView, evidence: list[Evidence], package: Package) -> str:
    parts = [case.claim_ref, case.payer, str(case.service_date), str(case.submitted_on), " ".join(case.pa_refs)]
    for item in case.items:
        parts += [str(item.seq), item.service_code, item.service_name, _num(item.quantity), _num(item.unit_price),
                  _num(item.amount)]
        for d in item.decisions:
            parts += [_num(d["approved_amount"]), _num(item.amount - float(d["approved_amount"] or 0)), str(d["decided_on"]),
                      " ".join(d["reason_codes"]), d["remark"] or ""]
    for e in evidence:
        parts += [e.id, e.summary] + [_num(v) if isinstance(v, int | float) else str(v) for v in e.data.values()]
    parts += package.attachments + package.corrections.get("pa_refs", [])
    return "\n".join(parts)


def verify(package: Package, entries: list[tuple[DeniedItem, Finding]], extra: list[Evidence], case: CaseView) -> Package:
    evidence = [case.evidence] + [e for _d, f in entries for e in f.evidence] + list(extra)
    known = {e.id for e in evidence}
    paid = case.paid_items
    for action in package.actions:
        if action.route == ROUTE_CORRECTED and paid:  # hard block: a cancel would reverse what the payer paid
            action.action, action.route, action.assertions = ACTION_REVIEW, None, []
            action.note = "Held back: this would cancel a claim the payer paid part of. " + action.note
            action.note_ar = "أُوقف: هذا يلغي مطالبة دفعت شركة التأمين جزءًا منها. " + action.note_ar
            package.tasks.append({"kind": "review", "owner": "reviewer", "item_seq": action.item_seq,
                                  "text": "Never cancel a claim with a paid item; answer the unpaid item by Communication.",
                                  "text_ar": "لا تُلغَ مطالبة فيها بند مدفوع؛ يُرد على البند غير المدفوع برسالة Communication."})
            continue
        if action.action != ACTION_APPEAL:
            continue
        bad = (not action.assertions) or any(
            a.key not in ASSERTIONS or not a.evidence or any(e not in known for e in a.evidence) for a in action.assertions)
        if bad:
            action.action, action.route, action.assertions = ACTION_REVIEW, None, []
            action.note = "Held back: a statement was not backed by evidence the agent read. " + action.note
            action.note_ar = "أُوقف: إحدى العبارات لا يدعمها دليل قرأه الوكيل. " + action.note_ar
            package.tasks.append({"kind": "review", "owner": "reviewer", "item_seq": action.item_seq,
                                  "text": "The agent could not back every statement; review before sending.",
                                  "text_ar": "لم يتمكن الوكيل من دعم كل العبارات: راجعها قبل الإرسال."})
    pool = _pool(case, evidence, package)
    for attr in ("letter_en", "letter_ar"):
        kept, dropped = [], 0
        for line in getattr(package, attr).splitlines():
            if all(t in pool or t.replace(",", "") in pool for t in tokens(line)):
                kept.append(line)
            else:
                dropped += 1
        setattr(package, attr, "\n".join(kept))
        if dropped:
            language = "العربي" if attr == "letter_ar" else "الإنجليزي"
            package.tasks.append({"kind": "review", "owner": "reviewer", "item_seq": None,
                                  "text": f"{dropped} line(s) of the {attr[-2:]} letter were removed: unsupported numbers or codes.",
                                  "text_ar": f"حُذف {dropped} سطر من الخطاب {language}: أرقام أو رموز غير مدعومة."})
    package.citations = [c for c in package.citations if c in known]
    used = set(package.citations) | {e for a in package.actions for x in a.assertions for e in x.evidence}
    used |= {e.id for _d, finding in entries if finding.action == ACTION_REVIEW for e in finding.evidence}
    package.evidence = [{"id": e.id, "kind": e.kind, "summary": e.summary, "data": dict(e.data)}
                        for e in {x.id: x for x in evidence if x.id in used}.values()]
    # Routes must describe the verified actions, including any item held back above.
    verified = {a.item_seq: a for a in package.actions}
    package.sheet = action_sheet(case, [(d, replace(f, action=verified[d.item.seq].action,
                                                   route=verified[d.item.seq].route,
                                                   assertions=verified[d.item.seq].assertions))
                                       for d, f in entries if d.item.seq in verified])
    package.usage["verified"] = True
    return package


def supported(text: str, package_body: dict, claim: dict) -> list[str]:
    """Tokens of an edited letter that neither the package's evidence nor the claim contains (empty = fine)."""
    parts = [str(v) for v in claim.values()]
    for e in package_body.get("evidence", []):
        parts += [e["id"], e["summary"]] + [_num(v) if isinstance(v, int | float) else str(v) for v in e["data"].values()]
    parts += package_body.get("attachments", []) + package_body.get("corrections", {}).get("pa_refs", [])
    parts += [package_body.get("letter_en", ""), package_body.get("letter_ar", "")]  # the agent's own verified wording
    pool = "\n".join(parts)
    return [t for t in tokens(text) if t not in pool and t.replace(",", "") not in pool]
