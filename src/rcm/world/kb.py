"""The knowledge base of a tenant: payer settings, contracts (terms, clauses, price lists), regulations and the claims
world, in the database.

Two writers, never in the same tenant:

* `write_world` puts a synthetic world into a sandbox tenant (everything `origin = synthetic`). It refuses a tenant
  that holds uploaded rows, and replaces only the synthetic rows of an earlier world.
* the upload functions (`set_payer_settings`, `create_contract`, `replace_prices`, `add_clauses`, `add_regulations`)
  write what a tenant's admin supplies (`origin = uploaded`). They refuse a tenant that holds a synthetic world.

Shared regulation text (NPHIES reasons and rules, the national PA framework) has `tenant_id = NULL` and is seeded by
`seed_official`. Reads return plain dicts; what is not on file is reported as missing, never guessed (the agent must
know when a contract or a setting is absent).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime
from typing import Any

import pandas as pd
from sqlalchemy import delete, func, insert, inspect, or_, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.data.archive import check_zip
from rcm.data.claims_parser import normalize_payer
from rcm.db.models import AuditLog, Tenant
from rcm.db.world_models import (
    ORIGIN_SYNTHETIC,
    ORIGIN_UPLOADED,
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    Contract,
    ContractClause,
    ContractPrice,
    Member,
    PayerSetting,
    PriorAuthorization,
    RegulationSection,
)
from rcm.world.contracts import CONTRACT_PREFIX
from rcm.world.official import official_sections
from rcm.world.synthetic import World

TOPICS = ("general", "pricing", "authorization", "emergency", "submission", "resubmission", "disputes", "coverage",
          "followup", "documents")
SETTING_TYPES: dict[str, Callable] = {
    "pa_threshold_sar": float, "filing_window_days": int, "resubmission_window_days": int, "dispute_window_days": int,
    "pa_validity_days": int, "followup_days": int, "emergency_notice_hours": int, "notes": str,
    "resubmission_window_source": str,
}
SETTING_LIMITS = {"pa_threshold_sar": (0, 1_000_000), "notes": (0, 2000), "resubmission_window_source": (0, 2000)}
DAY_LIMITS = (0, 3650)
TERM_KEYS = set(SETTING_TYPES) - {"notes"} | {"exclusions", "required_documents", "pa_categories", "amendment"}
TENANT_TABLES = (PayerSetting, Contract, Member, PriorAuthorization, Claim, ClaimDocument)
REFERENCE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
CLAUSE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,31}$")
MAX_PRICE_ROWS = 100_000
SANDBOX_NAME = "Sandbox (synthetic world)"


class SandboxConflict(Exception):
    """Synthetic and uploaded data never mix in one tenant."""


class KbError(ValueError):
    """An upload that cannot be accepted; the message says why."""


class NotFound(LookupError):
    pass


# ---- tenant state --------------------------------------------------------------------------------------------------
def _present(db: Session, model) -> bool:
    """Whether this database holds the table: a single-service database holds only its own (RCM_SCHEMA_SCOPE)."""
    return inspect(db.get_bind()).has_table(model.__tablename__)


def origins(db: Session, tenant_id: str) -> set[str]:
    found: set[str] = set()
    for model in TENANT_TABLES:
        if _present(db, model):
            found |= set(db.scalars(select(model.origin).where(model.tenant_id == tenant_id).distinct()))
    found |= set(db.scalars(select(RegulationSection.origin).where(RegulationSection.tenant_id == tenant_id).distinct()))
    return found


def is_sandbox(db: Session, tenant_id: str) -> bool:
    return ORIGIN_SYNTHETIC in origins(db, tenant_id)


def _guard_upload(db: Session, tenant_id: str) -> None:
    if is_sandbox(db, tenant_id):
        raise SandboxConflict("this tenant holds a synthetic world; upload real data to a real tenant")


def _audit(db: Session, tenant_id: str, user: str, action: str, object_type: str, object_id: str) -> None:
    db.add(AuditLog(tenant_id=tenant_id, user_id=user, action=action, object_type=object_type, object_id=object_id[:64]))


# ---- the synthetic world -------------------------------------------------------------------------------------------
def clear_synthetic(db: Session, tenant_id: str) -> None:
    claim_ids = select(Claim.id).where(Claim.tenant_id == tenant_id, Claim.origin == ORIGIN_SYNTHETIC)
    contract_ids = select(Contract.id).where(Contract.tenant_id == tenant_id, Contract.origin == ORIGIN_SYNTHETIC)
    child: Any
    for child in (ClaimDocument, ClaimDecision, ClaimItem):
        db.execute(delete(child).where(child.claim_id.in_(claim_ids)))
    for child in (ContractPrice, ContractClause):
        db.execute(delete(child).where(child.contract_id.in_(contract_ids)))
    for child in (Claim, Contract, PriorAuthorization, Member, PayerSetting):
        db.execute(delete(child).where(child.tenant_id == tenant_id, child.origin == ORIGIN_SYNTHETIC))


def write_world(sessions: sessionmaker[Session], world: World, tenant_id: str, user: str = "world-builder") -> dict:
    """Write the visible part of the world (no answer key, no document facts) into a sandbox tenant."""
    syn, wid = ORIGIN_SYNTHETIC, world.world_id
    with sessions() as db:
        if ORIGIN_UPLOADED in origins(db, tenant_id):
            raise SandboxConflict(f"tenant {tenant_id!r} holds uploaded data; a synthetic world goes to a sandbox tenant")
        if db.get(Tenant, tenant_id) is None:
            db.add(Tenant(id=tenant_id, name=SANDBOX_NAME))
        clear_synthetic(db, tenant_id)
        settings = [{"tenant_id": tenant_id, "payer": p, "origin": syn, "updated_by": user,
                     "settings": {k: world.contracts[p].terms[k] for k in
                                  ("pa_threshold_sar", "filing_window_days", "resubmission_window_days", "dispute_window_days")}}
                    for p in world.settings_on_file]
        _bulk(db, PayerSetting, settings)
        on_file = [world.contracts[p] for p in world.contracts_on_file]
        _bulk(db, Contract, [{"tenant_id": tenant_id, "payer": c.payer, "reference": c.reference, "title": c.title,
                              "effective_from": c.effective_from, "effective_to": c.effective_to, "terms": c.terms,
                              "origin": syn, "world_id": wid, "source_name": "synthetic world", "created_by": user}
                             for c in on_file])
        ids = _ids(db, Contract, Contract.reference, tenant_id, [c.reference for c in on_file])
        _bulk(db, ContractPrice, [{"contract_id": ids[c.reference], "service_code": r.service_code, "service_name": r.service_name,
                                   "price": r.price, "effective_from": r.effective_from, "effective_to": r.effective_to}
                                  for c in on_file for r in c.prices])
        _bulk(db, ContractClause, [{"contract_id": ids[c.reference], "ref": x.ref, "topic": x.topic, "title": x.title,
                                    "text_en": x.text_en, "text_ar": x.text_ar, "meaning": x.meaning}
                                   for c in on_file for x in c.clauses])
        _bulk(db, Member, [{"tenant_id": tenant_id, "member_key": m.member_key, "payer": m.payer, "policy_class": m.policy_class,
                            "policy_start": m.policy_start, "policy_end": m.policy_end, "origin": syn, "world_id": wid}
                           for m in world.members])
        hidden = {tuple(h) for h in world.hidden_pas}  # approvals only the payer holds (hard mode)
        _bulk(db, PriorAuthorization, [{"tenant_id": tenant_id, "pa_ref": p.pa_ref, "member_key": p.member_key, "payer": p.payer,
                                        "service_code": p.service_code, "requested_qty": p.requested_qty,
                                        "approved_qty": p.approved_qty, "status": p.status, "decided_on": p.decided_on,
                                        "valid_until": p.valid_until, "origin": syn, "world_id": wid} for p in world.pas
                                       if (p.pa_ref, p.service_code) not in hidden])
        _bulk(db, Claim, [{"tenant_id": tenant_id, "claim_ref": c.claim_ref, "related_ref": None, "member_key": c.member_key,
                           "payer": c.payer, "encounter_type": c.encounter_type, "department": c.department,
                           "service_date": c.service_date, "submitted_on": c.submitted_on, "diagnoses": c.diagnoses,
                           "pa_refs": c.pa_refs, "attachments": c.attachments, "origin": syn, "world_id": wid}
                          for c in world.claims])
        claim_ids = _ids(db, Claim, Claim.claim_ref, tenant_id, [c.claim_ref for c in world.claims])
        _bulk(db, ClaimItem, [{"claim_id": claim_ids[c.claim_ref], "seq": i.seq, "service_code": i.service_code,
                               "service_name": i.service_name, "service_category": i.service_category, "quantity": i.quantity,
                               "unit_price": i.unit_price, "amount": i.amount, "invoice_no": i.invoice_no}
                              for c in world.claims for i in c.items])
        _bulk(db, ClaimDecision, [{"claim_id": claim_ids[c.claim_ref], "round": d.round, "item_seq": d.item_seq,
                                   "outcome": d.outcome, "approved_qty": d.approved_qty, "approved_amount": d.approved_amount,
                                   "reason_codes": d.reason_codes, "remark": d.remark, "info_request": d.info_request,
                                   "decided_on": d.decided_on} for c in world.claims for d in c.decisions])
        _bulk(db, ClaimDocument, [{"tenant_id": tenant_id, "claim_id": claim_ids[c.claim_ref], "doc_ref": d.doc_ref,
                                   "doc_type": d.doc_type, "title": d.title, "sections": d.sections, "origin": syn}
                                  for c in world.claims for d in c.documents])
        _audit(db, tenant_id, user, "world_written", "world", wid)
        db.commit()
    return {"tenant_id": tenant_id, "world_id": wid, "contracts": len(on_file), "payer_settings": len(settings),
            "claims": len(world.claims), "members": len(world.members), "approvals": len(world.pas)}


def _bulk(db: Session, model, rows: list[dict], chunk: int = 5000) -> None:
    for start in range(0, len(rows), chunk):
        db.execute(insert(model), rows[start:start + chunk])


def _ids(db: Session, model, column, tenant_id: str, keys: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for start in range(0, len(keys), 900):  # SQLite caps bound parameters
        part = keys[start:start + 900]
        out.update(dict(db.execute(select(column, model.id).where(model.tenant_id == tenant_id, column.in_(part))).all()))
    return out


# ---- shared regulations -------------------------------------------------------------------------------------------
def seed_official(sessions: sessionmaker[Session]) -> int:
    """Insert or refresh the shared sections (tenant NULL). Returns how many rows changed."""
    changed = 0
    with sessions() as db:
        existing = {(r.source, r.ref): r for r in db.scalars(select(RegulationSection).where(RegulationSection.tenant_id.is_(None)))}
        for s in official_sections():
            row = existing.get((s["source"], s["ref"]))
            if row is None:
                db.add(RegulationSection(tenant_id=None, **s))
                changed += 1
            elif (row.title, row.text, row.text_ar, row.url, row.origin) != (s["title"], s["text"], s["text_ar"], s["url"], s["origin"]):
                row.title, row.text, row.text_ar, row.url, row.origin = s["title"], s["text"], s["text_ar"], s["url"], s["origin"]
                changed += 1
        db.commit()
    return changed


# ---- uploads -----------------------------------------------------------------------------------------------------
def _settings(raw: dict) -> dict:
    out: dict = {}
    for key, value in raw.items():
        if key not in SETTING_TYPES:
            raise KbError(f"unknown setting {key!r}; known: {', '.join(sorted(SETTING_TYPES))}")
        if value is None:
            continue
        try:
            value = SETTING_TYPES[key](value)
        except (TypeError, ValueError) as exc:
            raise KbError(f"{key} must be a {SETTING_TYPES[key].__name__}") from exc
        low, high = SETTING_LIMITS.get(key, DAY_LIMITS)
        size = len(value) if isinstance(value, str) else value
        if not low <= size <= high:
            raise KbError(f"{key} is out of range ({low} to {high})")
        out[key] = value
    return out


def canonical_payer(name: str) -> str:
    payer = normalize_payer(name)
    if not payer:
        raise KbError("payer is required")
    return payer


def set_payer_settings(db: Session, tenant_id: str, user: str, payer: str, settings: dict) -> dict:
    _guard_upload(db, tenant_id)
    payer, values = canonical_payer(payer), _settings(settings)
    row = db.scalar(select(PayerSetting).where(PayerSetting.tenant_id == tenant_id, PayerSetting.payer == payer))
    if row is None:
        row = PayerSetting(tenant_id=tenant_id, payer=payer, settings=values, origin=ORIGIN_UPLOADED, updated_by=user)
        db.add(row)
    else:
        row.settings, row.updated_by, row.updated_at = values, user, datetime.now(UTC)
    _audit(db, tenant_id, user, "kb_payer_settings", "kb_payer", payer)
    db.commit()
    return payer_settings(db, tenant_id, payer)


def _terms(raw: dict) -> dict:
    unknown = sorted(set(raw) - TERM_KEYS)
    if unknown:
        raise KbError(f"unknown contract term(s): {', '.join(unknown)}")
    terms = _settings({k: v for k, v in raw.items() if k in SETTING_TYPES})
    for key in ("exclusions", "pa_categories"):
        if key in raw:
            if not isinstance(raw[key], list) or not all(isinstance(x, str) and x.strip() for x in raw[key]):
                raise KbError(f"{key} must be a list of codes")
            terms[key] = [x.strip() for x in raw[key]]
    if "required_documents" in raw:
        docs = raw["required_documents"]
        if not isinstance(docs, dict) or not all(isinstance(v, list) for v in docs.values()):
            raise KbError("required_documents must map a service group to a list of document types")
        terms["required_documents"] = docs
    if "amendment" in raw:
        terms["amendment"] = raw["amendment"]
    return terms


def _clause_rows(contract_id: int, clauses: Iterable[dict]) -> list[dict]:
    rows, seen = [], set()
    for c in clauses:
        ref = str(c.get("ref") or "").strip()
        if not CLAUSE_REF.match(ref):
            raise KbError(f"clause reference {ref!r} is not valid (letters, digits, dots, dashes)")
        if ref in seen:
            raise KbError(f"clause {ref} appears twice")
        seen.add(ref)
        topic = c.get("topic") or guess_topic(f"{c.get('title', '')} {c.get('text_en', '')} {c.get('text_ar', '')}")
        if topic not in TOPICS:
            raise KbError(f"unknown clause topic {topic!r}")
        text = (c.get("text_en") or "").strip()
        text_ar = (c.get("text_ar") or "").strip() or None
        if not text and not text_ar:
            raise KbError(f"clause {ref} has no text")
        rows.append({"contract_id": contract_id, "ref": ref, "topic": topic, "title": str(c.get("title") or ref)[:300],
                     "text_en": text or text_ar, "text_ar": text_ar, "meaning": c.get("meaning") or {}})
    return rows


def _contract(db: Session, tenant_id: str, reference: str) -> Contract:
    row = db.scalar(select(Contract).where(Contract.tenant_id == tenant_id, Contract.reference == reference))
    if row is None:
        raise NotFound(reference)
    return row


def create_contract(db: Session, tenant_id: str, user: str, payload: dict) -> dict:
    """payload: payer, reference, title, effective_from, effective_to?, terms?, clauses?, prices?"""
    _guard_upload(db, tenant_id)
    reference = str(payload.get("reference") or "").strip()
    if not REFERENCE.match(reference):
        raise KbError("reference: 1-100 letters, digits, '.', '_' or '-'")
    if reference.upper().startswith(CONTRACT_PREFIX):
        raise KbError(f"references starting with {CONTRACT_PREFIX} are reserved for synthetic contracts")
    if db.scalar(select(Contract.id).where(Contract.tenant_id == tenant_id, Contract.reference == reference)):
        raise KbError(f"contract {reference} already exists")
    start, end = payload.get("effective_from"), payload.get("effective_to")
    if not isinstance(start, date) or (end is not None and (not isinstance(end, date) or end < start)):
        raise KbError("effective_from must be a date and effective_to (if any) not before it")
    row = Contract(tenant_id=tenant_id, payer=canonical_payer(payload.get("payer", "")), reference=reference,
                   title=str(payload.get("title") or reference)[:300], effective_from=start, effective_to=end,
                   terms=_terms(payload.get("terms") or {}), origin=ORIGIN_UPLOADED,
                   source_name=(payload.get("source_name") or None), created_by=user)
    db.add(row)
    db.flush()
    _bulk(db, ContractClause, _clause_rows(row.id, payload.get("clauses") or []))
    prices = payload.get("prices") or []
    if prices:
        _bulk(db, ContractPrice, _price_rows(row, prices))
    _audit(db, tenant_id, user, "kb_contract_created", "kb_contract", reference)
    db.commit()
    return get_contract(db, tenant_id, reference)


def _price_rows(contract: Contract, rows: Iterable[dict]) -> list[dict]:
    out, seen = [], set()
    for n, r in enumerate(rows, start=1):
        code = str(r.get("service_code") or "").strip()
        if not code or len(code) > 64:
            raise KbError(f"row {n}: service_code is required (at most 64 characters)")
        try:
            price = float(r.get("price"))  # type: ignore[arg-type]  # None raises TypeError, reported below
        except (TypeError, ValueError) as exc:
            raise KbError(f"row {n}: price must be a number") from exc
        if not price > 0:
            raise KbError(f"row {n}: price must be above 0")
        start = _as_date(r.get("effective_from")) or contract.effective_from
        end = _as_date(r.get("effective_to"))
        if end is not None and end < start:
            raise KbError(f"row {n}: effective_to is before effective_from")
        if (code, start) in seen:
            raise KbError(f"row {n}: {code} from {start.isoformat()} appears twice")
        seen.add((code, start))
        name = r.get("service_name")
        out.append({"contract_id": contract.id, "service_code": code, "price": round(price, 2),
                    "service_name": str(name)[:300] if name not in (None, "") and not pd.isna(name) else None,
                    "effective_from": start, "effective_to": end})
    if len(out) > MAX_PRICE_ROWS:
        raise KbError(f"at most {MAX_PRICE_ROWS} price rows per upload")
    return out


def _as_date(value) -> date | None:
    """ISO dates only (YYYY-MM-DD, optionally with a time): day/month order is never guessed."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if value is None or (isinstance(value, float) and value != value) or not str(value).strip():
        return None
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError as exc:
        raise KbError(f"not an ISO date (YYYY-MM-DD): {value!r}") from exc


def read_price_table(content: bytes, filename: str) -> list[dict]:
    """A price list from Excel or CSV: columns service_code, price, optional service_name, effective_from, effective_to."""
    name = (filename or "").lower()
    try:
        if name.endswith(".xlsx"):
            check_zip(content)
            frame = pd.read_excel(io.BytesIO(content), dtype=str)
        elif name.endswith(".csv"):
            text = content.decode("utf-8-sig")
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t") if text.strip() else csv.excel
            frame = pd.read_csv(io.StringIO(text), dtype=str, sep=dialect.delimiter)
        else:
            raise KbError("only .xlsx and .csv price lists are supported")
    except KbError:
        raise
    except Exception as exc:
        raise KbError("the file could not be read as a price list") from exc
    frame.columns = [str(c).strip().lower().replace(" ", "_") for c in frame.columns]
    missing = [c for c in ("service_code", "price") if c not in frame.columns]
    if missing:
        raise KbError(f"missing column(s): {', '.join(missing)}")
    keep = [c for c in ("service_code", "service_name", "price", "effective_from", "effective_to") if c in frame.columns]
    return frame[keep].where(frame[keep].notna(), None).to_dict("records")


def replace_prices(db: Session, tenant_id: str, user: str, reference: str, rows: list[dict], mode: str = "replace") -> dict:
    _guard_upload(db, tenant_id)
    contract = _contract(db, tenant_id, reference)
    new_rows = _price_rows(contract, rows)
    if mode == "replace":
        db.execute(delete(ContractPrice).where(ContractPrice.contract_id == contract.id))
    elif mode == "append":
        existing = set(db.execute(select(ContractPrice.service_code, ContractPrice.effective_from)
                                  .where(ContractPrice.contract_id == contract.id)).all())
        clash = sorted({r["service_code"] for r in new_rows if (r["service_code"], r["effective_from"]) in existing})
        if clash:
            raise KbError(f"already on file for the same start date: {', '.join(clash[:10])}; use mode=replace")
    else:
        raise KbError("mode must be replace or append")
    _bulk(db, ContractPrice, new_rows)
    _audit(db, tenant_id, user, f"kb_prices_{mode}", "kb_contract", reference)
    db.commit()
    return {"reference": reference, "rows": len(new_rows), "mode": mode,
            "total_rows": db.scalar(select(func.count()).select_from(ContractPrice).where(ContractPrice.contract_id == contract.id))}


def add_clauses(db: Session, tenant_id: str, user: str, reference: str, clauses: list[dict], replace: bool = False) -> dict:
    _guard_upload(db, tenant_id)
    contract = _contract(db, tenant_id, reference)
    rows = _clause_rows(contract.id, clauses)
    if replace:
        db.execute(delete(ContractClause).where(ContractClause.contract_id == contract.id))
    else:
        existing = set(db.scalars(select(ContractClause.ref).where(ContractClause.contract_id == contract.id)))
        clash = sorted(existing & {r["ref"] for r in rows})
        if clash:
            raise KbError(f"clause(s) already on file: {', '.join(clash)}; send replace=true to replace all clauses")
    _bulk(db, ContractClause, rows)
    _audit(db, tenant_id, user, "kb_clauses", "kb_contract", reference)
    db.commit()
    return get_contract(db, tenant_id, reference)


def delete_contract(db: Session, tenant_id: str, user: str, reference: str) -> None:
    _guard_upload(db, tenant_id)
    contract = _contract(db, tenant_id, reference)
    db.execute(delete(ContractPrice).where(ContractPrice.contract_id == contract.id))
    db.execute(delete(ContractClause).where(ContractClause.contract_id == contract.id))
    db.delete(contract)
    _audit(db, tenant_id, user, "kb_contract_deleted", "kb_contract", reference)
    db.commit()


def add_regulations(db: Session, tenant_id: str, user: str, sections: list[dict]) -> dict:
    """A tenant's own regulation text (a payer circular, a CHI letter). Shared sources cannot be overwritten."""
    _guard_upload(db, tenant_id)
    shared = {s["source"] for s in official_sections()}
    added = 0
    for s in sections:
        source, ref = str(s.get("source") or "").strip().upper(), str(s.get("ref") or "").strip()
        if not source or not ref or len(source) > 64 or len(ref) > 64:
            raise KbError("each section needs a source and a ref (at most 64 characters each)")
        if source in shared:
            raise KbError(f"{source} is shared regulation text; use another source name")
        if not (s.get("text") or "").strip():
            raise KbError(f"{source}#{ref} has no text")
        row = db.scalar(select(RegulationSection).where(RegulationSection.tenant_id == tenant_id,
                                                        RegulationSection.source == source, RegulationSection.ref == ref))
        values = {"title": str(s.get("title") or ref)[:300], "text": s["text"].strip(),
                  "text_ar": (s.get("text_ar") or "").strip() or None, "url": (s.get("url") or None)}
        if row is None:
            db.add(RegulationSection(tenant_id=tenant_id, source=source, ref=ref, origin=ORIGIN_UPLOADED, **values))
        else:
            for k, v in values.items():
                setattr(row, k, v)
        added += 1
    _audit(db, tenant_id, user, "kb_regulations", "kb_regulation", str(added))
    db.commit()
    return {"sections": added}


# ---- splitting pasted contract text into clauses ------------------------------------------------------------------
_NUMBERED = re.compile(r"^\s*(?:(?:clause|article|section|البند|المادة)\s*)?\(?(\d{1,2}(?:\.\d{1,3}){0,3})\)?[.):\-]?\s+(\S.*)$", re.I)
_TOPIC_WORDS = (  # English words, and Arabic stems after `plain_arabic` (no diacritics, one alef, ي for ى, ه for ة)
    ("emergency", r"emergenc|طوار|طارئ|طاري"),
    ("resubmission", r"resubmi|re-submi|reconsider|appeal|اعاده تقديم|اعاده رفع|اعتراض|تظلم"),
    ("disputes", r"dispute|arbitrat|خلاف|نزاع|تحكيم"),
    ("authorization", r"authori[sz]|approval|موافق"),
    ("pricing", r"price|tariff|\bfee|discount|سعر|اسعار|تسعير|خصم"),
    ("submission", r"submi|claims? shall|مطالب|تقديم|رفع"),
    ("followup", r"follow[- ]?up|متابع"),
    ("documents", r"document|attach|report|مستند|مرفق|تقرير"),
    ("coverage", r"cover|exclu|benefit|تغطي|مغطا|مغطي|ستثن|منافع|منفع"),
)
_DIACRITICS = re.compile(r"[\u064b-\u0652\u0640]")
_LETTERS = str.maketrans("أإآىة", "اااي" + "ه")  # alef forms -> ا, ى -> ي, ة -> ه


def plain_arabic(text: str) -> str:
    return _DIACRITICS.sub("", text or "").translate(_LETTERS)


def guess_topic(text: str) -> str:
    plain = plain_arabic(text)
    for topic, pattern in _TOPIC_WORDS:
        if re.search(pattern, plain, re.I):
            return topic
    return "general"


def split_clauses(text: str) -> list[dict]:
    """Numbered clauses ("5.1 ...", "البند 5 ...") from pasted contract text, with a guessed topic. A proposal: the
    admin reviews it before saving."""
    clauses: list[dict] = []
    current: dict | None = None
    for line in (text or "").splitlines():
        match = _NUMBERED.match(line)
        if match:
            if current:
                clauses.append(current)
            head = match.group(2).strip()
            title, _, rest = head.partition(". ") if len(head) > 80 else (head, "", "")
            current = {"ref": match.group(1), "title": title[:300], "lines": [rest] if rest else []}
        elif current is not None and line.strip():
            current["lines"].append(line.strip())
    if current:
        clauses.append(current)
    out, seen = [], set()
    for c in clauses:
        if c["ref"] in seen:
            continue
        seen.add(c["ref"])
        body = " ".join(c.pop("lines")).strip() or c["title"]
        arabic = bool(re.search(r"[؀-ۿ]", body))
        out.append({**c, "text_en": None if arabic else body, "text_ar": body if arabic else None,
                    "topic": guess_topic(f"{c['title']} {body}")})
    return out


# ---- reads ----------------------------------------------------------------------------------------------------------
def payer_settings(db: Session, tenant_id: str, payer: str | None = None):
    query = select(PayerSetting).where(PayerSetting.tenant_id == tenant_id)
    if payer is not None:
        row = db.scalar(query.where(PayerSetting.payer == canonical_payer(payer)))
        return None if row is None else _setting_dict(row)
    return [_setting_dict(r) for r in db.scalars(query.order_by(PayerSetting.payer))]


def pa_thresholds(sessions: sessionmaker[Session], tenant_id: str) -> dict[str, float]:
    """{payer: prior-authorization threshold SAR} the admin set for the tenant (payers without one are left out)."""
    with sessions() as db:
        rows = db.scalars(select(PayerSetting).where(PayerSetting.tenant_id == tenant_id)).all()
        return {r.payer: float(r.settings["pa_threshold_sar"]) for r in rows
                if (r.settings or {}).get("pa_threshold_sar") is not None}


def _setting_dict(row: PayerSetting) -> dict:
    return {"payer": row.payer, "settings": row.settings, "origin": row.origin, "updated_by": row.updated_by,
            "updated_at": row.updated_at}


def list_contracts(db: Session, tenant_id: str) -> list[dict]:
    counts = dict(db.execute(select(ContractPrice.contract_id, func.count()).join(Contract, Contract.id == ContractPrice.contract_id)
                             .where(Contract.tenant_id == tenant_id).group_by(ContractPrice.contract_id)).all())
    clauses = dict(db.execute(select(ContractClause.contract_id, func.count()).join(Contract, Contract.id == ContractClause.contract_id)
                              .where(Contract.tenant_id == tenant_id).group_by(ContractClause.contract_id)).all())
    rows = db.scalars(select(Contract).where(Contract.tenant_id == tenant_id).order_by(Contract.payer, Contract.effective_from))
    return [{**_contract_head(c), "price_rows": counts.get(c.id, 0), "clauses": clauses.get(c.id, 0)} for c in rows]


def _contract_head(c: Contract) -> dict:
    return {"reference": c.reference, "payer": c.payer, "title": c.title, "effective_from": c.effective_from,
            "effective_to": c.effective_to, "origin": c.origin, "source_name": c.source_name, "created_by": c.created_by,
            "created_at": c.created_at}


def get_contract(db: Session, tenant_id: str, reference: str, price_limit: int = 50) -> dict:
    c = _contract(db, tenant_id, reference)
    clauses = db.scalars(select(ContractClause).where(ContractClause.contract_id == c.id).order_by(ContractClause.id))
    prices = db.scalars(select(ContractPrice).where(ContractPrice.contract_id == c.id)
                        .order_by(ContractPrice.service_code, ContractPrice.effective_from).limit(price_limit))
    total = db.scalar(select(func.count()).select_from(ContractPrice).where(ContractPrice.contract_id == c.id))
    return {**_contract_head(c), "terms": c.terms,
            "clauses": [{"ref": x.ref, "topic": x.topic, "title": x.title, "text_en": x.text_en, "text_ar": x.text_ar,
                         "meaning": x.meaning} for x in clauses],
            "prices": [{"service_code": p.service_code, "service_name": p.service_name, "price": p.price,
                        "effective_from": p.effective_from, "effective_to": p.effective_to} for p in prices],
            "price_rows": total}


def contract_for(db: Session, tenant_id: str, payer: str, on: date) -> Contract | None:
    """The tenant's contract with the payer in force on the date, or None (nothing on file)."""
    return db.scalar(select(Contract).where(
        Contract.tenant_id == tenant_id, Contract.payer == canonical_payer(payer), Contract.effective_from <= on,
        or_(Contract.effective_to.is_(None), Contract.effective_to >= on)).order_by(Contract.effective_from.desc()).limit(1))


def contract_price(db: Session, tenant_id: str, payer: str, service_code: str, on: date) -> dict | None:
    contract = contract_for(db, tenant_id, payer, on)
    if contract is None:
        return None
    row = db.scalar(select(ContractPrice).where(
        ContractPrice.contract_id == contract.id, ContractPrice.service_code == service_code,
        ContractPrice.effective_from <= on, or_(ContractPrice.effective_to.is_(None), ContractPrice.effective_to >= on))
        .order_by(ContractPrice.effective_from.desc()).limit(1))
    if row is None:
        return None
    return {"reference": contract.reference, "service_code": row.service_code, "service_name": row.service_name,
            "price": row.price, "effective_from": row.effective_from, "effective_to": row.effective_to}


def list_regulations(db: Session, tenant_id: str, source: str | None = None, q: str | None = None, limit: int = 100) -> list[dict]:
    query = select(RegulationSection).where(or_(RegulationSection.tenant_id.is_(None), RegulationSection.tenant_id == tenant_id))
    if source:
        query = query.where(RegulationSection.source == source.upper())
    if q:
        like = f"%{q.strip()}%"
        query = query.where(or_(RegulationSection.title.ilike(like), RegulationSection.text.ilike(like),
                                RegulationSection.text_ar.ilike(like), RegulationSection.ref.ilike(like)))
    rows = db.scalars(query.order_by(RegulationSection.source, RegulationSection.ref).limit(limit))
    return [{"source": r.source, "ref": r.ref, "title": r.title, "text": r.text, "text_ar": r.text_ar, "url": r.url,
             "origin": r.origin, "shared": r.tenant_id is None} for r in rows]


def summary(db: Session, tenant_id: str) -> dict:
    """What the tenant has on file, and the payers it deals with that have no contract or settings yet."""
    contracts = list_contracts(db, tenant_id)
    settings = payer_settings(db, tenant_id)
    claims = _present(db, Claim)  # a prior-authorization database holds no claims
    claim_payers = set(db.scalars(select(Claim.payer).where(Claim.tenant_id == tenant_id).distinct())) if claims else set()
    with_contract = {c["payer"] for c in contracts}
    with_settings = {s["payer"] for s in settings}
    shared = db.scalar(select(func.count()).select_from(RegulationSection).where(RegulationSection.tenant_id.is_(None)))
    own = db.scalar(select(func.count()).select_from(RegulationSection).where(RegulationSection.tenant_id == tenant_id))
    return {
        "sandbox": is_sandbox(db, tenant_id),
        "contracts": len(contracts), "payers_with_contract": sorted(with_contract),
        "payers_with_settings": sorted(with_settings),
        "regulation_sections": {"shared": shared, "tenant": own},
        "claims": db.scalar(select(func.count()).select_from(Claim).where(Claim.tenant_id == tenant_id)) if claims else 0,
        "gaps": {"payers_without_contract": sorted(claim_payers - with_contract),
                 "payers_without_settings": sorted(claim_payers - with_settings)},
    }
