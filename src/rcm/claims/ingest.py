"""Loading a hospital's own claims data: claims with their items and decisions, approvals, coverage, document text.

One row per claim item (CSV or Excel). Dates must be ISO (YYYY-MM-DD): a day/month order is never guessed. A patient
identifier never reaches the database: `member_id` is turned into a keyed hash with a per-tenant key (HMAC of the
deployment secret and the tenant), and the hash is what joins claims, approvals and coverage. Payer names are
normalized like every other upload. A sandbox tenant (a synthetic world) refuses real data, and real data is
`origin = uploaded`. Diagnoses and document text are stored encrypted when RCM_DATA_KEY is set (`rcm.db.crypto`), and
in prod nothing is loaded without it. A claim with no answer yet is a draft: its `submitted_on` defaults to the service
date and the claim check reads it as of today.

Columns (case and spaces do not matter):

* claims: claim_ref, payer, service_date, service_code, quantity, and unit_price or amount (required); member_id,
  encounter_type (outpatient | emergency | inpatient), department, submitted_on, pa_refs (separated by ;), diagnoses (;),
  item_seq, service_name, service_category, invoice_no, sbs_code (the SBS code sent to NPHIES), mrn and visit_ref
  (the hospital's own numbers, kept encrypted), days_supply, tooth, surface, admission_date, discharge_date; and, for
  answered claims,
  outcome (approved | partial | denied),
  approved_amount, approved_qty, reason_codes (;), remark, decided_on.
* approvals: pa_ref, member_id, payer, service_code, approved_qty, decided_on, valid_until (required); requested_qty, status.
* coverage: member_id, payer, policy_start, policy_end (required); policy_class.
"""

from __future__ import annotations

import io
import re
from datetime import date

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.codes.sbs import hyphenate
from rcm.config import get_settings
from rcm.data.archive import ArchiveError, check_zip
from rcm.data.claims_parser import normalize_payer
from rcm.db.crypto import encrypting
from rcm.db.models import AuditLog
from rcm.db.world_models import (
    ORIGIN_UPLOADED,
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    Member,
    PriorAuthorization,
)
from rcm.platform.hashing import hash_identifier
from rcm.world.kb import KbError, NotFound, _guard_upload

MAX_ROWS = 200_000
ENCOUNTERS = ("outpatient", "emergency", "inpatient")
OUTCOMES = ("approved", "partial", "denied")
CLAIM_REQUIRED = ("claim_ref", "payer", "service_date", "service_code", "quantity")
APPROVAL_REQUIRED = ("pa_ref", "member_id", "payer", "service_code", "approved_qty", "decided_on", "valid_until")
COVERAGE_REQUIRED = ("member_id", "payer", "policy_start", "policy_end")
ITEM_DETAILS = ("days_supply", "tooth", "surface", "admission_date", "discharge_date")  # kept per item when given


def member_key(member_id: str, tenant_id: str, secret: str) -> str:
    """The keyed hash that stands for a patient; the key differs per tenant, so hashes never match across hospitals."""
    return hash_identifier(str(member_id).strip(), f"{secret}:{tenant_id}")


def sections_of(text: str) -> list[dict]:
    """A document's text split into sections at blank lines (S1, S2, ...); the first line of each is its heading."""
    parts = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    return [{"ref": f"S{i}", "heading": p.split("\n", 1)[0][:80], "text": p} for i, p in enumerate(parts, start=1)]


def _guard(db: Session, tenant_id: str) -> None:
    """Real claims go to a real tenant, and in prod only encrypted (clinical text must not sit in the clear)."""
    _guard_upload(db, tenant_id)
    if get_settings().env == "prod" and not encrypting():
        raise KbError("set RCM_DATA_KEY before loading claims: diagnoses and documents are stored encrypted")


def read_table(content: bytes, filename: str, keep_headers: bool = False) -> pd.DataFrame:
    """The sheet as text cells. Headers become our snake_case unless `keep_headers` (the column mapper shows the
    hospital's own headers)."""
    name = (filename or "").lower()
    try:
        if name.endswith(".xlsx"):
            check_zip(content)
            frame = pd.read_excel(io.BytesIO(content), dtype=str)
        elif name.endswith(".csv"):
            frame = pd.read_csv(io.StringIO(content.decode("utf-8-sig")), dtype=str, sep=None, engine="python")
        else:
            raise KbError("only .xlsx and .csv files are supported")
    except ArchiveError as exc:
        raise KbError(f"the spreadsheet could not be opened: {exc}") from exc
    except KbError:
        raise
    except Exception as exc:
        raise KbError("the file could not be read as a table") from exc
    if not keep_headers:
        frame.columns = [re.sub(r"\s+", "_", str(c).strip().lower()) for c in frame.columns]
    elif len(set(map(str, frame.columns))) != len(frame.columns):
        raise KbError("two columns have the same header")
    if len(frame) > MAX_ROWS:
        raise KbError(f"at most {MAX_ROWS} rows per upload")
    return frame.astype(object).where(frame.notna(), None)  # pandas 3 string columns keep NaN unless object


def _need(frame: pd.DataFrame, columns: tuple[str, ...]) -> None:
    missing = [c for c in columns if c not in frame.columns]
    if missing:
        raise KbError(f"missing column(s): {', '.join(missing)}")


def _day(value, row: int, column: str, required: bool = True) -> date | None:
    if value is None or not str(value).strip():
        if required:
            raise KbError(f"row {row}: {column} is required")
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError as exc:
        raise KbError(f"row {row}: {column} is not an ISO date (YYYY-MM-DD)") from exc


def _date(value, row: int, column: str) -> date:
    day = _day(value, row, column)
    assert day is not None  # _day raises when a required date is missing
    return day


def _number(value, row: int, column: str, required: bool = True) -> float | None:
    if value is None or not str(value).strip():
        if required:
            raise KbError(f"row {row}: {column} is required")
        return None
    try:
        return float(str(value).replace(",", ""))
    except ValueError as exc:
        raise KbError(f"row {row}: {column} must be a number") from exc


def _text(value, row: int, column: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise KbError(f"row {row}: {column} is required")
    return text


def _payer(value, row: int) -> str:
    payer = normalize_payer(value)
    if not payer:
        raise KbError(f"row {row}: payer is required")
    return payer


def _list(value) -> list[str]:
    return [x.strip() for x in str(value or "").split(";") if x.strip()]


def ingest_claims(sessions: sessionmaker[Session], tenant_id: str, user: str, frame: pd.DataFrame, secret: str,
                  replace: bool = False, site_id: int | None = None, scope: frozenset[int] | None = None) -> dict:
    """Load claims for one branch (`site_id`, None = the whole hospital). `scope` is the uploader's branches: a
    person limited to branches cannot replace another branch's claims."""
    _need(frame, CLAIM_REQUIRED)
    if "unit_price" not in frame.columns and "amount" not in frame.columns:
        raise KbError("missing column: unit_price or amount")
    claims: dict[str, dict] = {}
    for n, r in enumerate(frame.to_dict("records"), start=2):  # row 1 is the header
        ref = str(r.get("claim_ref") or "").strip()
        if not ref:
            raise KbError(f"row {n}: claim_ref is required")
        qty = _number(r.get("quantity"), n, "quantity")
        if not qty or qty <= 0:
            raise KbError(f"row {n}: quantity must be above 0")
        unit = _number(r.get("unit_price"), n, "unit_price", required=False)
        amount = _number(r.get("amount"), n, "amount", required=False)
        if unit is None and amount is None:
            raise KbError(f"row {n}: unit_price or amount is required")
        if unit is None:
            unit = round(float(amount or 0.0) / qty, 2)
        if amount is None:
            amount = round(unit * qty, 2)
        encounter = str(r.get("encounter_type") or "outpatient").strip().lower()
        if encounter not in ENCOUNTERS:
            raise KbError(f"row {n}: encounter_type must be one of {', '.join(ENCOUNTERS)}")
        ids = {k: str(r[f]).strip() for k, f in (("mrn", "mrn"), ("visit", "visit_ref"), ("doctor", "doctor"),
                                                 ("sex", "sex"), ("age", "age")) if r.get(f) not in (None, "")}
        head = claims.setdefault(ref, {
            "identifiers": ids or None,
            "payer": _payer(r.get("payer"), n), "member_key": member_key(r.get("member_id") or f"claim:{ref}", tenant_id, secret),
            "encounter_type": encounter, "department": r.get("department"), "service_date": _day(r.get("service_date"), n, "service_date"),
            "submitted_on": _day(r.get("submitted_on"), n, "submitted_on", required=False),
            "pa_refs": _list(r.get("pa_refs")), "diagnoses": _list(r.get("diagnoses")), "items": []})
        seq = int(_number(r.get("item_seq"), n, "item_seq", required=False) or len(head["items"]) + 1)
        if any(i["seq"] == seq for i in head["items"]):
            raise KbError(f"row {n}: item {seq} of claim {ref} appears twice")
        decision = None
        if r.get("outcome"):
            outcome = str(r["outcome"]).strip().lower()
            if outcome not in OUTCOMES:
                raise KbError(f"row {n}: outcome must be one of {', '.join(OUTCOMES)}")
            decision = {"outcome": outcome, "approved_amount": _number(r.get("approved_amount"), n, "approved_amount",
                                                                       required=outcome != "denied") or 0.0,
                        "approved_qty": _number(r.get("approved_qty"), n, "approved_qty", required=False),
                        "reason_codes": _list(r.get("reason_codes")), "remark": r.get("remark"),
                        "decided_on": _day(r.get("decided_on"), n, "decided_on"),
                        "received_on": _day(r["received_on"], n, "received_on") if r.get("received_on") else None}
            if decision["received_on"] is not None and decision["received_on"] < decision["decided_on"]:
                raise KbError(f"row {n}: receipt cannot precede the payer's decision")
        details = {k: r[k] for k in ITEM_DETAILS if r.get(k) not in (None, "")}
        sbs_raw = str(r.get("sbs_code") or "").strip()
        head["items"].append({"seq": seq, "service_code": _text(r["service_code"], n, "service_code"),
                              "sbs_code": (hyphenate(sbs_raw) or sbs_raw[:16]) if sbs_raw else None,
                              "service_name": r.get("service_name"), "service_category": r.get("service_category"),
                              "quantity": qty, "unit_price": unit, "amount": amount,
                              "invoice_no": str(r.get("invoice_no") or f"{ref}-{seq}"), "decision": decision,
                              "details": details or None})
    with sessions() as db:
        _guard(db, tenant_id)
        existing = set(db.scalars(select(Claim.claim_ref).where(Claim.tenant_id == tenant_id, Claim.claim_ref.in_(list(claims)))))
        if existing and not replace:
            raise KbError(f"{len(existing)} claim(s) already loaded (e.g. {sorted(existing)[0]}); send replace=true to replace them")
        if existing and scope is not None:
            foreign = db.scalars(select(Claim.claim_ref).where(Claim.tenant_id == tenant_id, Claim.claim_ref.in_(sorted(existing)),
                                                               ~branches.clause(Claim.site_id, scope))).all()
            if foreign:
                raise KbError(f"claim {sorted(foreign)[0]} belongs to another branch; it cannot be replaced from here")
        for old in db.scalars(select(Claim).where(Claim.tenant_id == tenant_id, Claim.claim_ref.in_(sorted(existing)))).all():
            for child in (ClaimDecision.claim_id, ClaimItem.claim_id, ClaimDocument.claim_id):
                db.execute(delete(child.class_).where(child == old.id))
            db.delete(old)
        db.flush()
        for ref, head in claims.items():
            row = Claim(tenant_id=tenant_id, claim_ref=ref, member_key=head["member_key"], payer=head["payer"],
                        encounter_type=head["encounter_type"], department=head["department"], service_date=head["service_date"],
                        submitted_on=head["submitted_on"] or head["service_date"], diagnoses=head["diagnoses"],
                        pa_refs=head["pa_refs"], attachments=[], origin=ORIGIN_UPLOADED, site_id=site_id,
                        identifiers=head["identifiers"])
            db.add(row)
            db.flush()
            for item in head["items"]:
                db.add(ClaimItem(claim_id=row.id, seq=item["seq"], service_code=item["service_code"], sbs_code=item["sbs_code"],
                                 service_name=item["service_name"], service_category=item["service_category"],
                                 quantity=item["quantity"], unit_price=item["unit_price"], amount=item["amount"],
                                 invoice_no=item["invoice_no"], details=item["details"]))
                if item["decision"]:
                    d = item["decision"]
                    db.add(ClaimDecision(claim_id=row.id, round=1, item_seq=item["seq"], outcome=d["outcome"],
                                         approved_qty=d["approved_qty"], approved_amount=d["approved_amount"],
                                         reason_codes=d["reason_codes"], remark=d["remark"], decided_on=d["decided_on"],
                                         received_on=d.get("received_on")))
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="claims_uploaded", object_type="claims", object_id=str(len(claims))))
        db.commit()
    return {"claims": len(claims), "items": sum(len(c["items"]) for c in claims.values()), "replaced": len(existing)}


def ingest_approvals(sessions: sessionmaker[Session], tenant_id: str, user: str, frame: pd.DataFrame, secret: str) -> dict:
    _need(frame, APPROVAL_REQUIRED)
    rows = []
    for n, r in enumerate(frame.to_dict("records"), start=2):
        approved = _number(r.get("approved_qty"), n, "approved_qty")
        rows.append(PriorAuthorization(
            tenant_id=tenant_id, pa_ref=_text(r["pa_ref"], n, "pa_ref"),
            member_key=member_key(_text(r["member_id"], n, "member_id"), tenant_id, secret),
            payer=_payer(r["payer"], n), service_code=_text(r["service_code"], n, "service_code"),
            requested_qty=_number(r.get("requested_qty"), n, "requested_qty", required=False) or approved, approved_qty=approved,
            status=str(r.get("status") or "approved").strip().lower(), decided_on=_day(r["decided_on"], n, "decided_on"),
            valid_until=_day(r["valid_until"], n, "valid_until"), origin=ORIGIN_UPLOADED))
    with sessions() as db:
        _guard(db, tenant_id)
        keys = {(p.pa_ref, p.service_code) for p in rows}
        for ref, code in keys:
            db.execute(delete(PriorAuthorization).where(PriorAuthorization.tenant_id == tenant_id,
                                                        PriorAuthorization.pa_ref == ref, PriorAuthorization.service_code == code))
        db.add_all(rows)
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="approvals_uploaded", object_type="pa_records", object_id=str(len(rows))))
        db.commit()
    return {"approvals": len(rows)}


def ingest_coverage(sessions: sessionmaker[Session], tenant_id: str, user: str, frame: pd.DataFrame, secret: str) -> dict:
    _need(frame, COVERAGE_REQUIRED)
    with sessions() as db:
        _guard(db, tenant_id)
        count = 0
        for n, r in enumerate(frame.to_dict("records"), start=2):
            key, payer = member_key(_text(r["member_id"], n, "member_id"), tenant_id, secret), _payer(r["payer"], n)
            start, end = _date(r["policy_start"], n, "policy_start"), _date(r["policy_end"], n, "policy_end")
            if end < start:
                raise KbError(f"row {n}: policy_end is before policy_start")
            row = db.scalar(select(Member).where(Member.tenant_id == tenant_id, Member.member_key == key, Member.payer == payer))
            if row is None:
                db.add(Member(tenant_id=tenant_id, member_key=key, payer=payer, policy_class=r.get("policy_class"),
                              policy_start=start, policy_end=end, origin=ORIGIN_UPLOADED))
            else:
                row.policy_start, row.policy_end, row.policy_class = start, end, r.get("policy_class") or row.policy_class
            count += 1
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="coverage_uploaded", object_type="members", object_id=str(count)))
        db.commit()
    return {"members": count}


def add_document(sessions: sessionmaker[Session], tenant_id: str, user: str, claim_ref: str, doc_type: str, title: str,
                 text: str, attached: bool) -> dict:
    """A document's text for a claim, split into sections at blank lines (S1, S2, ...)."""
    sections = sections_of(text)
    if not sections:
        raise KbError("the document has no text")
    with sessions() as db:
        _guard(db, tenant_id)
        claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant_id, Claim.claim_ref == claim_ref))
        if claim is None:
            raise NotFound(claim_ref)
        count = db.scalar(select(ClaimDocument.id).where(ClaimDocument.claim_id == claim.id).order_by(ClaimDocument.id.desc()).limit(1))
        ref = f"DOC-{claim_ref}-U{(count or 0) + 1}"
        db.add(ClaimDocument(tenant_id=tenant_id, claim_id=claim.id, doc_ref=ref, doc_type=doc_type, title=title[:300],
                             sections=sections, origin=ORIGIN_UPLOADED))
        if attached:
            claim.attachments = list(claim.attachments or []) + [ref]
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="document_added", object_type="claim", object_id=claim_ref))
        db.commit()
    return {"doc_ref": ref, "sections": len(sections)}
