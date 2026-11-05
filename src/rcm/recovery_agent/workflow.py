"""Shared line coverage and follow-up projection for recovery replies."""

from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import select

from rcm.admin import branches
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem, RecoveryLineState, RecoveryPackage
from rcm.localize.glossary import arabic_name
from rcm.recovery_agent.deadlines import for_item, today
from rcm.recovery_agent.tools import Toolbox
from rcm.world.official import PAYER_REVIEW_DAYS

SENDING = frozenset(("appeal", "correct", "request_reason"))
STAGES = ("to_approve", "to_send", "waiting", "answered", "closed")


def sent_items(body: dict) -> set[int]:
    return {a["item_seq"] for a in (body or {}).get("actions", []) if a.get("action") in SENDING}


def followup(sessions, tenant: str, sites: frozenset[int] | None = None) -> list[dict]:
    """Latest reply per claim, including fully accepted responses. Approval is not payment."""
    windows = Toolbox(sessions, tenant).resubmission_windows()
    with sessions() as db:
        reply_refs = select(RecoveryPackage.claim_ref).where(
            RecoveryPackage.tenant_id == tenant, RecoveryPackage.status != "superseded")
        claims = {c.claim_ref: c for c in db.scalars(select(Claim).where(
            Claim.tenant_id == tenant, Claim.claim_ref.in_(reply_refs),
            *([branches.clause(Claim.site_id, sites)] if sites is not None else [])))}
        if not claims:
            return []
        ids = [c.id for c in claims.values()]
        decisions: dict[tuple[int, int], ClaimDecision] = {}
        by_round: dict[tuple[int, int], list[ClaimDecision]] = defaultdict(list)
        all_decisions = list(db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id.in_(ids))))
        for d in all_decisions:
            by_round[(d.claim_id, d.round)].append(d)
            key = (d.claim_id, d.item_seq)
            if key not in decisions or decisions[key].round < d.round:
                decisions[key] = d
        amounts = {(i.claim_id, i.seq): i.amount for i in db.scalars(
            select(ClaimItem).where(ClaimItem.claim_id.in_(ids)))}
        closed = {(s.claim_ref, s.item_seq) for s in db.scalars(
            select(RecoveryLineState).where(RecoveryLineState.tenant_id == tenant))}
        latest = {}
        for p in db.scalars(select(RecoveryPackage).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref.in_(claims),
                RecoveryPackage.status != "superseded").order_by(RecoveryPackage.round, RecoveryPackage.id)):
            latest[p.claim_ref] = p
        rows = []
        for ref, p in latest.items():
            c = claims[ref]
            covered = sent_items(p.body)
            answered = {seq: decisions[(c.id, seq)] for seq in covered
                        if (c.id, seq) in decisions and decisions[(c.id, seq)].round > p.round}
            pending = covered - answered.keys() if p.status == "sent" else set()
            stage = {"draft": "to_approve", "approved": "to_send", "rejected": "to_approve"}.get(p.status, "waiting")
            if p.status == "sent" and not pending:
                stage = "answered"
            if covered and all((ref, seq) in closed for seq in covered) or not p.sending and p.status == "approved":
                stage = "closed"
            due = p.sent_on + timedelta(days=PAYER_REVIEW_DAYS) if stage == "waiting" and p.sent_on else None
            residual = round(sum(max(0, amounts.get((c.id, seq), 0) - d.approved_amount)
                                 for seq, d in answered.items()), 2)
            next_action = {"to_approve": "review", "to_send": "record_sending", "waiting": "follow_up",
                           "closed": "view_record"}.get(stage, "next_round" if residual > 0 else "reconcile")
            if p.status == "rejected":
                next_action = "revise"
            from rcm.recovery_agent.service import RecoveryService

            starts = [for_item(windows, c.payer, c.service_date,
                               {"decided_on": d.decided_on, "received_on": d.received_on})
                      for d in by_round[(c.id, p.round)] if d.item_seq in covered]
            deadline_info = min(starts, key=lambda x: x["date"]) if starts else None
            response_target = deadline_info["date"] if deadline_info else p.deadline
            active_target = due if stage == "waiting" else response_target if stage in ("to_approve", "to_send") else None
            rows.append({"claim_ref": ref, "payer": c.payer, "payer_ar": arabic_name(c.payer),
                         "denied_items": len(covered), "at_stake": p.at_stake,
                         "deadline": response_target,
                         "deadline_info": deadline_info,
                         "payer_due": due, "package": RecoveryService._row(p), "stage": stage,
                         "pending_items": sorted(pending), "answered_items": sorted(answered),
                         "remaining_denied": residual, "next_action": next_action,
                         "overdue": bool(active_target and active_target < today()), "payer_due_estimated": True,
                         "timeline": [{"event": "prepared", "at": p.created_at},
                                      *([{"event": "reviewed", "at": p.reviewed_at}] if p.reviewed_at else []),
                                      *([{"event": "sent", "at": p.sent_on}] if p.sent_on else []),
                                      *([{"event": "answered", "at": max(d.received_on or d.decided_on
                                                                          for d in answered.values())}]
                                        if answered else [])]})
    return sorted(rows, key=lambda r: (not r["overdue"], STAGES.index(r["stage"]),
                                      str(r["payer_due"] or r["deadline"] or "9999"), -r["at_stake"]))
