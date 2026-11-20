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
  (the hospital's own numbers, kept encrypted), days_supply, tooth, surface, admission_date, discharge_date; the
  money split when the sheet has it (gross_amount, discount, patient_share, net_amount, payer_share,
  denied_amount), from which `amount` becomes what was claimed from the payer (`rcm.claims.money`); and, for
  answered claims,
  outcome (approved | partial | denied),
  approved_amount, approved_qty, reason_codes (;), remark, decided_on.
* approvals: pa_ref, member_id, payer, service_code, approved_qty, decided_on, valid_until (required); requested_qty, status.
* coverage: member_id, payer, policy_start, policy_end (required); policy_class.
"""

from __future__ import annotations

import csv
import io
import math
import re
from datetime import date
from typing import Any

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.claims import mapping, money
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
# kept per item when given: what the specialty paths read, and the money split with the basis of `amount`
ITEM_DETAILS = ("days_supply", "tooth", "surface", "admission_date", "discharge_date", *money.KEPT)
MONEY_NUMBERS = ("gross_amount", "discount", "patient_share")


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


def _decode(content: bytes) -> str:
    """A CSV's text: UTF-8 (with or without a mark), UTF-16 when it carries that mark, else Windows Arabic (what
    Excel on an Arabic Windows saves as "CSV")."""
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1256")


def _csv(text: str) -> pd.DataFrame:
    """A CSV as a grid of text cells. The separator is the one most lines agree on (comma, semicolon, tab or bar: a
    European Excel writes semicolons); rows of unequal length are padded, so a title line above the header reads."""
    lines = [line for line in text.splitlines() if line.strip()][:30]
    counts = {d: sorted(line.count(d) for line in lines)[len(lines) // 2] if lines else 0 for d in ",;\t|"}
    separator = max(counts, key=lambda d: counts[d]) if any(counts.values()) else ","
    rows = list(csv.reader(io.StringIO(text), delimiter=separator))
    width = max((len(r) for r in rows), default=0)
    grid = pd.DataFrame([r + [None] * (width - len(r)) for r in rows], dtype=object)
    return grid.where(grid.map(lambda v: not mapping.empty(v)), None)


def _grids(content: bytes, name: str) -> list[pd.DataFrame]:
    """Every sheet of the file as text cells with no header taken yet."""
    if name.endswith((".xlsx", ".xlsm")):
        check_zip(content)
        return list(pd.read_excel(io.BytesIO(content), dtype=str, header=None, sheet_name=None).values())
    if name.endswith(".csv"):
        return [_csv(_decode(content))]
    if name.endswith(".xls"):
        raise KbError("old Excel files (.xls) are not read: save the sheet as .xlsx or .csv")
    raise KbError("only .xlsx and .csv files are supported")


def _headers(cells: list) -> list[str]:
    """The header row's names: an empty cell gets a placeholder, a repeated name a number (as a spreadsheet reader
    names them)."""
    out: list[str] = []
    seen: dict[str, int] = {}
    for i, cell in enumerate(cells):
        name = f"Unnamed: {i}" if mapping.empty(cell) else str(cell).strip()
        seen[name] = seen.get(name, -1) + 1
        out.append(name if seen[name] == 0 else f"{name}.{seen[name]}")
    return out


def read_table(content: bytes, filename: str, keep_headers: bool = False, kind: str | None = None) -> pd.DataFrame:
    """The sheet as text cells. Headers become our snake_case unless `keep_headers` (the column mapper shows the
    hospital's own headers).

    An export is read as it really is: of several sheets the one whose header names the most fields we know is taken
    (a cover sheet names none); the header row is found under a title or a logo line; wholly blank rows are left out.
    Each row keeps its number in the person's sheet (the index, named "row"), so an error names the row they see."""
    name = (filename or "").lower()
    try:
        grids = [g for g in _grids(content, name) if len(g)]
    except ArchiveError as exc:
        raise KbError(f"the spreadsheet could not be opened: {exc}") from exc
    except KbError:
        raise
    except Exception as exc:
        raise KbError("the file could not be read as a table") from exc
    if not grids:
        raise KbError("the file has no rows")
    found = [mapping.header_row(g, kind) for g in grids]
    best = max(range(len(grids)), key=lambda i: found[i][1])  # the first sheet when none names a known field
    grid, at = grids[best], found[best][0]
    frame = grid.iloc[at + 1:].copy()
    frame.columns = _headers(grid.iloc[at].tolist())
    frame.index = pd.Index(range(at + 2, at + 2 + len(frame)), name="row")
    frame = frame.astype(object).where(frame.notna(), None)  # pandas 3 string columns keep NaN unless object
    if len(frame):
        frame = frame[[not all(mapping.empty(v) for v in row) for row in frame.itertuples(index=False, name=None)]]
    if not keep_headers:
        frame.columns = [re.sub(r"\s+", "_", str(c).strip().lower()) for c in frame.columns]
    if len(frame) > MAX_ROWS:
        raise KbError(f"at most {MAX_ROWS} rows per upload")
    return frame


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


def _blank(value) -> bool:
    """An empty cell: nothing, spaces, or the NaN a numeric column holds where a cell was empty."""
    return value is None or (isinstance(value, float) and math.isnan(value)) or not str(value).strip()


def _number(value, row: int, column: str, required: bool = True) -> float | None:
    if _blank(value):
        if required:
            raise KbError(f"row {row}: {column} is required")
        return None
    try:
        number = mapping.number(value)  # separators, currency words, Arabic digits, (500) for a credit
    except mapping.MappingError as exc:
        raise KbError(f"row {row}: {column} must be a number") from exc
    if number is None:
        if required:
            raise KbError(f"row {row}: {column} is required")
        return None
    if not math.isfinite(number):  # "nan" and "inf" parse as floats: an amount must be a real number
        raise KbError(f"row {row}: {column} must be a number")
    return number


def _claimed(r: dict, row: int, qty: float, unit: float | None, amount: float | None) -> money.Claimed:
    """The amount claimed from the payer for a row of our own template that carries the money split."""
    plain = amount if amount is not None else (round(unit * qty, 2) if unit is not None else None)
    parts = {c: _number(r.get(c), row, c, required=False) for c in money.COLUMNS}
    try:
        return money.resolve(plain, parts["gross_amount"], parts["discount"], parts["patient_share"], parts["net_amount"],
                             parts["payer_share"], _number(r.get("approved_amount"), row, "approved_amount", required=False),
                             parts["denied_amount"])
    except money.MoneyError as exc:
        raise KbError(f"row {row}: {exc}") from exc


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


def _chunks(values: list, size: int = 500):
    """Lists short enough for one IN (...) of any database (SQLite binds a limited number of values)."""
    for i in range(0, len(values), size):
        yield values[i:i + size]


def _same_answer(on_file: ClaimDecision, new: dict) -> bool:
    return (on_file.outcome == new["outcome"] and abs(float(on_file.approved_amount or 0) - new["approved_amount"]) < 0.005
            and list(on_file.reason_codes or []) == new["reason_codes"])


def _add_item(db: Session, claim_id: int, item: dict, seq: int) -> None:
    db.add(ClaimItem(claim_id=claim_id, seq=seq, service_code=item["service_code"], sbs_code=item["sbs_code"],
                     service_name=item["service_name"], service_category=item["service_category"],
                     quantity=item["quantity"], unit_price=item["unit_price"], amount=item["amount"],
                     invoice_no=item["invoice_no"], details=item["details"]))


def _add_decision(db: Session, claim_id: int, seq: int, d: dict, round_: int) -> None:
    db.add(ClaimDecision(claim_id=claim_id, round=round_, item_seq=seq, outcome=d["outcome"],
                         approved_qty=d["approved_qty"], approved_amount=d["approved_amount"],
                         reason_codes=d["reason_codes"], remark=d["remark"], decided_on=d["decided_on"],
                         received_on=d.get("received_on")))


def _merge(db: Session, claim: Claim, head: dict, items: list[ClaimItem],
           decisions: dict[int, list[ClaimDecision]]) -> tuple[int, int]:
    """A claim already on file met again in a sheet (the same sheet loaded twice, or next month's sheet with claims
    still open): nothing on file is deleted or rewritten. A line is matched to the line on file by its number when
    the sheet numbers lines, else by its service code (then the same quantity and amount first). A matched line keeps
    its history: an answer the file already holds is not stored again, a different and not older answer is the
    line's next round. A line not on file is added. Returns (lines added, answers added)."""
    free = list(items)
    taken = {i.seq for i in items}
    added = answers = 0
    for item in head["items"]:
        same_code = [f for f in free if f.service_code == item["service_code"]]
        match = next((f for f in same_code if item["numbered"] and f.seq == item["seq"]), None)
        if match is None and not item["numbered"]:
            match = next((f for f in same_code if abs(f.quantity - item["quantity"]) < 0.005
                          and abs(f.amount - item["amount"]) < 0.01), None) or (same_code[0] if same_code else None)
        d = item["decision"]
        if match is None:
            seq = item["seq"] if item["numbered"] and item["seq"] not in taken else max(taken, default=0) + 1
            taken.add(seq)
            _add_item(db, claim.id, {**item, "invoice_no": item["invoice_no"] or f"{claim.claim_ref}-{seq}"}, seq)
            if d:
                _add_decision(db, claim.id, seq, d, 1)
            added += 1
            continue
        free.remove(match)
        if not d:
            continue
        history = decisions.get(match.seq, [])
        if any(_same_answer(old, d) for old in history):
            continue
        if history and d["decided_on"] < history[-1].decided_on:
            continue  # an older answer than the one on file says nothing new
        _add_decision(db, claim.id, match.seq, d, history[-1].round + 1 if history else 1)
        answers += 1
    if not claim.submission_known and head["submitted_on"] is not None:
        claim.submitted_on, claim.submission_known = head["submitted_on"], True
    return added, answers


def ingest_claims(sessions: sessionmaker[Session], tenant_id: str, user: str, frame: pd.DataFrame, secret: str,
                  replace: bool = False, site_id: int | None = None, scope: frozenset[int] | None = None) -> dict:
    """Load claims for one branch (`site_id`, None = the whole hospital). `scope` is the uploader's branches: a
    person limited to branches cannot touch another branch's claims.

    A claim already on file is merged, never doubled (`_merge`): loading the same sheet twice changes nothing, and
    next month's sheet adds only its new claims, lines and answers. `replace` deletes those claims first, with
    their answers and documents, and loads them afresh."""
    _need(frame, CLAIM_REQUIRED)
    split = [c for c in money.COLUMNS if c in frame.columns]
    if "unit_price" not in frame.columns and "amount" not in frame.columns and not split:
        raise KbError("missing column: unit_price or amount")
    # the column mapper already reduced the money split to `amount` (it says on what basis); our own template has not
    resolve = bool(split) and "amount_basis" not in frame.columns
    claims: dict[str, dict] = {}
    for n, r in mapping.rows_of(frame):  # the row's number in the person's sheet (the header is row 1)
        ref = "" if _blank(r.get("claim_ref")) else str(r["claim_ref"]).strip()
        if not ref:
            raise KbError(f"row {n}: claim_ref is required")
        qty = _number(r.get("quantity"), n, "quantity")
        if not qty or qty <= 0:
            raise KbError(f"row {n}: quantity must be above 0")
        unit = _number(r.get("unit_price"), n, "unit_price", required=False)
        amount = _number(r.get("amount"), n, "amount", required=False)
        claimed = _claimed(r, n, qty, unit, amount) if resolve else None
        if claimed is not None and claimed.amount is not None:
            amount = claimed.amount
            if unit is None:
                base = claimed.before_patient_share if claimed.before_patient_share is not None else claimed.amount
                unit = round(base / qty, 2)
        if unit is None and amount is None:
            raise KbError(f"row {n}: unit_price or amount is required")
        if unit is None:
            unit = round(float(amount or 0.0) / qty, 2)
        if amount is None:
            amount = round(unit * qty, 2)
        if unit < 0 or amount < 0:
            raise KbError(f"row {n}: the amount is negative (a credit line is not a claim line)")
        encounter = str(r.get("encounter_type") or "outpatient").strip().lower()
        if encounter not in ENCOUNTERS:
            raise KbError(f"row {n}: encounter_type must be one of {', '.join(ENCOUNTERS)}")
        ids = {k: str(r[f]).strip() for k, f in (("mrn", "mrn"), ("visit", "visit_ref"), ("doctor", "doctor"),
                                                 ("sex", "sex"), ("age", "age")) if not _blank(r.get(f))}
        head = claims.setdefault(ref, {
            "identifiers": ids or None,
            "payer": _payer(r.get("payer"), n), "member_key": member_key(r.get("member_id") or f"claim:{ref}", tenant_id, secret),
            "encounter_type": encounter, "department": r.get("department"), "service_date": _day(r.get("service_date"), n, "service_date"),
            "submitted_on": _day(r.get("submitted_on"), n, "submitted_on", required=False),
            "pa_refs": _list(r.get("pa_refs")), "diagnoses": _list(r.get("diagnoses")), "items": []})
        numbered = not _blank(r.get("item_seq"))
        seq = int(_number(r.get("item_seq"), n, "item_seq", required=False) or len(head["items"]) + 1)
        if any(i["seq"] == seq for i in head["items"]):
            raise KbError(f"row {n}: item {seq} of claim {ref} appears twice")
        decision: dict[str, Any] | None = None
        if not _blank(r.get("outcome")):  # an answered line
            outcome = str(r["outcome"]).strip().lower()
            if outcome not in OUTCOMES:
                raise KbError(f"row {n}: outcome must be one of {', '.join(OUTCOMES)}")
            approved = _number(r.get("approved_amount"), n, "approved_amount", required=False)
            if approved is None and claimed is not None:
                approved = claimed.approved  # the sheet gave the rejected amount instead
            if approved is None and outcome != "denied":
                raise KbError(f"row {n}: approved_amount is required")
            decided = _date(r.get("decided_on"), n, "decided_on")
            received = None if _blank(r.get("received_on")) else _date(r["received_on"], n, "received_on")
            if received is not None and received < decided:
                raise KbError(f"row {n}: receipt cannot precede the payer's decision")
            decision = {"outcome": outcome, "approved_amount": approved or 0.0,
                        "approved_qty": _number(r.get("approved_qty"), n, "approved_qty", required=False),
                        "reason_codes": _list(r.get("reason_codes")), "remark": None if _blank(r.get("remark")) else r["remark"],
                        "decided_on": decided, "received_on": received}
        details = {k: (_number(r[k], n, k) if k in MONEY_NUMBERS else r[k]) for k in ITEM_DETAILS if not _blank(r.get(k))}
        if claimed is not None and claimed.basis:
            details["amount_basis"] = claimed.basis
        sbs_raw = "" if _blank(r.get("sbs_code")) else str(r["sbs_code"]).strip()
        head["items"].append({"seq": seq, "numbered": numbered, "service_code": _text(r["service_code"], n, "service_code"),
                              "sbs_code": (hyphenate(sbs_raw) or sbs_raw[:16]) if sbs_raw else None,
                              "service_name": r.get("service_name"), "service_category": r.get("service_category"),
                              "quantity": qty, "unit_price": unit, "amount": amount,
                              "invoice_no": None if _blank(r.get("invoice_no")) else str(r["invoice_no"]),
                              "decision": decision, "details": details or None})
    refs = list(claims)
    loaded = replaced = unchanged = updated = lines = 0
    with sessions() as db:
        _guard(db, tenant_id)
        on_file: dict[str, Claim] = {}
        for part in _chunks(refs):
            on_file.update({c.claim_ref: c for c in db.scalars(select(Claim).where(Claim.tenant_id == tenant_id,
                                                                                    Claim.claim_ref.in_(part)))})
        if on_file and scope is not None:
            foreign = sorted(c.claim_ref for c in on_file.values() if c.site_id is not None and c.site_id not in scope)
            if foreign:
                raise KbError(f"claim {foreign[0]} belongs to another branch; it cannot be changed from here")
        items: dict[int, list[ClaimItem]] = {}
        decisions: dict[int, dict[int, list[ClaimDecision]]] = {}
        if replace:
            for part in _chunks([c.id for c in on_file.values()]):
                for child in (ClaimDecision.claim_id, ClaimItem.claim_id, ClaimDocument.claim_id):
                    db.execute(delete(child.class_).where(child.in_(part)))
                db.execute(delete(Claim).where(Claim.id.in_(part)))
            db.flush()
            db.expire_all()
            replaced, on_file = len(on_file), {}
        else:
            for part in _chunks([c.id for c in on_file.values()]):
                for i in db.scalars(select(ClaimItem).where(ClaimItem.claim_id.in_(part)).order_by(ClaimItem.seq)):
                    items.setdefault(i.claim_id, []).append(i)
                for d in db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id.in_(part))
                                    .order_by(ClaimDecision.round)):
                    decisions.setdefault(d.claim_id, {}).setdefault(d.item_seq, []).append(d)
        for ref, head in claims.items():
            known = on_file.get(ref)
            if known is not None:
                added, answers = _merge(db, known, head, items.get(known.id, []), decisions.get(known.id, {}))
                lines += added
                updated += bool(added or answers)
                unchanged += not (added or answers)
                continue
            row = Claim(tenant_id=tenant_id, claim_ref=ref, member_key=head["member_key"], payer=head["payer"],
                        encounter_type=head["encounter_type"], department=head["department"], service_date=head["service_date"],
                        submitted_on=head["submitted_on"] or head["service_date"],
                        submission_known=head["submitted_on"] is not None, diagnoses=head["diagnoses"],
                        pa_refs=head["pa_refs"], attachments=[], origin=ORIGIN_UPLOADED, site_id=site_id,
                        identifiers=head["identifiers"])
            db.add(row)
            db.flush()
            for item in head["items"]:
                _add_item(db, row.id, {**item, "invoice_no": item["invoice_no"] or f"{ref}-{item['seq']}"}, item["seq"])
                if item["decision"]:
                    _add_decision(db, row.id, item["seq"], item["decision"], 1)
            loaded += 1
            lines += len(head["items"])
        db.add(AuditLog(tenant_id=tenant_id, user_id=user, action="claims_uploaded", object_type="claims",
                        object_id=str(len(claims)), detail={"loaded": loaded, "replaced": replaced, "updated": updated,
                                                            "unchanged": unchanged, "lines": lines}))
        db.commit()
    out: dict = {"claims": loaded, "items": lines, "replaced": replaced}
    if updated or unchanged:  # claims that were already on file: merged, never loaded twice
        out.update(updated=updated, unchanged=unchanged)
    bases: dict[str, int] = {}
    for head in claims.values():
        for item in head["items"]:
            basis = (item["details"] or {}).get("amount_basis")
            if basis:
                bases[str(basis)] = bases.get(str(basis), 0) + 1
    if bases:  # how each line's claimed amount was read from the sheet's money split (rcm.claims.money)
        out["amount_basis"] = dict(sorted(bases.items()))
    return out


def ingest_approvals(sessions: sessionmaker[Session], tenant_id: str, user: str, frame: pd.DataFrame, secret: str) -> dict:
    _need(frame, APPROVAL_REQUIRED)
    rows = []
    for n, r in mapping.rows_of(frame):
        approved = _number(r.get("approved_qty"), n, "approved_qty")
        requested = _number(r.get("requested_qty"), n, "requested_qty", required=False) or approved
        rows.append(PriorAuthorization(
            tenant_id=tenant_id, pa_ref=_text(r["pa_ref"], n, "pa_ref"),
            member_key=member_key(_text(r["member_id"], n, "member_id"), tenant_id, secret),
            payer=_payer(r["payer"], n), service_code=_text(r["service_code"], n, "service_code"),
            requested_qty=requested, approved_qty=approved,
            # the sheet's own word, read once: a rejected or pending row is kept but never covers a service
            status=mapping.approval_status(r.get("status"), requested, approved),
            decided_on=_day(r["decided_on"], n, "decided_on"),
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
        for n, r in mapping.rows_of(frame):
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
