"""Any claims sheet into the raw export layout, so Insights and the Auditor read a hospital's own file.

The batch services read one layout (the export of `rcm.data.claims_parser.RAW_COLUMNS`), and `clean_claims` stays the
one normalizer. A hospital or an RCM company brings its own rejections or claims sheet instead: other headers, in
English or Arabic, a title above them, merged cells, a total row, the money split. This adapter reads such a sheet
with the claims reader and the column mapper (`rcm.claims.ingest.read_table`, `rcm.claims.mapping`) and writes its
lines in the export layout, nothing more:

* a file already in the export layout is left alone (None);
* the mapper must be sure (every required field found by name or by a layout the organization confirmed before, the
  date order read from the values): otherwise `LayoutError` says what is missing, and nothing is guessed;
* the amount is the amount claimed from the payer (`rcm.claims.money`), so a denial is not measured against the
  list price here either; the outcome goes in the export's own words (Approved, Partially Approved, Rejected);
* the export's request number is digits: a claim number that is all digits is kept, any other gets a running
  number in the order of the sheet;
* a patient's name, phone, record number and member number are not carried.
"""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from datetime import date
from typing import Any

import pandas as pd

from rcm.claims import ingest, mapping
from rcm.data.claims_parser import RAW_COLUMNS
from rcm.world.kb import KbError

REQUIRED_RAW = ("VisitDateTime", "CategoryName", "ServiceCategory", "SubRequest", "ServiceCode", "ServiceDate",
                "RequestQuantity", "RequestAmount")  # rcm.batch.excel.REQUIRED_COLUMNS
STATUS = {"approved": "Approved", "partial": "Partially Approved", "denied": "Rejected"}
DEFAULT_CATEGORY = "OTHER"


class LayoutError(ValueError):
    """The sheet is not in the export layout and its columns could not be matched for sure."""

    def __init__(self, message: str, proposal: dict | None = None) -> None:
        super().__init__(message)
        self.proposal = proposal


def _stamp(day: str | None) -> str:
    """An ISO day as the export writes a date-time (month first, midnight)."""
    if not day:
        return ""
    d = date.fromisoformat(day[:10])
    return f"{d.month}/{d.day}/{d.year} 12:00:00 AM"


def _text(value: Any) -> str:
    return "" if mapping.empty(value) else str(value).strip()


def _amount(value: Any) -> str:
    return "" if mapping.empty(value) else f"{float(value):.2f}"


def to_export(content: bytes, filename: str,
              saved_layout: Callable[[str], dict[str, Any] | None] | None = None) -> tuple[bytes, dict] | None:
    """The file rewritten in the export layout (as .xlsx) with what the mapper did, or None when it already is in
    that layout. `saved_layout`: given the header signature, the layout the organization confirmed for it
    ({"mapping", "date_order", "name"}) or None. Raises `LayoutError` when the columns cannot be matched for sure."""
    try:
        frame = ingest.read_table(content, filename, keep_headers=True, kind="claims")
    except KbError as exc:
        raise LayoutError(str(exc)) from exc
    if set(REQUIRED_RAW) <= set(frame.columns):
        if len(frame) == 0 or frame.index[0] == 2:
            return None  # the export itself, header on the first row: read as it always was
        out = frame.reset_index(drop=True)  # the export under a title row: the same cells, header first
        return _xlsx(out), {"layout": "export", "rows": len(out)}
    saved = saved_layout(mapping.signature([str(c) for c in frame.columns])) if saved_layout is not None else None
    proposal = mapping.propose(frame, "claims", saved)
    if not proposal.ready:
        if proposal.missing:
            message = (f"This sheet is not in the export layout and these fields were not found in it: "
                       f"{', '.join(proposal.missing)}.")
        elif proposal.date_order == "ambiguous":
            message = "The sheet's dates could be day first or month first: no date in it settles the order."
        else:
            message = f"Some columns were matched only by a close spelling: {', '.join(proposal.guessed)}."
        raise LayoutError(message + " Load the sheet once in Denial Recovery (or Claim Check) and confirm its "
                          "columns there; the confirmed layout is then used here too.", proposal.as_dict())
    try:
        lines = mapping.apply(frame, "claims", proposal.mapping, proposal.date_order)
    except mapping.MappingError as exc:
        raise LayoutError(str(exc)) from exc
    return _xlsx(_raw(lines)), {"layout": "mapped", "rows": len(lines), "fields": proposal.mapping,
                                "date_order": proposal.date_order, "left_out": lines.attrs.get("left_out") or {}}


def _raw(lines: pd.DataFrame) -> pd.DataFrame:
    records = lines.to_dict("records")
    refs = [_text(r.get("claim_ref")) for r in records]
    numeric = all(ref.isdigit() for ref in refs)
    numbers: dict[str, str] = {}
    rows = []
    for r, ref in zip(records, refs, strict=True):
        number = numbers.setdefault(ref, ref if numeric else str(len(numbers) + 1))
        category = _text(r.get("service_category")).upper() or DEFAULT_CATEGORY
        suffix = re.sub(r"[^A-Za-z]", "", category)[:3].upper() or "OTH"
        quantity = float(r.get("quantity") or 1.0)
        amount = r.get("amount")
        if mapping.empty(amount) and not mapping.empty(r.get("unit_price")):
            amount = float(r["unit_price"]) * quantity
        outcome = r.get("outcome")
        answered = outcome in STATUS
        denied = answered and outcome != "approved"
        codes, remark = _text(r.get("reason_codes")), _text(r.get("remark"))
        day = _stamp(r.get("service_date"))
        rows.append({
            "VisitDateTime": day, "CategoryName": _text(r.get("payer")), "CompanyName": "", "Grade": "",
            "DoctorDepartmentName": _text(r.get("department")), "ServiceCategory": category,
            "SubRequest": f"{number}-{suffix}", "SubRequestFollowupFrequency": "1",
            "ServiceCode": _text(r.get("service_code")),
            "ServiceName": _text(r.get("service_name")) or _text(r.get("service_code")), "ServiceDate": day,
            "RequestQuantity": f"{quantity:g}", "RequestAmount": _amount(amount),
            "ApprovedQuantity": "" if mapping.empty(r.get("approved_qty")) else f"{float(r['approved_qty']):g}",
            "ApprovedAmount": _amount(r.get("approved_amount")) if answered else "",
            "LastStatus": STATUS.get(str(outcome), ""),
            "LastApprovalDateTime": _stamp(r.get("decided_on")) if answered else "",
            # the payer's reason only on a line it cut: an approved line carries none
            "LastApprovalStaffRemarks": remark if denied else "",
            "rejection_reason": " - ".join(x for x in (codes.replace(";", "; "), remark) if x) if denied else "",
            "ICDCODE": _text(r.get("diagnoses")), "ChiefComplains": "", "Age": _text(r.get("age")),
        })
    return pd.DataFrame(rows, columns=list(RAW_COLUMNS), dtype=object)


def _xlsx(frame: pd.DataFrame) -> bytes:
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)
    return buffer.getvalue()
