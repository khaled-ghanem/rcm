"""The closed-month backtest (docs/recovery_change_plan.md, C46): a month the team already worked, run through the triage
blind, beside what the team actually got back.

Inputs: the month's denial sheet (claims with the payer's first answer, any layout the column mapper reads), its final
settlement or remittance (what was paid in the end, per line), and optionally the approvals export of that month.
Everything is loaded into a private in-memory database that disappears with the call: nothing is stored.

The report says what was **actionable**, never what Teriaq "would have recovered" (the payer decides): lines the team
did not get back that the triage marks ready (an approval on file, a coding fix, a field to resend), price differences,
lines under the small-line threshold, and clinical lines that one named paper answers. It also says, honestly, which
lines the triage would have closed that the team did get paid (where the triage was wrong).
"""

from __future__ import annotations

import io
import secrets
import tempfile
from typing import Any

import pandas as pd
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

from rcm.batch.excel import sanitize_cell
from rcm.claims import ingest, mapping
from rcm.db.session import create_schema, make_session_factory
from rcm.recovery_agent.triage import SMALL_SAR, TriageService

TENANT = "backtest"
CATEGORIES = ("approval_on_file", "coding_fix", "price_difference", "small_unworked", "one_paper", "other_ready")
APPROVAL_CODES = ("BE-1-4", "BE-1-5", "AD-2-6")
WORDS = {
    "en": {"approval_on_file": "Approval on file (or found near the date), not linked",
           "coding_fix": "A coding fix or a field to resend",
           "price_difference": "Contract price difference",
           "small_unworked": "Small lines (under the threshold) not worked",
           "one_paper": "Clinical lines one named paper answers",
           "other_ready": "Other lines ready to answer",
           "closed_but_paid": "Lines the triage would close that the team got paid",
           "sheets": ("Summary", "Lines"),
           "cols": {"category": "What was left", "lines": "Lines", "amount": "Not recovered (SAR)",
                    "claim": "Claim", "item": "Item", "payer": "Payer", "code": "Code", "denied": "Denied (SAR)",
                    "team_recovered": "Team recovered (SAR)", "triage": "Triage", "pathway": "NPHIES pathway"}},
    "ar": {"approval_on_file": "موافقة موجودة (أو قريبة من التاريخ) ولم تُربط",
           "coding_fix": "تصحيح ترميز أو حقل يُعاد إرساله",
           "price_difference": "فرق سعر العقد",
           "small_unworked": "بنود صغيرة (أقل من الحد) لم يُعمل عليها",
           "one_paper": "بنود سريرية يجيب عنها مستند واحد مسمّى",
           "other_ready": "بنود أخرى جاهزة للرد",
           "closed_but_paid": "بنود كان الفرز سيغلقها ودفعتها شركة التأمين للفريق",
           "sheets": ("الملخص", "البنود"),
           "cols": {"category": "ما تُرك", "lines": "البنود", "amount": "لم يُسترد (ريال)",
                    "claim": "المطالبة", "item": "البند", "payer": "شركة التأمين", "code": "الرمز", "denied": "المرفوض (ريال)",
                    "team_recovered": "استرده الفريق (ريال)", "triage": "الفرز", "pathway": "مسار نفيس"}},
}


class BacktestError(ValueError):
    """A sheet could not be read (the message says which and why)."""


def _canonical(content: bytes, filename: str, kind: str, date_order: str | None) -> pd.DataFrame:
    raw = ingest.read_table(content, filename, keep_headers=True)
    plain = ingest.read_table(content, filename)
    required = {"claims": ingest.CLAIM_REQUIRED, "approvals": ingest.APPROVAL_REQUIRED,
                "responses": ("claim_ref", "item_seq", "outcome")}[kind]
    if set(required) <= set(plain.columns):
        return plain
    proposal = mapping.propose(raw, kind)
    order = date_order or proposal.date_order
    if proposal.missing or order == "ambiguous":
        why = f"missing {', '.join(proposal.missing)}" if proposal.missing else "choose the date order (DMY or MDY)"
        raise BacktestError(f"{filename}: {why}")
    return mapping.apply(raw, kind, proposal.mapping, order)


def _category(row: dict[str, Any], small: float) -> str | None:
    """Why a line the team did not get back was actionable, or None (closed, or a person decides)."""
    if row["bucket"] == "close":
        return None
    req = (row.get("request") or {}).get("doc_type")
    if row["code"] in APPROVAL_CODES and (row["bucket"] == "ready" or row.get("candidate")):
        return "approval_on_file"
    if row["action"] == "correct":
        return "coding_fix"
    if row["code"] == "BE-1-3":
        return "price_difference"
    if row["at_stake"] < small and row["bucket"] in ("ready", "document"):
        return "small_unworked"
    if row["bucket"] == "document" and req not in (None, "contract", "prior_auth_response"):
        return "one_paper"
    if row["bucket"] == "ready":
        return "other_ready"
    return None


def run(claims: tuple[bytes, str], settlement: tuple[bytes, str], approvals: tuple[bytes, str] | None = None,
        date_order: str | None = None, small: float = SMALL_SAR) -> dict[str, Any]:
    """The backtest of one closed month: the summary by category and the lines, in a database that lives only here."""
    try:
        claim_frame = _canonical(*claims, "claims", date_order)
        paid_frame = _canonical(*settlement, "responses", date_order)
        pa_frame = _canonical(*approvals, "approvals", date_order) if approvals else None
    except (mapping.MappingError, ingest.KbError) as exc:
        raise BacktestError(str(exc)) from exc
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    try:
        create_schema(engine)
        sessions = make_session_factory(engine)
        secret = secrets.token_hex(16)
        try:
            ingest.ingest_claims(sessions, TENANT, "backtest", claim_frame, secret)
            if pa_frame is not None:
                ingest.ingest_approvals(sessions, TENANT, "backtest", pa_frame, secret)
        except ingest.KbError as exc:
            raise BacktestError(str(exc)) from exc
        with tempfile.TemporaryDirectory() as scratch:
            lines = TriageService(sessions, data_dir=scratch).items(TENANT)
    finally:
        engine.dispose()
    final: dict[tuple[str, str], float] = {}  # what the settlement says was paid in the end, per line
    for r in paid_frame.to_dict("records"):
        ref = str(r.get("claim_ref") or "").strip()
        for part in (r.get("item_seq"), r.get("service_code")):
            if part not in (None, ""):
                final[(ref, str(int(float(part))) if str(part).replace(".", "", 1).isdigit() else str(part).strip())] = \
                    float(r.get("approved_amount") or 0.0)
    first: dict[tuple[str, str], float] = {}  # what the first answer paid, per line
    for n, r in enumerate(claim_frame.to_dict("records"), start=1):
        seq = r.get("item_seq")
        key = (str(r["claim_ref"]).strip(), str(int(float(seq))) if seq not in (None, "") else str(n))
        first[key] = float(r.get("approved_amount") or 0.0)
    rows = []
    for x in lines:
        key = (x["claim_ref"], str(x["item_seq"]))
        got = final.get(key, final.get((x["claim_ref"], x["service_code"])))
        team = 0.0 if got is None else min(max(0.0, got - first.get(key, 0.0)), x["at_stake"])
        rows.append({"claim": x["claim_ref"], "item": x["item_seq"], "payer": x["payer"], "code": x["code"] or "",
                     "denied": x["at_stake"], "team_recovered": round(team, 2), "triage": x["bucket"],
                     "pathway": x["pathway"], "category": _category(x, small) if team < 0.005 else None,
                     "closed_but_paid": x["bucket"] == "close" and team > 0.005})
    summary = {c: {"lines": 0, "amount": 0.0} for c in (*CATEGORIES, "closed_but_paid")}
    for r in rows:
        for key in ([r["category"]] if r["category"] else []) + (["closed_but_paid"] if r["closed_but_paid"] else []):
            summary[key]["lines"] += 1
            summary[key]["amount"] = round(summary[key]["amount"] + r["denied"], 2)
    return {"lines": rows, "summary": summary, "denied": round(sum(r["denied"] for r in rows), 2),
            "team_recovered": round(sum(r["team_recovered"] for r in rows), 2), "count": len(rows)}


def workbook(result: dict[str, Any], lang: str = "en") -> bytes:
    w = WORDS["ar" if lang == "ar" else "en"]
    summary = pd.DataFrame([{"category": w[k], "lines": v["lines"], "amount": v["amount"]}
                            for k, v in result["summary"].items() if v["lines"]], columns=["category", "lines", "amount"])
    lines = pd.DataFrame([{**r, "category": w.get(r["category"], "") if r["category"] else ""} for r in result["lines"]],
                         columns=["claim", "item", "payer", "code", "denied", "team_recovered", "triage", "pathway",
                                  "category"])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in zip(w["sheets"], (summary, lines), strict=True):
            frame.map(sanitize_cell).rename(columns=w["cols"]).to_excel(writer, index=False, sheet_name=name)
            if lang == "ar":
                writer.sheets[name].sheet_view.rightToLeft = True
    return buffer.getvalue()
