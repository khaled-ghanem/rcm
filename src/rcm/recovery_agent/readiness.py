"""One safety contract for draft freshness, actionable replies and recorded correction review.

The fingerprint stays inside the encrypted reply body. It is an equality check, not an authorization credential.
No draft is silently rewritten and a sent reply remains an immutable historical record.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict

from rcm.recovery_agent.intake import denied_items
from rcm.recovery_agent.playbooks import Investigator
from rcm.recovery_agent.tools import Toolbox
from rcm.recovery_agent.types import ACTION_APPEAL, ACTION_CORRECT, APPEAL_ROUTES, SENDING_ACTIONS
from rcm.world.mechanisms import ASSERTIONS

WORKFLOW_VERSION = "recovery-20261109-2"


def source_signature(sessions, tenant: str, claim_ref: str, *, require_denials: bool = False) -> str:
    tools = Toolbox(sessions, tenant)
    case = tools.get_case(claim_ref)
    investigator = Investigator(tools, case)
    denied = denied_items(case)
    if require_denials and not denied:
        raise ValueError("This claim has no remaining denied items to prepare")
    findings = [asdict(investigator.investigate(d)) for d in denied]
    window = tools.resubmission_windows()(case.payer, case.service_date)
    source = {"case": asdict(case), "findings": findings, "window": window, "workflow": WORKFLOW_VERSION}
    encoded = json.dumps(source, sort_keys=True, ensure_ascii=False, default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def preparation(signature: str) -> dict:
    return {"workflow_version": WORKFLOW_VERSION, "source_signature": signature}


def assess(body: dict, status: str, *, current_signature: str | None = None) -> dict:
    actions = body.get("actions", [])
    sending = [a for a in actions if a.get("action") in SENDING_ACTIONS]
    sending_items = {a["item_seq"] for a in sending}
    corrections = sorted(a["item_seq"] for a in sending if a.get("action") == ACTION_CORRECT)
    stamp = body.get("preparation", {})
    stale = (stamp.get("workflow_version") != WORKFLOW_VERSION or not stamp.get("source_signature") or
             (current_signature is not None and stamp.get("source_signature") != current_signature))
    blockers = []
    if status not in ("sent", "superseded", "rejected"):
        if stale:
            blockers.append("stale_reply")
        if not sending:
            blockers.append("no_sending_action")
        if len({a["item_seq"] for a in actions}) != len(actions):
            blockers.append("duplicate_actions")
        if any(t.get("kind") == "review" and (t.get("item_seq") is None or t["item_seq"] in sending_items)
               for t in body.get("tasks", [])):
            blockers.append("unresolved_verification")
        evidence = {e.get("id") for e in body.get("evidence", [])}
        for a in sending:
            kind = a.get("correction")
            if a.get("action") == ACTION_CORRECT:
                if a.get("route") not in APPEAL_ROUTES and not kind:
                    blockers.append("missing_route")
            elif a.get("action") == ACTION_APPEAL and a.get("route") not in APPEAL_ROUTES:
                blockers.append("missing_route")
            if a.get("action") == ACTION_APPEAL:
                assertions = a.get("assertions", [])
                if not assertions or any(x.get("key") not in ASSERTIONS or not x.get("evidence") or
                                         not set(x["evidence"]) <= evidence for x in assertions):
                    blockers.append("unsupported_assertion")
                if not (body.get("letter_en", "").strip() or body.get("letter_ar", "").strip()):
                    blockers.append("missing_letter")
    state = ("stale" if "stale_reply" in blockers else "blocked" if blockers else
             "ready_for_review" if status == "draft" else status)
    return {"state": state, "blockers": sorted(set(blockers)), "sending_items": sorted(sending_items),
            "correction_items": corrections, "can_approve": status == "draft" and not blockers,
            "can_mark_sent": status == "approved" and not blockers}


def correction_checks(body: dict, checks: list[dict] | None, actor: str, at: str) -> list[dict]:
    required = set(assess(body, "draft")["correction_items"])
    checks = checks or []
    if len(checks) != len(required) or {c.get("item_seq") for c in checks} != required:
        raise ValueError("Record the source and verified change for every correction before approval")
    result = []
    for check in checks:
        reference, change = str(check.get("source_reference", "")).strip(), str(check.get("change", "")).strip()
        if check.get("confirmed") is not True or not 3 <= len(reference) <= 200 or not 10 <= len(change) <= 2000:
            raise ValueError("Confirm each correction against its source record and describe the exact change")
        result.append({"item_seq": check["item_seq"], "source_reference": reference, "change": change,
                       "confirmed": True, "reviewed_by": actor, "reviewed_at": at})
    return result
