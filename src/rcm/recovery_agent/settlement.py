"""The settlement dossier (docs/recovery_change_plan.md C24): what is still denied after the appeals, taken first to the
joint reconciliation committee with the payer and then, for what remains, to the CHI Conciliation and Settlement Center.

- **The joint committee.** Each line can carry what the committee agreed: paid (the payer pays it), closed (the
  hospital accepts the denial) or to the CHI center; a line agreed paid or closed leaves the dossier for the center.
- **Approval before it goes out.** A dossier is a financial claim on the payer: the organization's administrator or a
  recovery approver (the finance manager holds that role) approves it per payer; until then it is printed as a draft.
- **The dossier itself** is a printable page in Arabic or English (the browser prints it to paper or PDF): per payer the
  lines, their history and the committee's outcome, the total, and who approved it when.

Kept in the organization's settings (`config_json`): the committee outcomes by line and the approvals by payer.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from html import escape
from typing import Any

from sqlalchemy.orm import Session

from rcm.db.models import AuditLog, Tenant

OUTCOMES = ("agreed_paid", "agreed_closed", "to_chi")
WORDS = {
    "en": {"title": "Settlement dossier", "payer": "Payer", "claim": "Claim", "item": "Item", "service": "Service",
           "code": "First denial code", "amount": "Still denied (SAR)", "rounds": "Rounds", "answer": "Payer's last answer",
           "decided": "Answered on", "committee": "Joint committee", "total": "Total", "lines": "lines",
           "draft": "DRAFT: not approved for sending. The organization's finance approver must approve it first.",
           "approved": "Approved by {by} on {at}.", "none": "No line is still denied after its appeal.",
           "agreed_paid": "Agreed: paid", "agreed_closed": "Agreed: closed", "to_chi": "To the CHI center", "": "Not met yet",
           "lede": "Lines whose last appeal the payer did not pay, for the joint reconciliation committee and then the CHI "
                   "Conciliation and Settlement Center."},
    "ar": {"title": "ملف التسوية", "payer": "شركة التأمين", "claim": "المطالبة", "item": "البند", "service": "الخدمة",
           "code": "رمز الرفض الأول", "amount": "ما زال مرفوضًا (ريال)", "rounds": "الجولات", "answer": "رد الشركة الأخير",
           "decided": "تاريخ الرد", "committee": "اللجنة المشتركة", "total": "الإجمالي", "lines": "بند",
           "draft": "مسودة: غير معتمدة للإرسال. يجب أن يعتمدها المسؤول المالي للمنشأة أولًا.",
           "approved": "اعتمدها {by} في {at}.", "none": "لا يوجد بند ما زال مرفوضًا بعد اعتراضه.",
           "agreed_paid": "اتُّفق: يُدفع", "agreed_closed": "اتُّفق: يُغلق", "to_chi": "إلى مركز المجلس", "": "لم تجتمع بعد",
           "lede": "البنود التي لم تدفعها شركة التأمين بعد آخر اعتراض، للجنة التسوية المشتركة ثم مركز الصلح والتسويات "
                   "بمجلس الضمان الصحي."},
}


class SettlementError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _config(db: Session, tenant: str) -> tuple[Tenant, dict[str, Any]]:
    row = db.get(Tenant, tenant)
    if row is None:
        row = Tenant(id=tenant, name=tenant)
        db.add(row)
        db.flush()
    return row, dict(row.config_json or {})


def committee(db: Session, tenant: str) -> dict[str, dict[str, Any]]:
    row = db.get(Tenant, tenant)
    return dict(((row.config_json or {}) if row is not None else {}).get("recovery_committee") or {})


def approvals(db: Session, tenant: str) -> dict[str, dict[str, Any]]:
    row = db.get(Tenant, tenant)
    return dict(((row.config_json or {}) if row is not None else {}).get("settlement_approvals") or {})


def record_committee(db: Session, tenant: str, claim_ref: str, seq: int, outcome: str, met_on: date,
                     amount: float | None, user: str) -> dict[str, Any]:
    """What the joint committee agreed for one line (an agreed payment may be part of the amount)."""
    if outcome not in OUTCOMES:
        raise SettlementError("invalid_request", f"outcome must be one of {', '.join(OUTCOMES)}")
    row, config = _config(db, tenant)
    records = dict(config.get("recovery_committee") or {})
    records[f"{claim_ref}|{seq}"] = {"outcome": outcome, "met_on": met_on.isoformat(),
                                     "amount": round(float(amount), 2) if amount is not None else None, "by": user}
    config["recovery_committee"] = records  # a settled line leaves the payer's dossier: its approval no longer holds
    row.config_json = config
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="settlement_committee", object_type="claim",
                    object_id=claim_ref, detail={"item": seq, "outcome": outcome}))
    db.commit()
    return records[f"{claim_ref}|{seq}"]


def with_committee(rows: list[dict[str, Any]], records: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**r, "committee": (records.get(f"{r['claim']}|{r['item']}") or {}).get("outcome") or ""} for r in rows]


def for_center(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What still goes to the CHI center: lines the committee did not settle."""
    return [r for r in rows if r.get("committee") not in ("agreed_paid", "agreed_closed")]


def approve(db: Session, tenant: str, payer: str, rows: list[dict[str, Any]], user: str) -> dict[str, Any]:
    """The finance approver approves one payer's dossier as it stands (its lines and total are recorded)."""
    mine = [r for r in rows if r["payer"] == payer]
    if not mine:
        raise SettlementError("not_found", "Nothing of this payer is in the dossier")
    row, config = _config(db, tenant)
    record = {"by": user, "at": datetime.now(UTC).isoformat(timespec="minutes"), "lines": len(mine),
              "amount": round(sum(float(r["amount"]) for r in mine), 2),
              "keys": sorted(f"{r['claim']}|{r['item']}" for r in mine)}
    approved = dict(config.get("settlement_approvals") or {})
    approved[payer] = record
    config["settlement_approvals"] = approved
    row.config_json = config
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="settlement_approved", object_type="payer", object_id=payer,
                    detail={"lines": record["lines"], "amount": record["amount"]}))
    db.commit()
    return record


def is_approved(record: dict[str, Any] | None, rows: list[dict[str, Any]]) -> bool:
    return record is not None and record.get("keys") == sorted(f"{r['claim']}|{r['item']}" for r in rows)
    return bool(record) and record.get("keys") == sorted(f"{r['claim']}|{r['item']}" for r in rows)


def dossier(rows: list[dict[str, Any]], approved: dict[str, dict[str, Any]], lang: str = "ar",
            payer: str | None = None) -> str:
    """The printable dossier: per payer, its lines with the committee's outcome, the total and the approval."""
    w = WORDS["ar" if lang == "ar" else "en"]
    payers = sorted({r["payer"] for r in rows if payer is None or r["payer"] == payer})
    cols = ("claim", "item", "service", "code", "amount", "rounds", "answer", "decided", "committee")
    parts = []
    for p in payers:
        mine = [r for r in rows if r["payer"] == p]
        record = approved.get(p)
        ok = is_approved(record, mine)
        head = "".join(f"<th>{escape(w[c])}</th>" for c in cols)
        body = "".join("<tr>" + "".join(
            f"<td>{escape(w[str(r.get(c) or '')] if c == 'committee' else str(r.get(c) if c != 'amount' else f'{r[c]:.2f}'))}</td>"
            for c in cols) + "</tr>" for r in mine)
        total = sum(float(r["amount"]) for r in mine)
        stamp = (f'<p class="ok">{escape(w["approved"].format(by=record["by"], at=record["at"]))}</p>' if ok and record
                 else f'<p class="draft">{escape(w["draft"])}</p>')
        parts.append(f'<section><h2>{escape(w["payer"])}: <bdi>{escape(p)}</bdi></h2>{stamp}<table><thead><tr>{head}'
                     f'</tr></thead><tbody>{body}</tbody></table><p><b>{escape(w["total"])}:</b> {total:.2f} · '
                     f'{len(mine)} {escape(w["lines"])}</p></section>')
    style = ("@page{size:A4 landscape;margin:12mm}body{font-family:'IBM Plex Sans Arabic',Arial,sans-serif;font-size:10pt}"
             "table{border-collapse:collapse;width:100%}th,td{border:0.3mm solid #999;padding:1.5mm;text-align:start}"
             "th{background:#eee}.draft{color:#a40000;font-weight:bold}.ok{color:#05603a}section{break-inside:avoid;"
             "margin-block-end:8mm}")
    content = "".join(parts) or f"<p>{escape(w['none'])}</p>"
    return (f'<!doctype html><html lang="{"ar" if lang == "ar" else "en"}" dir="{"rtl" if lang == "ar" else "ltr"}"><head>'
            f'<meta charset="utf-8"><title>{escape(w["title"])}</title><style>{style}</style></head><body>'
            f'<h1>{escape(w["title"])}</h1><p>{escape(w["lede"])}</p>{content}</body></html>')
