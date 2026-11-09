"""What came back: the payers' answers to what was sent, in bulk, and the money they make real (docs/recovery_change_plan.md
C48 / C53 / C14).

* **Answers in bulk**: the next statement (or remittance) as a sheet, read through the column mapper (kind `responses`):
  each answered line of a claim whose package was sent becomes that claim's next round, as one answer typed in the
  package drawer would (`RecoveryService.record_response`). Lines of claims nothing was sent for are counted, not
  guessed at.
* **Money states, never mixed** (C53): prepared (packages waiting for review or sending), submitted (sent), additional
  accepted amounts (payer adjudication, not cash receipts), written off and sent to patient accounts (people's
  decisions), lapsed (a deadline passed with nothing prepared).
* **Learned chances** (C14): per payer and reason code, the share of answered appeals the payer paid, as a Wilson lower
  bound once there are MIN_ANSWERED answers, so a few lucky answers never look like a sure thing.
"""

from __future__ import annotations

import io
import math
from collections import defaultdict
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from rcm.admin import branches
from rcm.batch.excel import sanitize_cell
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem, RecoveryLineState, RecoveryPackage

MIN_ANSWERED = 10
Z = 1.96
PREPARED, SUBMITTED = ("draft", "approved"), ("sent",)


def _wilson_low(won: int, n: int) -> float:
    if n == 0:
        return 0.0
    p = won / n
    denom = 1 + Z * Z / n
    centre = p + Z * Z / (2 * n)
    margin = Z * math.sqrt(p * (1 - p) / n + Z * Z / (4 * n * n))
    return max(0.0, (centre - margin) / denom)


def _sent_items(db: Session, tenant: str) -> list[tuple[RecoveryPackage, dict]]:
    """Every sending action of every sent package: (package, action)."""
    out = []
    for p in db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                      RecoveryPackage.status == "sent")):
        for a in (p.body or {}).get("actions", []):
            if a.get("action") in ("appeal", "correct"):
                out.append((p, a))
    return out


def _decisions(db: Session, tenant: str) -> dict[tuple[str, int, int], ClaimDecision]:
    rows = db.execute(select(Claim.claim_ref, ClaimDecision).join(Claim, Claim.id == ClaimDecision.claim_id)
                      .where(Claim.tenant_id == tenant)).all()
    return {(ref, d.item_seq, d.round): d for ref, d in rows}


def answered(db: Session, tenant: str) -> list[dict[str, Any]]:
    """Each sent line with the payer's later answer: payer, code, at stake, newly paid, won."""
    decisions = _decisions(db, tenant)
    out = []
    for p, a in _sent_items(db, tenant):
        later = decisions.get((p.claim_ref, a["item_seq"], p.round + 1))
        if later is None:
            continue
        before = decisions.get((p.claim_ref, a["item_seq"], p.round))
        paid_before = float(before.approved_amount or 0) if before is not None else 0.0
        newly = max(0.0, float(later.approved_amount or 0) - paid_before)
        out.append({"claim_ref": p.claim_ref, "item_seq": a["item_seq"], "payer": p.payer, "code": a.get("reason_code"),
                    "at_stake": float(a.get("at_stake") or 0), "recovered": round(min(newly, float(a.get("at_stake") or 0)), 2),
                    "won": newly > 0.005, "decided_on": later.decided_on})
    return out


def learned_rates(db: Session, tenant: str) -> dict[tuple[str, str | None], float]:
    """Per payer and code with at least MIN_ANSWERED answers: the Wilson lower bound of the share paid."""
    counts: dict[tuple[str, str | None], list[int]] = defaultdict(lambda: [0, 0])
    for x in answered(db, tenant):
        c = counts[(x["payer"], x["code"])]
        c[0] += x["won"]
        c[1] += 1
    return {k: round(_wilson_low(won, n), 2) for k, (won, n) in counts.items() if n >= MIN_ANSWERED}


def money(db: Session, tenant: str, lines: list[dict[str, Any]], today: date | None = None) -> dict[str, dict[str, float]]:
    """The money states (C53): every amount is in exactly one of them, and only a payer's answer makes it recovered."""
    today = today or date.today()
    out = {k: {"lines": 0, "amount": 0.0} for k in ("prepared", "submitted", "recovered", "written_off",
                                                     "patient_collection", "lapsed")}

    def add(state: str, amount: float) -> None:
        out[state]["lines"] += 1
        out[state]["amount"] = round(out[state]["amount"] + amount, 2)

    latest: dict[str, RecoveryPackage] = {}
    for p in db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                      RecoveryPackage.status.in_((*PREPARED, *SUBMITTED)))):
        if p.claim_ref not in latest or (p.round, p.id) > (latest[p.claim_ref].round, latest[p.claim_ref].id):
            latest[p.claim_ref] = p
    for x in answered(db, tenant):
        if x["won"]:
            add("recovered", x["recovered"])
    answered_keys = {(x["claim_ref"], x["item_seq"]) for x in answered(db, tenant)}
    for p in latest.values():
        state = "submitted" if p.status in SUBMITTED else "prepared"
        for a in (p.body or {}).get("actions", []):
            if a.get("action") in ("appeal", "correct", "request_reason") and (p.claim_ref, a["item_seq"]) not in answered_keys:
                add(state, float(a.get("at_stake") or 0))
    for r in db.scalars(select(RecoveryLineState).where(RecoveryLineState.tenant_id == tenant)):
        add(r.state if r.state in ("written_off", "patient_collection") else "written_off", float(r.amount or 0))
    for x in lines:
        if (not x.get("state") and x["claim_ref"] not in latest and x.get("deadline") is not None
                and x["deadline"] < today and x["bucket"] != "close"):
            add("lapsed", x["at_stake"])
    return out


def load_responses(service: Any, sessions: Any, tenant: str, user: str, frame: pd.DataFrame,
                   sites: frozenset[int] | None = None) -> dict[str, int]:
    """The payers' answers in a sheet (canonical columns from the mapper: claim_ref, item_seq or service_code, outcome,
    approved_amount, reason_codes, remark, decided_on). One new round per claim whose package was sent; claims with no
    sent package, unknown lines and answers already recorded are counted as skipped."""
    from rcm.recovery_agent.service import NotFound, RecoveryError

    frame = frame.astype(object).where(pd.notna(frame), None)
    rows = [r for r in frame.to_dict("records") if r.get("claim_ref") and r.get("outcome")]
    by_claim: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_claim[str(r["claim_ref"]).strip()].append(r)
    recorded = lines = skipped = 0
    with sessions() as db:
        allowed = set(db.scalars(select(Claim.claim_ref).where(
            Claim.tenant_id == tenant, *([branches.clause(Claim.site_id, sites)] if sites is not None else []))))
        items: dict[tuple[str, str], list[int]] = defaultdict(list)
        for ref, code, seq in db.execute(
            select(Claim.claim_ref, ClaimItem.service_code, ClaimItem.seq).join(Claim, Claim.id == ClaimItem.claim_id)
            .where(Claim.tenant_id == tenant, Claim.claim_ref.in_(list(by_claim)))):
            items[(ref, code)].append(seq)
    for ref, group in by_claim.items():
        if ref not in allowed:
            skipped += len(group)
            continue
        answers = []
        for r in group:
            try:
                seq = r.get("item_seq")
                if seq not in (None, ""):
                    number = float(seq)
                    if not number.is_integer():
                        raise ValueError("item sequence must be an integer")
                    seq = int(number)
                else:
                    found = items.get((ref, str(r.get("service_code") or "").strip()), [])
                    seq = found[0] if len(found) == 1 else None
                # An upload date is not a payer decision or a provider receipt date.
                decided = date.fromisoformat(str(r.get("decided_on") or "")[:10])
                received = date.fromisoformat(str(r["received_on"])[:10]) if r.get("received_on") else None
            except (TypeError, ValueError, OverflowError):
                skipped += 1
                continue
            if seq is None:
                skipped += 1
                continue
            answers.append({"item_seq": seq, "outcome": r["outcome"], "approved_amount": r.get("approved_amount") or 0.0,
                            "approved_qty": r.get("approved_qty"),
                            "reason_codes": [c for c in str(r.get("reason_codes") or "").split(";") if c],
                            "remark": r.get("remark"), "decided_on": decided, "received_on": received})
        if not answers:
            continue
        decided = answers[0]["decided_on"]
        try:
            service.record_response(tenant, ref, decided, answers, user)
        except (RecoveryError, NotFound):  # nothing was sent for this claim, or its answer is already in
            skipped += len(answers)
            continue
        recorded += 1
        lines += len(answers)
    return {"claims": recorded, "lines": lines, "skipped": skipped}


# ---- the settlement file (C24) ----------------------------------------------------------------------------------------
SETTLEMENT_HEADERS = {
    "en": {"payer": "Payer", "claim": "Claim", "item": "Item", "service": "Service", "code": "First denial code",
           "amount": "Still denied (SAR)", "rounds": "Rounds answered", "route": "Our last answer",
           "answer": "Payer's last answer", "remark": "Payer's last remark", "decided": "Answered on",
           "lines": "Lines", "sheets": ("Summary", "Lines")},
    "ar": {"payer": "شركة التأمين", "claim": "المطالبة", "item": "البند", "service": "الخدمة", "code": "رمز الرفض الأول",
           "amount": "ما زال مرفوضًا (ريال)", "rounds": "جولات أُجيبت", "route": "ردنا الأخير",
           "answer": "رد شركة التأمين الأخير", "remark": "ملاحظة شركة التأمين الأخيرة", "decided": "تاريخ الرد",
           "lines": "البنود", "sheets": ("الملخص", "البنود")},
}


def settlement_rows(db: Session, tenant: str, payer: str | None = None) -> list[dict[str, Any]]:
    """Lines whose last appeal the payer did not pay: what goes to the joint reconciliation and then the CHI
    Conciliation and Settlement Center, with each line's history."""
    decisions = _decisions(db, tenant)
    names = {(ref, seq): (code, name) for ref, seq, code, name in db.execute(
        select(Claim.claim_ref, ClaimItem.seq, ClaimItem.service_code, ClaimItem.service_name)
        .join(Claim, Claim.id == ClaimItem.claim_id).where(Claim.tenant_id == tenant))}
    last: dict[tuple[str, int], tuple[RecoveryPackage, dict]] = {}
    for p, a in _sent_items(db, tenant):
        key = (p.claim_ref, a["item_seq"])
        if key not in last or p.round > last[key][0].round:
            last[key] = (p, a)
    out = []
    for (ref, seq), (p, a) in sorted(last.items()):
        if payer is not None and p.payer != payer:
            continue
        answer = decisions.get((ref, seq, p.round + 1))
        if answer is None or answer.outcome == "approved":
            continue
        first = decisions.get((ref, seq, 1))
        code, name = names.get((ref, seq), ("", ""))
        out.append({"payer": p.payer, "claim": ref, "item": seq, "service": f"{code} {name or ''}".strip(),
                    "code": ";".join((first.reason_codes or []) if first is not None else []),
                    "amount": _still_denied(a, answer, decisions.get((ref, seq, p.round))),
                    "rounds": p.round, "route": a.get("route") or a.get("action"),
                    "answer": ";".join(answer.reason_codes or []) or answer.outcome, "remark": answer.remark or "",
                    "decided": answer.decided_on.isoformat()})
    return out


def _still_denied(action: dict, answer: ClaimDecision, before: ClaimDecision | None) -> float:
    """What the payer still holds back after its answer: what was argued, less what the answer newly paid."""
    paid_before = float(before.approved_amount or 0) if before is not None else 0.0
    newly = max(0.0, float(answer.approved_amount or 0) - paid_before)
    return round(max(0.0, float(action.get("at_stake") or 0) - newly), 2)


def settlement_book(rows: list[dict[str, Any]], lang: str = "en") -> bytes:
    head = SETTLEMENT_HEADERS["ar" if lang == "ar" else "en"]
    lines = pd.DataFrame(rows, columns=["payer", "claim", "item", "service", "code", "amount", "rounds", "route",
                                        "answer", "remark", "decided"])
    summary = (lines.groupby("payer").agg(lines=("claim", "size"), amount=("amount", "sum")).reset_index()
               if len(lines) else pd.DataFrame(columns=["payer", "lines", "amount"]))
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in zip(head["sheets"], (summary, lines), strict=True):
            frame.map(sanitize_cell).rename(columns=head).to_excel(writer, index=False, sheet_name=name)
            if lang == "ar":
                writer.sheets[name].sheet_view.rightToLeft = True
    return buffer.getvalue()
