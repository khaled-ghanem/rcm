"""Any rejection sheet in, Teriaq's columns out: the column mapper (docs/recovery_change_plan.md, C2 / C29 / C40).

A hospital's rejections team works the sheet its HIS or clearinghouse exports (Waseel, Oasis, TrakCare, Medica ...),
each with its own headers, in English or Arabic, with day/month dates. Instead of asking for our template, the mapper:

1. proposes which of their columns is each of our fields, from the header (English and Arabic names, then a close
   spelling), and says which required field is missing;
2. reads the date order from the values (a part above 12 decides it); when every date could be either, it asks the
   person instead of guessing (`date_order` "ambiguous");
3. turns the sheet into the canonical layout `rcm.claims.ingest` reads: ISO dates, numbers without separators, the
   outcome from a status word or else from billed vs approved amounts, the NPHIES reason codes taken out of a free-text
   reason, the encounter type in our three words;
4. never keeps a patient's name, phone or anything it does not need: such columns are dropped before anything else, and
   the hospital's own record and visit numbers are kept only encrypted (`Claim.identifiers`).

A confirmed mapping is saved per organization under the header's signature (`UploadProfile`), so the same layout loads
with no question next time. Nothing here sends a header or a value to a model.
"""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

import pandas as pd

KINDS = ("claims", "approvals", "coverage", "responses")
# our field -> the names it goes by (normalized by `norm`); the first required fields decide whether a sheet can load
SYNONYMS: dict[str, dict[str, tuple[str, ...]]] = {
    "claims": {
        "claim_ref": ("claim ref", "claim no", "claim number", "claim id", "claim", "claimno", "sub request",
                      "request no", "رقم المطالبة", "المطالبة"),
        "payer": ("payer", "payer name", "insurance company", "insurer", "insurance", "company", "tpa", "category name",
                  "شركة التأمين", "شركة التامين", "جهة الدفع", "الشركة", "التأمين"),
        "service_date": ("service date", "date of service", "dos", "visit date", "encounter date", "visit datetime",
                         "visit date time", "تاريخ الخدمة", "تاريخ الزيارة"),
        "service_code": ("service code", "item code", "code", "service id", "cpt", "رمز الخدمة", "كود الخدمة"),
        "service_name": ("service name", "service description", "description", "item description", "service",
                         "اسم الخدمة", "وصف الخدمة", "الخدمة"),
        "quantity": ("quantity", "qty", "units", "request quantity", "requested quantity", "الكمية"),
        "amount": ("amount", "billed amount", "gross amount", "claimed amount", "requested amount", "request amount",
                   "total", "total amount", "المبلغ", "المبلغ المطالب به", "المبلغ المطلوب", "اجمالي المبلغ"),
        "unit_price": ("unit price", "price", "سعر الوحدة", "السعر"),
        "approved_amount": ("approved amount", "paid amount", "accepted amount", "approved", "net paid",
                            "المبلغ المعتمد", "المبلغ المقبول", "المبلغ المدفوع", "المدفوع"),
        "approved_qty": ("approved quantity", "approved qty", "الكمية المعتمدة", "الكمية المقبولة"),
        "outcome": ("status", "claim status", "item status", "line status", "decision", "outcome", "adjudication",
                    "last status", "الحالة", "القرار", "حالة المطالبة"),
        "reason_codes": ("rejection code", "denial code", "reason code", "rejection codes", "nphies code",
                         "رمز الرفض", "كود الرفض", "رمز السبب"),
        "remark": ("rejection reason", "denial reason", "reason", "remarks", "remark", "comments", "payer remarks",
                   "payer remark", "last approval staff remarks", "سبب الرفض", "ملاحظات", "ملاحظة شركة التأمين"),
        "decided_on": ("decision date", "adjudication date", "response date", "remittance date", "approval date",
                       "last approval datetime", "last approval date time", "تاريخ القرار", "تاريخ الرد"),
        "received_on": ("received on", "received date", "rejection received date", "تاريخ استلام الرفض", "تاريخ استلام الرد"),
        "submitted_on": ("submission date", "submitted on", "sent date", "submit date", "تاريخ الرفع", "تاريخ الإرسال"),
        "member_id": ("member id", "member no", "member number", "membership no", "card no", "insurance id",
                      "policy member", "رقم العضوية", "رقم البطاقة", "رقم بطاقة التأمين"),
        "national_id": ("national id", "iqama", "iqama no", "id number", "رقم الهوية", "الهوية", "رقم الإقامة"),
        "mrn": ("mrn", "medical record number", "medical record no", "file no", "file number", "patient id",
                "patient no", "رقم الملف", "رقم الملف الطبي"),
        "visit_ref": ("visit no", "visit number", "episode", "episode no", "encounter no", "admission no",
                      "رقم الزيارة", "رقم الحلقة"),
        # the treating doctor's card (C43): who to ask, and the patient's sex and age (kept encrypted with the MRN)
        "doctor": ("doctor", "doctor name", "treating doctor", "treating physician", "attending", "attending physician",
                   "physician name", "consultant", "الطبيب", "الطبيب المعالج", "اسم الطبيب", "الاستشاري"),
        "sex": ("sex", "gender", "patient gender", "الجنس", "النوع"),
        "age": ("age", "patient age", "age years", "العمر", "عمر المريض"),
        "encounter_type": ("encounter type", "visit type", "patient type", "claim type", "encounter class",
                           "نوع الزيارة", "نوع المطالبة"),
        "department": ("department", "clinic", "specialty", "doctor department name", "القسم", "العيادة", "التخصص"),
        "diagnoses": ("diagnosis", "diagnoses", "icd", "icd code", "icd10", "diagnosis code", "icdcode", "التشخيص"),
        "pa_refs": ("pre auth", "preauth", "pre auth no", "authorization no", "approval no", "prior authorization",
                    "preauth ref", "رقم الموافقة", "الموافقة المسبقة"),
        "service_category": ("service category", "service type", "category", "نوع الخدمة", "فئة الخدمة"),
        "sbs_code": ("sbs", "sbs code", "nphies service code"),
        "item_seq": ("line no", "item no", "item seq", "seq", "sequence", "line", "رقم البند", "البند"),
        "invoice_no": ("invoice no", "invoice number", "invoice", "رقم الفاتورة"),
        "days_supply": ("days supply", "duration days", "days", "أيام الصرف", "مدة الصرف"),
        "tooth": ("tooth", "tooth no", "tooth number", "السن", "رقم السن"),
        "surface": ("surface", "tooth surface", "السطح"),
        "admission_date": ("admission date", "admitted on", "تاريخ الدخول", "تاريخ التنويم"),
        "discharge_date": ("discharge date", "discharged on", "تاريخ الخروج"),
    },
    "responses": {},  # the payers' later answers: filled from the claims names below
    "approvals": {
        "pa_ref": ("pa ref", "approval no", "approval number", "authorization no", "pre auth no", "preauth", "رقم الموافقة"),
        "member_id": ("member id", "member no", "card no", "insurance id", "national id", "iqama", "رقم العضوية", "رقم الهوية"),
        "payer": ("payer", "insurance company", "insurer", "company", "category name", "شركة التأمين", "الشركة"),
        "service_code": ("service code", "code", "item code", "رمز الخدمة", "كود الخدمة"),
        "approved_qty": ("approved quantity", "approved qty", "quantity", "qty", "الكمية المعتمدة", "الكمية"),
        "decided_on": ("decided on", "approval date", "decision date", "date", "تاريخ الموافقة"),
        "valid_until": ("valid until", "expiry date", "expiry", "valid to", "end date", "صالحة حتى", "تاريخ الانتهاء"),
        "requested_qty": ("requested quantity", "requested qty", "الكمية المطلوبة"),
        "status": ("status", "الحالة"),
    },
    "coverage": {
        "member_id": ("member id", "member no", "card no", "insurance id", "national id", "iqama", "رقم العضوية", "رقم الهوية"),
        "payer": ("payer", "insurance company", "insurer", "company", "شركة التأمين", "الشركة"),
        "policy_start": ("policy start", "start date", "effective date", "valid from", "بداية الوثيقة", "تاريخ البداية"),
        "policy_end": ("policy end", "end date", "expiry date", "valid to", "نهاية الوثيقة", "تاريخ الانتهاء"),
        "policy_class": ("policy class", "class", "category", "grade", "الفئة", "الدرجة"),
    },
}
SYNONYMS["responses"] = {f: SYNONYMS["claims"][f] for f in (
    "claim_ref", "item_seq", "service_code", "outcome", "amount", "approved_amount", "approved_qty", "reason_codes",
    "remark", "decided_on", "received_on")}
REQUIRED = {
    "claims": ("claim_ref", "payer", "service_date", "service_code"),
    "responses": ("claim_ref",),
    "approvals": ("pa_ref", "member_id", "payer", "service_code", "approved_qty", "decided_on", "valid_until"),
    "coverage": ("member_id", "payer", "policy_start", "policy_end"),
}
DATES = {"claims": ("service_date", "decided_on", "received_on", "submitted_on", "admission_date", "discharge_date"),
         "approvals": ("decided_on", "valid_until"), "coverage": ("policy_start", "policy_end"),
         "responses": ("decided_on", "received_on")}
# columns that are never read, kept or shown: a patient's name and contact details
PRIVATE = ("patient name", "member name", "name", "full name", "mobile", "phone", "mobile no", "email", "address",
           "اسم المريض", "اسم العضو", "الاسم", "جوال", "الجوال", "رقم الجوال", "الهاتف", "العنوان")
CLOSE = 0.88  # a header this close to a known name (difflib ratio) is proposed, marked as a guess
CODE = re.compile(r"\b[A-Z]{2}-\d-\d{1,2}\b")
STATUS_RULES = (  # the outcome from a status word, in order
    (re.compile(r"partial|جزئ", re.I), "partial"),
    (re.compile(r"reject|denied|deny|declin|refus|not approved|مرفوض|رفض|غير مقبول", re.I), "denied"),
    (re.compile(r"approv|accept|paid|settled|مقبول|موافق|معتمد|مدفوع", re.I), "approved"),
)
ENCOUNTERS = (
    (re.compile(r"\b(er|emer\w*|emergency)\b|طوار", re.I), "emergency"),
    (re.compile(r"\b(ip|imp|inpatient|in-patient|admission|admitted)\b|تنويم|داخل", re.I), "inpatient"),
    (re.compile(r"\b(op|amb\w*|outpatient|out-patient|clinic)\b|عياد|خارج", re.I), "outpatient"),
)
SAMPLE_ROWS = 5


class MappingError(ValueError):
    """The sheet cannot be turned into our layout (the message says why, with the row when it is one)."""


def norm(text: Any) -> str:
    """A header as compared: lower case, Arabic letters unified, no punctuation, single spaces."""
    s = str(text or "").strip().lower()
    s = re.sub(r"[ًٌٍَُِّْـ]", "", s)
    s = s.translate(str.maketrans("أإآةى", "اااهي"))
    s = re.sub(r"[^0-9a-z؀-ۿ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _known(kind: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for f, names in SYNONYMS[kind].items():
        for n in (f.replace("_", " "), *names):
            out.setdefault(norm(n), f)
    return out


def _camel(header: str) -> str:
    """CamelCase headers (VisitDateTime, CategoryName) split into words before they are compared."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(header))


def signature(columns: list[str]) -> str:
    """The layout's identity: the normalized headers in order of appearance."""
    return hashlib.sha256("|".join(norm(_camel(c)) for c in columns).encode()).hexdigest()[:32]


@dataclass
class Proposal:
    kind: str
    mapping: dict[str, str]  # our field -> their column
    guessed: list[str] = field(default_factory=list)  # fields matched by a close spelling, to confirm
    unmapped: list[str] = field(default_factory=list)  # their columns we do not read
    dropped: list[str] = field(default_factory=list)  # their columns never read (names, phones)
    missing: list[str] = field(default_factory=list)  # required fields with no column
    date_order: str = "ISO"  # ISO | DMY | MDY | ambiguous
    signature: str = ""
    profile: str | None = None  # the saved layout this matches, when one does

    @property
    def ready(self) -> bool:
        """Loads with no question: nothing required is missing, nothing was a guess, dates are clear."""
        return not self.missing and not self.guessed and self.date_order != "ambiguous"

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "mapping": self.mapping, "guessed": self.guessed, "unmapped": self.unmapped,
                "dropped": self.dropped, "missing": self.missing, "date_order": self.date_order,
                "signature": self.signature, "profile": self.profile, "ready": self.ready,
                "fields": list(SYNONYMS[self.kind]), "required": list(REQUIRED[self.kind])}


def propose(frame: pd.DataFrame, kind: str, saved: dict[str, Any] | None = None) -> Proposal:
    """Which column is which field. `saved` is the organization's profile for this layout, when one matches."""
    if kind not in KINDS:
        raise MappingError(f"unknown kind {kind!r}")
    columns = [str(c) for c in frame.columns]
    private = {norm(p) for p in PRIVATE}
    dropped = [c for c in columns if norm(_camel(c)) in private]
    usable = [c for c in columns if c not in dropped]
    sig = signature(columns)
    if saved:
        kept = {f: c for f, c in (saved.get("mapping") or {}).items() if c in usable and f in SYNONYMS[kind]}
        order = saved.get("date_order") or detect_dates(frame, [kept[f] for f in DATES[kind] if f in kept])
        return Proposal(kind, kept, [], [c for c in usable if c not in kept.values()], dropped,
                        [f for f in REQUIRED[kind] if f not in kept], order, sig, saved.get("name"))
    known = _known(kind)
    mapping: dict[str, str] = {}
    guessed: list[str] = []
    for c in usable:  # exact names first, so a guess never takes a column another field names exactly
        f = known.get(norm(_camel(c)))
        if f and f not in mapping:
            mapping[f] = c
    names = list(known)
    for c in usable:
        if c in mapping.values():
            continue
        close = difflib.get_close_matches(norm(_camel(c)), names, n=1, cutoff=CLOSE)
        guess = known[close[0]] if close else None
        if guess is not None and guess not in mapping:
            mapping[guess] = c
            guessed.append(guess)
    if kind == "claims" and "member_id" not in mapping and "national_id" in mapping:
        mapping["member_id"] = mapping.pop("national_id")  # the insurance number in many Saudi sheets is the ID
    order = detect_dates(frame, [mapping[f] for f in DATES[kind] if f in mapping])
    missing = [f for f in REQUIRED[kind] if f not in mapping]
    if kind == "claims" and "amount" not in mapping and "unit_price" not in mapping:
        missing.append("amount")  # the money denied is read from the billed amount or the unit price
    if kind == "responses" and "outcome" not in mapping and "approved_amount" not in mapping:
        missing.append("outcome")  # the answer is a status word or what was paid
    if kind == "responses" and "item_seq" not in mapping and "service_code" not in mapping:
        missing.append("item_seq")  # which line of the claim it answers
    return Proposal(kind, mapping, guessed, [c for c in usable if c not in mapping.values()], dropped, missing, order, sig)


# ---- the values -----------------------------------------------------------------------------------------------------------
DATE_PARTS = re.compile(r"^\s*(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})")


def detect_dates(frame: pd.DataFrame, columns: list[str]) -> str:
    """ISO when every date is year first; DMY or MDY when a part above 12 says so; `ambiguous` when nothing does (the
    person picks; a day/month order is never guessed)."""
    first_big = second_big = slashed = False
    for c in columns:
        for v in frame[c].dropna().astype(str).head(5000):
            m = DATE_PARTS.match(v)
            if not m or len(m.group(1)) == 4:
                continue
            slashed = True
            a, b = int(m.group(1)), int(m.group(2))
            first_big |= a > 12
            second_big |= b > 12
    if not slashed:
        return "ISO"
    if first_big and second_big:
        raise MappingError("the dates mix day-first and month-first orders")
    if first_big:
        return "DMY"
    if second_big:
        return "MDY"
    return "ambiguous"


def to_iso(value: Any, order: str) -> str | None:
    """One date as YYYY-MM-DD (a time part is dropped); None when empty."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime | date):
        return value.strftime("%Y-%m-%d")
    s = str(value).strip()
    if not s:
        return None
    m = DATE_PARTS.match(s)
    if m is None:
        raise MappingError(f"{s!r} is not a date")
    a, b, c = m.groups()
    if len(a) == 4:
        y, mo, d = int(a), int(b), int(c)
    elif order in ("DMY", "MDY"):
        d, mo = (int(a), int(b)) if order == "DMY" else (int(b), int(a))
        y = int(c) + (2000 if len(c) == 2 else 0)
    else:
        raise MappingError("choose the date order (day first or month first)")
    try:
        return date(y, mo, d).isoformat()
    except ValueError as exc:
        raise MappingError(f"{s!r} is not a date") from exc


def number(value: Any) -> float | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    s = re.sub(r"[,\s٬]|SAR|ر\.?س|ريال", "", str(value), flags=re.I).replace("٫", ".")
    s = s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    if not s:
        return None
    try:
        return float(s)
    except ValueError as exc:
        raise MappingError(f"{value!r} is not a number") from exc


def outcome(status: Any, billed: float | None, approved: float | None) -> str | None:
    """approved | partial | denied: from the status word, else from the amounts; None when neither says."""
    text = str(status or "").strip()
    for pattern, word in STATUS_RULES:
        if text and pattern.search(text):
            if word == "approved" and billed and approved is not None and 0 < approved < billed - 0.005:
                return "partial"  # "approved" for less than billed is a partial approval
            return word
    if approved is None:
        return None
    if approved <= 0.005:
        return "denied"
    if billed and approved < billed - 0.005:
        return "partial"
    return "approved"


def encounter(value: Any) -> str:
    text = str(value or "")
    for pattern, word in ENCOUNTERS:
        if pattern.search(text):
            return word
    return "outpatient"


def apply(frame: pd.DataFrame, kind: str, mapping: dict[str, str], date_order: str) -> pd.DataFrame:
    """The sheet in the canonical layout `rcm.claims.ingest` reads (row numbers kept in errors: header is row 1)."""
    if kind not in KINDS:
        raise MappingError(f"unknown kind {kind!r}")
    missing = [f for f in REQUIRED[kind] if f not in mapping]
    if missing:
        raise MappingError(f"missing column(s): {', '.join(missing)}")
    unknown = [c for c in mapping.values() if c not in frame.columns]
    if unknown:
        raise MappingError(f"no column named {unknown[0]!r} in the file")
    rows = []
    for n, raw in enumerate(frame.to_dict("records"), start=2):
        try:
            rows.append(_row(kind, raw, mapping, date_order))
        except MappingError as exc:
            raise MappingError(f"row {n}: {exc}") from exc
    return pd.DataFrame(rows).astype(object)


def _row(kind: str, raw: dict, mapping: dict[str, str], order: str) -> dict[str, Any]:
    get = {f: raw.get(c) for f, c in mapping.items()}
    out: dict[str, Any] = {}
    for f, v in get.items():
        if f in DATES[kind]:
            out[f] = to_iso(v, order)
        elif f in ("quantity", "amount", "unit_price", "approved_amount", "approved_qty", "requested_qty", "days_supply"):
            out[f] = number(v)
        elif f in ("national_id",):
            continue
        else:
            out[f] = None if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    if kind not in ("claims", "responses"):
        return out
    if kind == "claims":
        out["quantity"] = out.get("quantity") or 1.0
    if out.get("encounter_type") is not None or "encounter_type" in mapping:
        out["encounter_type"] = encounter(out.get("encounter_type"))
    codes = out.get("reason_codes") or ""
    found = CODE.findall(f"{codes} {out.get('remark') or ''}".upper())
    out["reason_codes"] = ";".join(dict.fromkeys(found)) or (codes if codes and not found else "")
    billed = out.get("amount") or ((out.get("unit_price") or 0) * out.get("quantity", 1.0) if out.get("unit_price") else None)
    word = outcome(out.pop("outcome", None), billed, out.get("approved_amount"))
    out["outcome"] = word
    if word and not out.get("decided_on"):
        out["decided_on"] = out.get("submitted_on") or out.get("service_date")
    if word == "partial" and out.get("approved_amount") is None:
        raise MappingError("a partial approval needs the approved amount")
    if word and out.get("approved_amount") is None:
        out["approved_amount"] = 0.0 if word == "denied" else billed
    if "diagnoses" in out and out["diagnoses"]:
        out["diagnoses"] = ";".join(x.strip() for x in re.split(r"[;,|/]", out["diagnoses"]) if x.strip())
    if "pa_refs" in out and out["pa_refs"]:
        out["pa_refs"] = ";".join(x.strip() for x in re.split(r"[;,|]", out["pa_refs"]) if x.strip())
    return out


def sample(frame: pd.DataFrame, proposal: Proposal) -> list[dict[str, Any]]:
    """The first rows as the person sees them to confirm the mapping: only the mapped columns, identifiers masked."""
    masked = {proposal.mapping.get(f) for f in ("member_id", "national_id", "mrn") if proposal.mapping.get(f)}
    out = []
    for raw in frame.head(SAMPLE_ROWS).to_dict("records"):
        row = {}
        for f, c in proposal.mapping.items():
            v = raw.get(c)
            text = "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)
            row[f] = (text[:2] + "•••" if len(text) > 2 else "•••") if c in masked and text else text[:80]
        out.append(row)
    return out
