"""Commercial reconciliation distinguishes contractual MRR, invoiced amounts and actual cash."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from rcm.control.models import Contract, Cost, Deployment, Invoice, OperatorAudit, Payment
from rcm.jsonutil import json_safe
from rcm.platform.errors import ApiError
from rcm.platform.metering.service import digest


def audit(db, actor: str, action: str, object_id: str, detail: dict | None = None) -> None:
    db.add(OperatorAudit(actor=actor, action=action, object_id=object_id, detail=detail or {}))


def register_deployment(db, body, hash_secret: str, actor: str, *, reason: str | None = None) -> tuple[Deployment, str]:
    key = "tq_agent_" + secrets.token_urlsafe(32)
    row = Deployment(**body.model_dump(), key_hash=digest(hash_secret, "control", "agent", key), key_prefix=key[:16])
    db.add(row)
    db.flush()
    audit(db, actor, "deployment_registered", row.id, {"reason": reason} if reason else {})
    return row, key


def public_invoice(row: Invoice) -> dict:
    return json_safe({"id": row.id, "customer_id": row.customer_id, "number": row.number, "period": row.period,
                      "amount_minor": row.amount_minor, "collected_minor": row.collected_minor,
                      "outstanding_minor": row.amount_minor - row.collected_minor, "due_on": row.due_on,
                      "state": row.state, "description": row.description, "currency": "SAR"})


def finances(db, period: str) -> dict:
    today = datetime.now(UTC).date()
    if int(period[:4]) == 0 or period == "9999-12":
        raise ApiError(422, "invalid_period", "Choose a supported calendar month")
    start = today.replace(year=int(period[:4]), month=int(period[5:]), day=1)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    mrr = db.scalar(select(func.sum(Contract.monthly_minor)).where(
        Contract.status == "active", Contract.starts_on <= today, Contract.ends_on >= today)) or 0
    billed = db.scalar(select(func.sum(Invoice.amount_minor)).where(Invoice.period == period, Invoice.state == "issued")) or 0
    outstanding = db.scalar(select(func.sum(Invoice.amount_minor - Invoice.collected_minor)).where(
        Invoice.state == "issued")) or 0
    payments = db.execute(select(Payment.kind, func.sum(Payment.amount_minor)).where(
        Payment.paid_on >= start, Payment.paid_on < end).group_by(Payment.kind)).all()
    net_collected = sum((-amount if kind == "refund" else amount) for kind, amount in payments)
    costs = db.scalar(select(func.sum(Cost.amount_minor)).where(Cost.period == period, Cost.state == "recorded")) or 0
    return {"currency": "SAR", "period": period, "contracted_mrr_minor": mrr, "invoiced_minor": billed,
            "collected_minor": net_collected, "outstanding_minor": outstanding,
            "recorded_costs_minor": costs, "net_cash_minor": net_collected - costs,
            "cost_source": "recorded_cost_entries", "cash_source": "recorded_payments_and_refunds"}


def record_payment(sessions, invoice_id: str, body, actor: str) -> dict:
    def same(row):
        return row.amount_minor == body.amount_minor and row.kind == body.kind and row.paid_on == body.paid_on

    try:
        with sessions.begin() as db:
            # Acquire the invoice's write lock before reading payment references, including on SQLite.
            changed = db.execute(update(Invoice).where(Invoice.id == invoice_id).values(collected_minor=Invoice.collected_minor))
            if changed.rowcount != 1:
                raise ApiError(404, "not_found", "Invoice not found")
            old = db.scalar(select(Payment).where(Payment.invoice_id == invoice_id, Payment.reference == body.reference))
            invoice = db.get(Invoice, invoice_id)
            if old:
                if not same(old):
                    raise ApiError(409, "payment_conflict", "This payment reference was used with different details")
                return public_invoice(invoice)
            if invoice.state != "issued":
                raise ApiError(409, "invoice_state", "Only an issued invoice can receive payments")
            delta = body.amount_minor if body.kind == "payment" else -body.amount_minor
            changed = db.execute(update(Invoice).where(Invoice.id == invoice_id,
                Invoice.collected_minor + delta >= 0, Invoice.collected_minor + delta <= Invoice.amount_minor).values(
                    collected_minor=Invoice.collected_minor + delta))
            if changed.rowcount != 1:
                raise ApiError(409, "payment_amount", "Payment exceeds the outstanding balance or refund exceeds collected cash")
            db.add(Payment(invoice_id=invoice_id, reference=body.reference, amount_minor=body.amount_minor,
                           kind=body.kind, recorded_by=actor, paid_on=body.paid_on))
            audit(db, actor, f"invoice_{body.kind}", invoice_id, {"amount_minor": body.amount_minor})
            db.flush()
            db.refresh(invoice)
            return public_invoice(invoice)
    except IntegrityError:
        with sessions() as db:
            old = db.scalar(select(Payment).where(Payment.invoice_id == invoice_id, Payment.reference == body.reference))
            if old is None or not same(old):
                raise ApiError(409, "payment_conflict", "This payment reference was already used") from None
            return public_invoice(db.get(Invoice, invoice_id))
