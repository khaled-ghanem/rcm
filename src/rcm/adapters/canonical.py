"""Canonical claim format: the single input shape for every entry point (API, Excel, FHIR, HL7)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from rcm.data.claims_parser import RAW_COLUMNS

RAW_DATE_FORMAT = "%m/%d/%Y %I:%M:%S %p"
MAX_LINES = 500
REQUEST_REF = "RequestRef"  # the caller's request id: the request's identity in the member history (rcm.db.member_history)


class CanonicalLine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    line_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=1, max_length=64)
    visit_datetime: datetime | None = None
    request_datetime: datetime
    payer: str = Field(min_length=1, max_length=300)
    grade: str | None = Field(default=None, max_length=200)
    department: str | None = Field(default=None, max_length=200)
    service_category: str = Field(min_length=1, max_length=100)
    service_code: str = Field(min_length=1, max_length=64)
    service_name: str | None = Field(default=None, max_length=300)
    quantity: float = Field(gt=0, le=10_000)
    amount: float = Field(ge=0, le=10_000_000)
    age_years: float | None = Field(default=None, ge=0, le=120)
    icd_codes: list[str] = Field(default_factory=list, max_length=20)
    chief_complaint: str | None = Field(default=None, max_length=5_000)
    company_name: str | None = Field(default=None, max_length=300)
    # optional: the hospital's patient id (MRN). Used only for repeat visits; stored as a per-tenant HMAC, never as is
    patient_id: str | None = Field(default=None, max_length=64)

    @field_validator("icd_codes")
    @classmethod
    def _icd_length(cls, codes: list[str]) -> list[str]:
        if any(len(c) > 12 for c in codes):
            raise ValueError("each ICD code must be at most 12 characters")
        return codes

    @field_validator("chief_complaint")
    @classmethod
    def _strip_control_chars(cls, text: str | None) -> str | None:
        if text is None:
            return None
        return "".join(ch for ch in text if ch in "\n\t" or ch.isprintable())


class CanonicalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str = Field(min_length=1, max_length=64)
    lines: list[CanonicalLine] = Field(min_length=1, max_length=MAX_LINES)

    @model_validator(mode="after")
    def _unique_line_ids(self) -> CanonicalRequest:
        ids = [line.line_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("line_id values must be unique within a request")
        return self


def _fmt(value: datetime | None) -> str:
    return "" if value is None else value.strftime(RAW_DATE_FORMAT).lstrip("0").replace("/0", "/")


def to_raw_frame(request: CanonicalRequest) -> tuple[pd.DataFrame, dict[str, int]]:
    """Build a frame in the raw export layout so clean_claims remains the only normalization path.

    Returns the frame and the mapping request_id -> numeric request number used in SubRequest.
    """
    numbers: dict[str, int] = {}
    rows = []
    for line in request.lines:
        number = numbers.setdefault(line.request_id, len(numbers) + 1)
        age = "" if line.age_years is None else f"{line.age_years:g}"
        rows.append({
            "VisitDateTime": _fmt(line.visit_datetime or line.request_datetime), "CategoryName": line.payer,
            "CompanyName": line.company_name or "", "Grade": line.grade or "",
            "DoctorDepartmentName": line.department or "", "ServiceCategory": line.service_category,
            "SubRequest": f"{number}-{line.service_category[:3].upper()}", "SubRequestFollowupFrequency": "1",
            "ServiceCode": line.service_code, "ServiceName": line.service_name or line.service_code,
            "ServiceDate": _fmt(line.request_datetime), "RequestQuantity": f"{line.quantity:g}",
            "RequestAmount": f"{line.amount:.2f}", "ApprovedQuantity": "", "ApprovedAmount": "", "LastStatus": "",
            "LastApprovalDateTime": "", "LastApprovalStaffRemarks": "", "rejection_reason": "",
            "ICDCODE": ";".join(line.icd_codes), "ChiefComplains": line.chief_complaint or "", "Age": age,
            "PatientID": line.patient_id or "", REQUEST_REF: line.request_id,
        })
    return pd.DataFrame(rows, columns=[*RAW_COLUMNS, "PatientID", REQUEST_REF], dtype=object), numbers
