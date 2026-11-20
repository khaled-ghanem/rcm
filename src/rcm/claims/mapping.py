"""Any rejection sheet in, Teriaq's columns out: the column mapper (docs/services/recovery.md, C2 / C29 / C40).

A hospital's rejections team works the sheet its HIS or clearinghouse exports (Waseel, Oasis, TrakCare, Medica ...),
each with its own headers, in English or Arabic, with day/month dates. Instead of asking for our template, the mapper:

1. proposes which of their columns is each of our fields, from the header (English and Arabic names, then a close
   spelling), and says which required field is missing;
2. reads the date order from the values (a part above 12 decides it); when every date could be either, it asks the
   person instead of guessing (`date_order` "ambiguous");
3. turns the sheet into the canonical layout `rcm.claims.ingest` reads: ISO dates, numbers without separators, the
   outcome from a status word or else from claimed vs approved amounts, the NPHIES reason codes taken out of a
   free-text reason, the encounter type in our three words. When the sheet splits its money (gross, discount, the
   patient's share, net, the payer's share, the rejected amount), `amount` becomes what was claimed from the payer
   (`rcm.claims.money`): a denial is never measured against the list price;
4. never keeps a patient's name, phone or anything it does not need: such columns are dropped before anything else, and
   the hospital's own record and visit numbers are kept only encrypted (`Claim.identifiers`);
5. reads the sheet as an export really is: the header row is found under a title (`header_row`), blank rows, total
   rows and credit lines (a negative amount) are left out and counted, and a service line under merged cells (its
   claim number, payer or date written only on the claim's first row) takes them from the row above it, never
   across a blank or a total row (`apply`).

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

from rcm.claims import money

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
        "amount": ("amount", "billed amount", "claimed amount", "requested amount", "request amount",
                   "total", "total amount", "المبلغ", "المبلغ المطالب به", "المبلغ المطلوب", "اجمالي المبلغ"),
        "unit_price": ("unit price", "price", "سعر الوحدة", "السعر"),
        # the money split (rcm.claims.money): the list price, what comes off it, and what is left for the payer
        "gross_amount": ("gross amount", "gross", "gross total", "total gross", "list amount", "المبلغ القائم",
                         "السعر القائم", "المبلغ قبل الخصم", "الاجمالي قبل الخصم"),
        "discount": ("discount", "discount amount", "contractual discount", "contract discount", "الخصم", "مبلغ الخصم",
                     "قيمة الخصم", "الخصم التعاقدي"),
        "patient_share": ("patient share", "patient amount", "patient pay", "patient portion", "patient responsibility",
                          "co pay", "copay", "co payment", "copayment", "co insurance", "coinsurance", "deductible",
                          "deductible amount", "تحمل المريض", "حصة المريض", "نصيب المريض", "مبلغ التحمل"),
        "net_amount": ("net amount", "net", "net total", "net claimed", "net claim amount", "amount after discount",
                       "صافي المبلغ", "الصافي", "المبلغ الصافي", "صافي المطالبة", "المبلغ بعد الخصم"),
        "payer_share": ("payer share", "company share", "insurance share", "insurer share", "net payable",
                        "payer amount", "company amount", "حصة الشركة", "نصيب الشركة", "حصة شركة التأمين",
                        "نصيب شركة التأمين", "المستحق على الشركة"),
        "denied_amount": ("denied amount", "rejected amount", "rejection amount", "disallowed amount", "disallowed",
                          "المبلغ المرفوض", "مبلغ الرفض", "المرفوض"),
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
# any one of these lets a claims sheet load: the money denied is read from it
MONEY_FIELDS = ("amount", "unit_price", "gross_amount", "net_amount", "payer_share", "denied_amount")
NUMBERS = ("quantity", "amount", "unit_price", "approved_amount", "approved_qty", "requested_qty", "days_supply",
           *money.COLUMNS)
CODE = re.compile(r"\b[A-Z]{2}-\d-\d{1,2}\b")
# a status that is no answer yet: the line is a draft, whatever the amounts say (an approved amount of 0 on a claim the
# payer has not answered is not a denial)
PENDING = re.compile(r"pend|under\s*(process|review|study)|in\s*(process|progress|review)|processing|submitted|"
                     r"not\s*(yet\s*)?(adjudicated|answered|processed)|await|queued|قيد|معلق|تحت\s*(ال)?(اجراء|إجراء|مراجع|دراس)|"
                     r"لم\s*يتم\s*الرد|بانتظار", re.I)
TOTAL = re.compile(r"^\s*(grand\s*|sub\s*|net\s*)?totals?\b|^\s*(ال)?(اجمالي|إجمالي|مجموع)", re.I)
HEADER_SCAN_ROWS = 30  # a title, a logo line and a date range sit above the header in exported reports
# what a claim's first row says once for all its lines when the sheet merges cells
CLAIM_HEADER = ("claim_ref", "payer", "service_date", "member_id", "national_id", "mrn", "visit_ref", "doctor", "sex",
                "age", "encounter_type", "department", "diagnoses", "pa_refs", "submitted_on", "invoice_no")
BILLED_FIELDS = ("amount", "gross_amount", "net_amount", "payer_share", "quantity")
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
    if kind == "claims" and not any(f in mapping for f in MONEY_FIELDS):
        missing.append("amount")  # the money denied is read from an amount column or the unit price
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


DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")  # Arabic-Indic and Persian digits
CURRENCY = re.compile(r"SAR|SR\b|S\.R\.?|ر\.?\s?س\.?|ريال(\s*سعودي)?|﷼|[\s\u00a0\u200e\u200f\u202a-\u202e]", re.I)


def number(value: Any) -> float | None:
    """An amount or a quantity as people write it: "1,250.50 SAR", "١٬٢٥٠٫٥٠ ر.س", "(500)" or "500-" for a credit, a
    dash or nothing for an empty cell. None when the cell is empty; `MappingError` when it is not a number."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, int | float) and not isinstance(value, bool):
        return float(value)
    s = CURRENCY.sub("", str(value)).translate(DIGITS).replace("٫", ".").replace("٬", "").replace(",", "")
    if s in ("", "-", "--"):
        return None
    negative = (s.startswith("(") and s.endswith(")")) or s.endswith("-") or s.startswith("-")
    s = s.strip("()").strip("-+")
    try:
        result = float(s)
    except ValueError as exc:
        raise MappingError(f"{value!r} is not a number") from exc
    if result != result or result in (float("inf"), float("-inf")):  # "nan" and "inf" parse as floats
        raise MappingError(f"{value!r} is not a number")
    return -result if negative else result


def outcome(status: Any, billed: float | None, approved: float | None) -> str | None:
    """approved | partial | denied: from the status word, else from the amounts; None when neither says, or when the
    status says the payer has not answered yet."""
    text = str(status or "").strip()
    for pattern, word in STATUS_RULES:
        if word == "approved" and text and PENDING.search(text):
            return None  # "pending approval", "under process": no answer yet (a rejection said in words stands)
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


APPROVAL_USABLE = ("approved", "partial")  # an approval in either state can cover a service; rejected or pending never


def approval_status(status: Any, requested: float | None, approved: float | None) -> str:
    """approved | partial | rejected | pending for one prior-authorization row, from its status word (any language
    `outcome` reads) and its quantities. An empty status is an approval, as an approvals sheet without that column
    means; nothing approved (quantity 0) is a rejection whatever the word says; a word saying "not answered yet" is
    pending."""
    text = str(status or "").strip()
    word = outcome(text, requested, approved) if text else None
    if text and word is None:
        return "pending"
    if word == "denied" or (approved is not None and approved <= 0.005):
        return "rejected"
    if word == "partial" or (requested and approved is not None and approved < requested - 0.005):
        return "partial"
    return "approved"


def encounter(value: Any) -> str:
    text = str(value or "")
    for pattern, word in ENCOUNTERS:
        if pattern.search(text):
            return word
    return "outpatient"


def empty(value: Any) -> bool:
    """An empty cell: nothing, spaces, or the NaN a numeric column holds where a cell was empty."""
    return value is None or (isinstance(value, float) and pd.isna(value)) or not str(value).strip()


def header_row(grid: pd.DataFrame, kind: str | None = None) -> tuple[int, int]:
    """(the position of the header row in a sheet read without one, how many of its cells are names we know). A
    report's title, logo line or date range above the header names nothing; the first row stands when no row does."""
    known = set(_known(kind)) if kind in KINDS else {name for k in KINDS for name in _known(k)}
    known |= {norm(p) for p in PRIVATE}
    best, score = 0, 0
    for position in range(min(len(grid), HEADER_SCAN_ROWS)):
        cells = {norm(_camel(v)) for v in grid.iloc[position].tolist() if not empty(v)}
        found = len(cells & known)
        if found > score:
            best, score = position, found
    return (best, score) if score >= 2 else (0, score)


def rows_of(frame: pd.DataFrame) -> list[tuple[int, dict]]:
    """(the row's number in the person's sheet, the row): the reader keeps that number in the index named "row"; a
    frame built elsewhere counts from 2 (the header is row 1)."""
    records = frame.to_dict("records")
    if frame.index.name == "row":
        return list(zip((int(n) for n in frame.index), records, strict=True))
    return list(enumerate(records, start=2))


def _tidy(kind: str, numbered: list[tuple[int, dict]], mapping: dict[str, str]) -> tuple[list[tuple[int, dict]], dict]:
    """The rows that are lines, and what was left out: blank rows, total rows, a claim's own header row (no service on
    it) and credit lines. A service line with no claim number takes the claim's header cells from the line above it
    (merged cells); a blank or a total row ends that, so nothing is carried across a separator."""
    left = {"blank": 0, "totals": 0, "claim_headers": 0, "credits": 0, "inherited": 0}
    kept: list[tuple[int, dict]] = []
    carry: dict[str, Any] = {}
    claims = kind == "claims"
    last = None
    for n, raw in numbered:
        if last is not None and n - last > 1:  # the reader left blank rows out here: a separator between claims
            left["blank"] += n - last - 1
            carry = {}
        last = n
        cells = {f: raw.get(c) for f, c in mapping.items()}
        if all(empty(v) for v in cells.values()):
            left["blank"] += 1
            carry = {}
            continue
        no_service = empty(cells.get("service_code")) and empty(cells.get("service_name"))
        labelled = any(isinstance(v, str) and TOTAL.search(v) for v in raw.values())
        if claims and no_service and (labelled or empty(cells.get("claim_ref"))):
            left["totals"] += 1
            carry = {}
            continue
        if not claims:
            if labelled:
                left["totals"] += 1
                continue
            kept.append((n, raw))
            continue
        if no_service:  # the claim's own row above its lines: its cells are the lines' header
            carry = {f: cells[f] for f in CLAIM_HEADER if f in cells and not empty(cells[f])}
            left["claim_headers"] += 1
            continue
        if empty(cells.get("claim_ref")) and carry.get("claim_ref"):
            raw = {**raw, **{mapping[f]: v for f, v in carry.items() if empty(cells.get(f))}}
            left["inherited"] += 1
        elif not empty(cells.get("claim_ref")):
            carry = {f: cells[f] for f in CLAIM_HEADER if f in cells and not empty(cells[f])}
        try:
            credit = any((number(cells.get(f)) or 0.0) < 0 for f in BILLED_FIELDS if f in cells)
        except MappingError:
            credit = False  # not a number: the row's own check says so, with its number
        if credit:
            left["credits"] += 1
            continue
        kept.append((n, raw))
    return kept, {k: v for k, v in left.items() if v}


def tidy(frame: pd.DataFrame, kind: str) -> pd.DataFrame:
    """A sheet already in our layout, without its blank rows, total rows and credit lines, and with the lines under
    merged cells given their claim's header (what `apply` does for any other layout)."""
    if kind not in KINDS:
        raise MappingError(f"unknown kind {kind!r}")
    numbered, left = _tidy(kind, rows_of(frame), {f: f for f in frame.columns if f in SYNONYMS[kind]})
    if not numbered:
        raise MappingError("the sheet has no line to load (only blank rows, totals or credit lines)")
    out = pd.DataFrame([r for _n, r in numbered], dtype=object, columns=list(frame.columns),
                       index=pd.Index([n for n, _r in numbered], name="row"))
    out.attrs["left_out"] = left
    return out


def apply(frame: pd.DataFrame, kind: str, mapping: dict[str, str], date_order: str) -> pd.DataFrame:
    """The sheet in the canonical layout `rcm.claims.ingest` reads. Errors name the row as the person's sheet numbers
    it; what was left out (blank and total rows, credit lines) and how many lines took their claim from the row above
    is in the frame's `attrs["left_out"]`."""
    if kind not in KINDS:
        raise MappingError(f"unknown kind {kind!r}")
    missing = [f for f in REQUIRED[kind] if f not in mapping]
    if missing:
        raise MappingError(f"missing column(s): {', '.join(missing)}")
    unknown = [c for c in mapping.values() if c not in frame.columns]
    if unknown:
        raise MappingError(f"no column named {unknown[0]!r} in the file")
    numbered, left = _tidy(kind, rows_of(frame), mapping)
    rows, numbers = [], []
    for n, raw in numbered:
        try:
            row = _row(kind, raw, mapping, date_order)
        except MappingError as exc:
            raise MappingError(f"row {n}: {exc}") from exc
        if kind == "claims" and empty(row.get("claim_ref")):  # a line under a blank row or a total: whose is it?
            raise MappingError(f"row {n}: claim_ref is required (the line has no claim number and no claim above it)")
        rows.append(row)
        numbers.append(n)
    if not rows:
        raise MappingError("the sheet has no line to load (only blank rows, totals or credit lines)")
    # object cells from the start: a blank number stays None (a float column would turn it into NaN, which the loader
    # would read as an amount)
    out = pd.DataFrame(rows, dtype=object, index=pd.Index(numbers, name="row"))
    out.attrs["left_out"] = left
    return out


def _money(out: dict[str, Any], mapped: dict[str, str]) -> None:
    """The row's money columns reduced to what was claimed from the payer (rcm.claims.money): `amount` becomes that
    amount, its basis and its parts are kept on the item, and a missing unit price is taken before the patient's
    share. A sheet with one amount column (or a unit price) is left exactly as it was."""
    if not any(f in mapped for f in money.COLUMNS):
        return
    plain = out.get("amount")
    if plain is None and out.get("unit_price"):
        plain = round(out["unit_price"] * out["quantity"], 2)
    try:
        got = money.resolve(plain, out.get("gross_amount"), out.get("discount"), out.get("patient_share"),
                            out.pop("net_amount", None), out.pop("payer_share", None), out.get("approved_amount"),
                            out.pop("denied_amount", None))
    except money.MoneyError as exc:
        raise MappingError(str(exc)) from exc
    out["amount"], out["amount_basis"] = got.amount, got.basis
    if got.approved is not None and out.get("approved_amount") is None:
        out["approved_amount"] = got.approved
    if "unit_price" not in mapped:
        base = got.before_patient_share if got.before_patient_share is not None else got.amount
        out["unit_price"] = round(base / out["quantity"], 2) if base is not None else None


def _row(kind: str, raw: dict, mapping: dict[str, str], order: str) -> dict[str, Any]:
    get = {f: raw.get(c) for f, c in mapping.items()}
    out: dict[str, Any] = {}
    for f, v in get.items():
        if f in DATES[kind]:
            out[f] = to_iso(v, order)
        elif f in NUMBERS:
            out[f] = number(v)
        elif f in ("national_id",):
            continue
        else:
            out[f] = None if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
    if kind not in ("claims", "responses"):
        return out
    if kind == "claims":
        out["quantity"] = out.get("quantity") or 1.0
        _money(out, mapping)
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
