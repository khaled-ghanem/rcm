"""What the rejections team needs from other departments, as at most three packets (docs/recovery_change_plan.md,
C6 / C39), each saying how much money it unlocks:

1. **approvals desk**: the lines denied for a missing approval (BE-1-4 / BE-1-5 / AD-2-6) with no approval on file, per
   payer and dates (+-2 days: approvals issued after midnight); either the payer's approval export for that window is
   uploaded (the usual approvals upload), or the **fill sheet**: those lines only, an empty approval-number column the
   approvals clerk fills, uploaded back here;
2. **prices**: the lines denied for the contract price (BE-1-3) with no price on file, per payer, listing only the denied
   service codes: their agreed prices are typed on screen (a contract is confidential; nobody needs to send all of it);
3. **medical records**: the clinical papers the claims physician's lines wait for, as a pull list by the hospital's own
   record number (MRN): which paper of which visit.

The other departments never open Teriaq: the specialist sends the sheet or the list and loads the answer.
"""

from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.batch.excel import sanitize_cell
from rcm.claims import mapping
from rcm.claims.ingest import read_table
from rcm.db.models import AuditLog
from rcm.db.world_models import (
    ORIGIN_UPLOADED,
    Claim,
    ClaimItem,
    Contract,
    ContractPrice,
    PriorAuthorization,
)
from rcm.world.kb import KbError, _guard_upload

APPROVAL_CODES = ("BE-1-4", "BE-1-5", "AD-2-6")
WINDOW_DAYS = 2
FILL_COLUMNS = ("claim_ref", "item_seq", "mrn", "service_date", "service_code", "service_name", "payer", "pa_ref",
                "approval_date", "valid_until", "approved_qty")
PULL_COLUMNS = ("mrn", "claim_ref", "item_seq", "visit_date", "visit", "department", "service", "paper_en", "paper_ar",
                "deadline")


def _open(line: dict[str, Any]) -> bool:
    return not line.get("state")


def approval_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [x for x in lines if _open(x) and x["code"] in APPROVAL_CODES and x["bucket"] == "document"
            and (x.get("request") or {}).get("doc_type") == "prior_auth_response"]


def price_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [x for x in lines if _open(x) and x["bucket"] == "document" and (x.get("request") or {}).get("doc_type") == "contract"]


def record_lines(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [x for x in lines if _open(x) and x["queue"] == "physician" and x["bucket"] == "document"
            and not (x.get("resolution") or {}).get("sufficient")]


def _money(rows: list[dict[str, Any]]) -> dict[str, float]:
    return {"lines": len(rows), "at_stake": round(sum(x["at_stake"] for x in rows), 2),
            "expected": round(sum(x.get("expected", 0.0) for x in rows), 2)}


def packets(lines: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The packets with any line, largest money first."""
    out = []
    approvals = approval_lines(lines)
    if approvals:
        by_payer: dict[str, list[dict]] = defaultdict(list)
        for x in approvals:
            by_payer[x["payer"]].append(x)
        out.append({"kind": "approvals", **_money(approvals), "payers": [
            {"payer": p, "payer_ar": rows[0].get("payer_ar"), **_money(rows),
             "from": min(r["service_date"] for r in rows) - timedelta(days=WINDOW_DAYS),
             "to": max(r["service_date"] for r in rows) + timedelta(days=WINDOW_DAYS)}
            for p, rows in sorted(by_payer.items(), key=lambda kv: -sum(r["at_stake"] for r in kv[1]))]})
    prices = price_lines(lines)
    if prices:
        by_payer = defaultdict(list)
        for x in prices:
            by_payer[x["payer"]].append(x)
        payers = []
        for p, rows in sorted(by_payer.items(), key=lambda kv: -sum(r["at_stake"] for r in kv[1])):
            services: dict[str, dict] = {}
            for r in rows:
                s = services.setdefault(r["service_code"], {"service_code": r["service_code"], "service_name": r["service_name"],
                                                            "lines": 0, "at_stake": 0.0, "claims": set()})
                s["lines"] += 1
                s["at_stake"] = round(s["at_stake"] + r["at_stake"], 2)
                s["claims"].add(r["claim_ref"])
            payers.append({"payer": p, "payer_ar": rows[0].get("payer_ar"), **_money(rows),
                           "services": [{**{k: v for k, v in s.items() if k != "claims"}, "claims": len(s["claims"])}
                                        for s in sorted(services.values(), key=lambda s: -s["at_stake"])]})
        out.append({"kind": "prices", **_money(prices), "payers": payers})
    records = record_lines(lines)
    if records:
        out.append({"kind": "records", **_money(records),
                    "departments": sorted({x.get("department") or "" for x in records} - {""})})
    return sorted(out, key=lambda p: -p["at_stake"])


def _identifiers(db: Session, tenant: str, refs: list[str]) -> dict[str, dict]:
    """The hospital's own numbers (MRN, visit) of these claims, decrypted for the hospital's own sheets."""
    rows = db.execute(select(Claim.claim_ref, Claim.identifiers, Claim.department).where(
        Claim.tenant_id == tenant, Claim.claim_ref.in_(refs))).all()
    return {ref: {**(ids or {}), "department": dept} for ref, ids, dept in rows}


def _book(frame: pd.DataFrame, sheet: str) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        frame.map(sanitize_cell).to_excel(writer, index=False, sheet_name=sheet)
    return buffer.getvalue()


def fill_sheet(sessions: sessionmaker[Session], tenant: str, lines: list[dict[str, Any]], payer: str | None = None) -> bytes:
    """The approvals desk's sheet: the lines that need an approval number, the number columns left empty."""
    rows = [x for x in approval_lines(lines) if payer is None or x["payer"] == payer]
    with sessions() as db:
        ids = _identifiers(db, tenant, [x["claim_ref"] for x in rows])
    frame = pd.DataFrame([{
        "claim_ref": x["claim_ref"], "item_seq": x["item_seq"], "mrn": ids.get(x["claim_ref"], {}).get("mrn", ""),
        "service_date": x["service_date"].isoformat(), "service_code": x["service_code"], "service_name": x["service_name"],
        "payer": x["payer"], "pa_ref": "", "approval_date": "", "valid_until": "", "approved_qty": ""} for x in rows],
        columns=list(FILL_COLUMNS))
    return _book(frame, "approvals")


def pull_list(sessions: sessionmaker[Session], tenant: str, lines: list[dict[str, Any]]) -> bytes:
    """The medical records office's list: per record number, which paper of which visit, most urgent first."""
    rows = record_lines(lines)
    with sessions() as db:
        ids = _identifiers(db, tenant, [x["claim_ref"] for x in rows])
    out = []
    for x in rows:
        req = x.get("request") or {}
        known = ids.get(x["claim_ref"], {})
        out.append({"mrn": known.get("mrn", ""), "claim_ref": x["claim_ref"], "item_seq": x["item_seq"],
                    "visit_date": x["service_date"].isoformat(), "visit": known.get("visit", ""),
                    "department": known.get("department") or "", "service": f"{x['service_code']} {x['service_name']}".strip(),
                    "paper_en": req.get("label_en", ""), "paper_ar": req.get("label_ar", ""),
                    "deadline": x["deadline"].isoformat() if x.get("deadline") else ""})
    frame = pd.DataFrame(sorted(out, key=lambda r: (r["mrn"] or "~", r["visit_date"])), columns=list(PULL_COLUMNS))
    return _book(frame, "pull list")


def load_fill_sheet(sessions: sessionmaker[Session], tenant: str, user: str, content: bytes, filename: str,
                    lines: list[dict[str, Any]]) -> dict[str, int]:
    """The approvals desk's answer: each filled approval number becomes an approval of that line's member, payer and
    service with the dates the clerk read from the payer; rows left empty and lines no longer waiting are skipped."""
    frame = read_table(content, filename)
    need = ("claim_ref", "item_seq", "pa_ref", "approval_date", "valid_until")
    missing = [c for c in need if c not in frame.columns]
    if missing:
        raise KbError(f"missing column(s): {', '.join(missing)}")
    waiting = {(x["claim_ref"], int(x["item_seq"])) for x in approval_lines(lines)}
    filled = [r for r in frame.to_dict("records") if str(r.get("pa_ref") or "").strip()]
    order = mapping.detect_dates(frame, ["approval_date", "valid_until"])
    if order == "ambiguous":
        raise KbError("write the approval dates as YYYY-MM-DD (day and month cannot be told apart)")
    added = skipped = 0
    with sessions() as db:
        _guard_upload(db, tenant)
        for n, r in enumerate(filled, start=2):
            key = (str(r["claim_ref"]).strip(), int(float(r["item_seq"])))
            if key not in waiting:
                skipped += 1
                continue
            try:
                decided, until = mapping.to_iso(r["approval_date"], order), mapping.to_iso(r["valid_until"], order)
            except mapping.MappingError as exc:
                raise KbError(f"row {n}: {exc}") from exc
            if decided is None or until is None:
                raise KbError(f"row {n}: approval_date and valid_until are needed with an approval number")
            claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant, Claim.claim_ref == key[0]))
            item = None if claim is None else db.scalar(select(ClaimItem).where(ClaimItem.claim_id == claim.id,
                                                                                ClaimItem.seq == key[1]))
            if claim is None or item is None:
                skipped += 1
                continue
            qty = mapping.number(r.get("approved_qty")) or item.quantity
            db.add(PriorAuthorization(
                tenant_id=tenant, pa_ref=str(r["pa_ref"]).strip()[:64], member_key=claim.member_key, payer=claim.payer,
                service_code=item.service_code, requested_qty=item.quantity, approved_qty=qty, status="approved",
                decided_on=date.fromisoformat(decided), valid_until=date.fromisoformat(until), origin=ORIGIN_UPLOADED))
            added += 1
        db.add(AuditLog(tenant_id=tenant, user_id=user, action="approvals_filled", object_type="pa_records",
                        object_id=str(added)))
        db.commit()
    return {"approvals": added, "skipped": skipped}


def add_prices(sessions: sessionmaker[Session], tenant: str, user: str, payer: str, prices: list[dict[str, Any]],
               effective_from: date) -> dict[str, Any]:
    """Agreed prices of the denied services only, typed by the hospital: added to the payer's contract on file when one
    covers the date, else to a price list of their own (`PRICES-<payer>`, titled as entered by the hospital)."""
    if not prices:
        raise KbError("no prices")
    with sessions() as db:
        _guard_upload(db, tenant)
        contract = db.scalar(select(Contract).where(Contract.tenant_id == tenant, Contract.payer == payer,
                                                    Contract.effective_from <= effective_from)
                             .order_by(Contract.effective_from.desc()).limit(1))
        if contract is None or (contract.effective_to is not None and contract.effective_to < effective_from):
            reference = f"PRICES-{payer}"[:100]
            contract = db.scalar(select(Contract).where(Contract.tenant_id == tenant, Contract.reference == reference))
            if contract is None:
                contract = Contract(tenant_id=tenant, payer=payer, reference=reference, effective_from=effective_from,
                                    title=f"Agreed prices of {payer}, entered by the hospital", terms={},
                                    origin=ORIGIN_UPLOADED, source_name="entered on screen", created_by=user)
                db.add(contract)
                db.flush()
            elif contract.effective_from > effective_from:
                contract.effective_from = effective_from
        for p in prices:
            code, price = str(p["service_code"]).strip(), float(p["price"])
            if not code or price <= 0:
                raise KbError("each price needs a service code and an amount above 0")
            db.add(ContractPrice(contract_id=contract.id, service_code=code, service_name=p.get("service_name"),
                                 price=round(price, 2), effective_from=effective_from))
        db.add(AuditLog(tenant_id=tenant, user_id=user, action="prices_entered", object_type="contract",
                        object_id=contract.reference[:64], detail={"prices": len(prices)}))
        db.commit()
        return {"contract": contract.reference, "prices": len(prices)}
