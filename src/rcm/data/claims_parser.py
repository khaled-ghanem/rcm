"""claims_parser.py - read and clean Saudi RCM claim line items.

One row of the input is one service line. The raw file has known quirks that this module handles
explicitly (each one has a unit test):

* quoted fields that contain embedded newlines (staff remarks)
* thousands separators inside amounts ("1,354.97")
* padded text (ServiceCategory is padded with trailing spaces, Grade has runs of spaces)
* four different Grade layouts ("CLASS B - 10% - 100", "20% UP TO 100", "CLASS A (20% - 100)", ...)
* ambiguous date order ("4/1/2025" can be April 1 or January 4)
* short (truncated) rows
* free text in `rejection_reason` / `LastApprovalStaffRemarks` that is not a CHI code
  (approval boilerplate, placeholders such as ".", generic "not justified", typos)

Public API
----------
load_claims(path, ...)  -> (clean_df, issues)
read_raw(path, ...)     -> raw_df   (all strings, no NaN)
clean_claims(raw_df)    -> (clean_df, issues)

Leakage: every column that only exists after the payer decided is listed in LEAKY_COLUMNS.
Never use those as model features for pre-submission denial prediction.
"""
from __future__ import annotations

import re
from typing import Callable, Iterable, Sequence

import numpy as np
import pandas as pd

# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------
RAW_COLUMNS: tuple[str, ...] = (
    "VisitDateTime", "CategoryName", "CompanyName", "Grade", "DoctorDepartmentName",
    "ServiceCategory", "SubRequest", "SubRequestFollowupFrequency", "ServiceCode", "ServiceName",
    "ServiceDate", "RequestQuantity", "RequestAmount", "ApprovedQuantity", "ApprovedAmount",
    "LastStatus", "LastApprovalDateTime", "LastApprovalStaffRemarks", "rejection_reason",
    "ICDCODE", "ChiefComplains", "Age",
)

# Raw columns that are only known after the payer decided.
LEAKY_RAW_COLUMNS: tuple[str, ...] = (
    "ApprovedQuantity", "ApprovedAmount", "LastStatus", "LastApprovalDateTime",
    "LastApprovalStaffRemarks", "rejection_reason",
)
# Derived columns (names in the cleaned frame) that carry the decision, directly or indirectly.
LEAKY_DERIVED_COLUMNS: tuple[str, ...] = (
    "approved_qty", "approved_amount", "status", "decision_dt", "post_decision_minutes",
    "rejection_reason_norm", "remarks_norm", "rejection_reason_kind", "remarks_kind",
    "chi_code", "chi_codes", "n_chi_codes", "chi_family", "reason_group", "reason_text", "reason_source",
    "outcome", "outcome_from_status", "outcome_from_amounts", "status_amount_conflict", "conflict_type",
    "approved_ratio", "approved_reduced", "stale_denial", "stale_text", "qty_cut", "target_reject", "target_any_cut",
    "train_eligible", "exclude_reason",
)
LEAKY_COLUMNS: tuple[str, ...] = LEAKY_RAW_COLUMNS + LEAKY_DERIVED_COLUMNS

AMOUNT_TOL = 0.01  # SAR; differences below this are treated as equal

OUTCOMES = ("approved_full", "approved_partial", "rejected", "unknown")
USABLE_REASON_KINDS = ("chi_code", "free_text", "generic_not_justified")

# Rows that are not insurance claims at all (the data owner says these get auto-approved).
NON_INSURANCE_PATTERNS: tuple[str, ...] = ("GENERAL EXPENSE",)

# Manual alias map for service names that are the same service under two names (keys and values are
# in canonical form, see canonical_service_name). Extend it only after reviewing the candidates and the
# rename diagnostics printed by eda_claims.py. 'BIOTIN' and 'IRON' were rejected as false positives.
SERVICE_ALIASES: dict[str, str] = {
    "RBS": "RANDOM BLOOD SUGAR",
    "BNP": "BRAIN NATRIURETIC PEPTIDE",
    "CARS": "CHILDHOOD AUTISM RATING SCALE",
    "CBC": "COMPLETE BLOOD COUNT",
    "ESR": "ERYTHROCYTE SEDIMENTATION RATE",
    "FSH": "FOLLICLE STIMULATING HORMONE",
    "FT4": "FREE T4 FT4",
    "GGT": "GAMMA GLUTAMYL TRANSFERASE",
    "LH": "LUTEINISING HORMONE",
    "NIPT": "NON INVASIVE PRENATAL TESTING",
}

# Payer normalization: ordered (regex, canonical name) rules applied to the first segment of CategoryName.
# The first match wins. A payer that matches no rule keeps its own cleaned name and is listed in the
# "Normalization review" section of the report so a rule can be added here.
PAYER_RULES: tuple[tuple[str, str], ...] = (
    (r"RAJHI", "AL RAJHI"),
    (r"TAWUNIYA", "TAWUNIYA"),
    (r"BUPA", "BUPA"),
    (r"MEDGULF", "MEDGULF"),
    (r"ARAMCO", "ARAMCO"),
    (r"ARABIAN\s+SHIELD", "ARABIAN SHIELD"),
    (r"TOTAL\s+CARE|\bTCS\b", "TOTAL CARE"),
    (r"GLOBEMED", "GLOBEMED"),
    (r"GENERAL ORGANI[SZ]ATION FOR SOCIAL INSURANCE|\bGOSI\b", "GOSI"),
    (r"TRADE\s+UNION", "TRADE UNION"),
    (r"GULF\s+UNION", "GULF UNION"),
    (r"\bASICO\b", "ASICO"),
    (r"^MOH$|MINISTRY OF HEALTH", "MOH"),
    # "NCCI - SGH STAFF POLICY" is the hospital's staff policy insured by Tawuniya (NCCI is Tawuniya's former name; its
    # company names read "TAWNIYA - SGH ...", Tawuniya's own label ends in "- NCCI", and the label stops in 2025-10
    # when the same policy is billed as TAWUNIYA). One payer (user decision 2026-10-23); `is_staff_policy` keeps the
    # staff-policy signal.
    (r"^NCCI$", "TAWUNIYA"),
    (r"\bAXA\b", "AXA"),
    (r"GULF\s+INSURANCE\s+GROUP|\bGIG\b", "GULF INSURANCE GROUP"),
    (r"NEXTCARE", "SAUDI NEXTCARE"),
    (r"^SAUDI ARABIAN COOPERATIVE INSURANCE", "SAUDI ARABIAN COOPERATIVE"),
    (r"^SAUDI ARABIAN AIRLINES", "SAUDI ARABIAN AIRLINES"),
    # hospital-internal accounts: not insurance claims (see PAYER_TYPES)
    (r"EXPENSE", "EXPENSE ACCOUNT"),
    (r"^DIRECT\b", "DIRECT ACCOUNT"),
    (r"CHARITY", "CHARITY"),
    (r"RED\s+CRES[C]?ENT|RESUSCITATION|UNKNOWN AND INELIGIBLE", "RED CRESCENT / EMERGENCY"),
    (r"^PRINCE\b", "PRINCE CATEGORY"),
)

# Payer type of a canonical payer name; anything else is "commercial". "internal" accounts (expenses,
# charity, direct accounts) are not insurance claims and are kept out of training (exclude_reason).
PAYER_TYPES: dict[str, str] = {
    "MOH": "government", "GOSI": "government",
    "EXPENSE ACCOUNT": "internal", "DIRECT ACCOUNT": "internal", "CHARITY": "internal",
    "RED CRESCENT / EMERGENCY": "internal", "PRINCE CATEGORY": "internal",
}

# Wording of a payer rejection, used to spot approved lines that still carry old rejection text
# (the status is the final one, so these were probably appealed or re-evaluated).
REJECTION_TEXT_PATTERNS: tuple[str, ...] = (
    r"NOT\s+CLINICALLY\s+(?:INDICATED|JUSTIFIED)",
    r"DOES\s+NOT\s+SUPPORT\s+THE\s+REQUESTED",
    r"\bTOO\s+FREQUENT\b",
    r"\bNOT\s+COVERED\b",
    r"\bNOT\s+JUSTIFIED\b",
)
_REJECTION_TEXT = re.compile("|".join(REJECTION_TEXT_PATTERNS), re.IGNORECASE)

# Rejection codes whose cause needs the member's history (earlier visits, spend or refills), so they
# cannot be predicted from the line and its clinical text alone. Edit after reviewing the report.
# Definitions checked against the NPHIES adjudication-reason code system (portal.nphies.sa/ig):
#   AD-2-4 duplicate service/procedure code based on the date    CV-3-2 appropriate, but too frequent
#   CV-1-8 annual limit/sublimit exceeded                        CV-4-8 refill too soon
#   CV-1-9 consultation within the 14-day follow-up period       CV-3-1 benefit maximum for the period reached
#   CV-3-3 exceeds number of times per life                      CV-3-4 exceeds number of times per policy
#   CV-1-6 pre-existing condition not covered                    CV-1-7 pre-existing condition not disclosed
HISTORY_DEPENDENT_CODES: frozenset[str] = frozenset({
    "AD-2-4", "CV-3-2", "CV-1-8", "CV-4-8", "CV-1-9", "CV-3-1", "CV-3-3", "CV-3-4", "CV-1-6", "CV-1-7",
})

# Columns the model reads about the patient's clinical context. They are NaN in defect months.
CLINICAL_MODEL_COLUMNS: tuple[str, ...] = (
    "icd_primary", "icd_category", "icd_categories", "age", "chief_complains", "chief_len",
)


class ClaimsParseError(ValueError):
    """Raised when the input cannot be read safely."""


class DateOrderError(ClaimsParseError):
    """Raised when the dates mix day-first and month-first values."""


# --------------------------------------------------------------------------------------
# Small generic helpers
# --------------------------------------------------------------------------------------
_WS = re.compile(r"\s+")


def normalize_text(value: object) -> str:
    """Collapse runs of whitespace (including newlines) and strip. None/NaN become ''."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return ""
    return _WS.sub(" ", str(value)).strip()


def map_unique(series: pd.Series, func: Callable[[object], object]) -> pd.Series:
    """Apply `func` once per distinct value and map the result back (fast on repetitive columns)."""
    mapping = {u: func(u) for u in series.unique()}
    return series.map(mapping)


def map_unique_to_columns(
    series: pd.Series, func: Callable[[object], dict], columns: Sequence[str]
) -> pd.DataFrame:
    """Like map_unique, but `func` returns a dict and the result is one column per key."""
    uniques = series.unique()
    parsed = {u: func(u) for u in uniques}
    out = {col: series.map({u: p[col] for u, p in parsed.items()}) for col in columns}
    return pd.DataFrame(out, index=series.index)


def parse_number_series(series: pd.Series) -> pd.Series:
    """'1,354.97' -> 1354.97 ; '' or garbage -> NaN."""
    cleaned = series.str.replace(",", "", regex=False).str.strip()
    return pd.to_numeric(cleaned, errors="coerce")


def _nonempty(series: pd.Series) -> pd.Series:
    return series.str.strip().ne("")


# --------------------------------------------------------------------------------------
# Reading
# --------------------------------------------------------------------------------------
def read_raw(
    path: str,
    nrows: int | None = None,
    encoding: str = "utf-8-sig",
    allow_missing: bool = False,
) -> pd.DataFrame:
    """Read the CSV with every field kept as a string. Missing values become ''.

    A real CSV reader is used (not line splitting), so quoted fields with embedded newlines work.
    """
    df = pd.read_csv(
        path, dtype=str, keep_default_na=False, na_filter=False, nrows=nrows, encoding=encoding
    )
    df.columns = [str(c).strip() for c in df.columns]
    df = df.fillna("")  # truncated rows come back with NaN in the missing trailing fields

    missing = [c for c in RAW_COLUMNS if c not in df.columns]
    if missing:
        if not allow_missing:
            raise ClaimsParseError(
                f"Missing columns: {missing}. Found: {list(df.columns)}. "
                "Fix the header or pass allow_missing=True to fill them with empty values."
            )
        for col in missing:
            df[col] = ""
    return df


# --------------------------------------------------------------------------------------
# Dates
# --------------------------------------------------------------------------------------
_DATE_PARTS = re.compile(r"^\s*(\d{1,2})/(\d{1,2})/(\d{4})")


def detect_date_order(*series: pd.Series) -> dict:
    """Decide whether dates are month-first or day-first by looking for a part greater than 12.

    Returns {"order": "MDY" | "DMY" | "AMBIGUOUS" | "MIXED", "first_gt12", "second_gt12", "n_unique"}.
    """
    pooled = pd.Series(pd.unique(pd.concat(list(series), ignore_index=True).astype(str)))
    parts = pooled.str.extract(_DATE_PARTS).apply(pd.to_numeric, errors="coerce")
    first_gt12 = int((parts[0] > 12).sum())
    second_gt12 = int((parts[1] > 12).sum())
    if first_gt12 and second_gt12:
        order = "MIXED"
    elif first_gt12:
        order = "DMY"
    elif second_gt12:
        order = "MDY"
    else:
        order = "AMBIGUOUS"
    return {
        "order": order,
        "first_gt12": first_gt12,
        "second_gt12": second_gt12,
        "n_unique": int(parts[0].notna().sum()),
    }


def parse_datetime_series(series: pd.Series, order: str = "MDY") -> pd.Series:
    """Parse '4/1/2025 12:26:07 AM' (and two-digit-year '04/13/25 02:10 PM') style strings. Unparseable or empty values become NaT."""
    if order not in ("MDY", "DMY"):
        raise ValueError(f"order must be 'MDY' or 'DMY', got {order!r}")
    date_fmt = "%m/%d/%Y" if order == "MDY" else "%d/%m/%Y"
    short_fmt = date_fmt.replace("%Y", "%y")  # two-digit years, e.g. '04/13/25 02:10 PM' as typed or exported by Excel
    formats = [
        f"{fmt} %I:%M:%S %p" for fmt in (date_fmt, short_fmt)
    ] + [f"{fmt} %H:%M:%S" for fmt in (date_fmt, short_fmt)] + [
        f"{fmt} %I:%M %p" for fmt in (date_fmt, short_fmt)
    ] + [f"{fmt} %H:%M" for fmt in (date_fmt, short_fmt)] + [date_fmt, short_fmt]
    result = pd.Series(pd.NaT, index=series.index, dtype="datetime64[ns]")
    present = _nonempty(series)
    for fmt in formats:
        todo = result.isna() & present
        if not todo.any():
            break
        parsed = pd.to_datetime(series.where(todo), format=fmt, errors="coerce")
        result = result.fillna(parsed.astype("datetime64[ns]"))
    return result


# --------------------------------------------------------------------------------------
# Grade, SubRequest, company, payer, ICD
# --------------------------------------------------------------------------------------
_GRADE_CLASS = re.compile(r"\bCLASS\s+([A-Z0-9]+)\b")
_GRADE_COPAY = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_GRADE_CAP = re.compile(r"%\s*(?:UP\s*TO|-|–|—)?\s*(?:SAR\s*)?(\d[\d,]*(?:\.\d+)?)")
_GRADE_NIL = re.compile(r"\bNIL+\b")
_GRADE_ORDINAL = re.compile(r"\b(FIRST|SECOND|THIRD)\s+CLASS\b")
_GRADE_BARE_CLASS = re.compile(r"^[A-D]$")


def parse_grade(text: object) -> dict:
    """Split a Grade string into class, co-pay percent and cap (SAR).

    Handles: 'CLASS B   - 10%  - 100', '20% UP TO 100', 'CLASS A (20% - 100)', '20% UP TO 100 SAR'.
    `grade_parsed` is False when nothing could be extracted.
    """
    s = normalize_text(text).upper()
    grade_class = None
    m = _GRADE_CLASS.search(s)
    if m:
        grade_class = m.group(1)
    elif _GRADE_ORDINAL.search(s):
        grade_class = _GRADE_ORDINAL.search(s).group(1)
    elif _GRADE_BARE_CLASS.match(s):
        grade_class = s
    elif "VIP" in s:
        grade_class = "VIP"
    copay = _GRADE_COPAY.search(s)
    cap = _GRADE_CAP.search(s)
    nil = bool(_GRADE_NIL.search(s)) and not copay   # NIL = the member pays nothing: co-pay 0
    copay_pct = float(copay.group(1)) if copay else (0.0 if nil else np.nan)
    cap_sar = float(cap.group(1).replace(",", "")) if cap else np.nan
    return {
        "grade_class": grade_class,
        "copay_pct": copay_pct,
        "cap_sar": cap_sar,
        "grade_parsed": bool(grade_class or copay or cap or nil),
    }


def grade_key(parsed: dict) -> str:
    """Canonical categorical key of a parsed grade, e.g. 'A|20|100' (unknown parts are '-')."""
    def part(v: object) -> str:
        return "-" if v is None or (isinstance(v, float) and np.isnan(v)) else f"{v:g}" if isinstance(v, float) else str(v)
    return "|".join(part(parsed[k]) for k in ("grade_class", "copay_pct", "cap_sar"))


_SUBREQUEST = re.compile(r"^\s*(\d+)\s*-\s*([A-Za-z]+)\s*$")


def split_subrequest(series: pd.Series) -> pd.DataFrame:
    """'31518-OTH' -> request_group_id '31518', request_suffix 'OTH'. Non-matching -> NaN."""
    parts = series.str.extract(_SUBREQUEST)
    parts.columns = ["request_group_id", "request_suffix"]
    parts["request_suffix"] = parts["request_suffix"].str.upper()
    return parts


_COMPANY = re.compile(r"^(.*?)(?:\s+-\s+(\d+))?$")


def split_company(series: pd.Series) -> pd.DataFrame:
    """'NCCI - STC GROUP PARENTS - STC Main - 2633' -> name + policy id '2633'."""
    parts = series.str.extract(_COMPANY)
    parts.columns = ["company_name", "company_policy_id"]
    return parts


def payer_head(text: object) -> str:
    """First segment of CategoryName: 'TAWUNIYA - THE COOPERATIVE ...' -> 'TAWUNIYA'."""
    return normalize_text(text).upper().split(" - ", 1)[0]


_PAYER_RULES_COMPILED = tuple((re.compile(p), name) for p, name in PAYER_RULES)
_PARENTHETICAL = re.compile(r"\s*\([^)]*\)\s*")


def normalize_payer(text: object) -> str:
    """One canonical name per insurer, whatever suffix or spelling the export used.

    'AL-RAJHI COMPANY FOR COOPERATIVE INSURANCE (AL RAJHI TAKAFUL)' and the same name without the
    bracket both become 'AL RAJHI'. Used identically at training and inference time.
    """
    head = payer_head(text)
    for pattern, canonical in _PAYER_RULES_COMPILED:
        if pattern.search(head):
            return canonical
    return normalize_text(_PARENTHETICAL.sub(" ", head))


def payer_type(canonical: object) -> str:
    """'government', 'internal' (hospital accounts, charity) or 'commercial' for a canonical payer name."""
    return PAYER_TYPES.get(normalize_text(canonical), "commercial")


def has_rejection_wording(text: object) -> bool:
    """True when free text reads like a payer rejection reason."""
    return bool(_REJECTION_TEXT.search(normalize_text(text)))


def payer_is_mapped(text: object) -> bool:
    """True when a PAYER_RULES entry (not the fallback) produced the canonical name."""
    head = payer_head(text)
    return any(p.search(head) for p, _ in _PAYER_RULES_COMPILED)


def is_staff_policy(text: object) -> bool:
    """Staff plans ('BUPA- SGH STAFF POLICY') have their own pricing and rules."""
    return "STAFF POLICY" in normalize_text(text).upper()


_ICD_SPLIT = re.compile(r"[;,|\s]+")
_ICD_CATEGORY = re.compile(r"^[A-Z]\d[0-9A-Z]$")
_ICD_VALID = re.compile(r"^[A-TV-Z]\d[0-9A-Z](?:\.?[0-9A-Z]{1,4})?$")


def parse_icd(text: object) -> dict:
    """Split an ICDCODE cell into tokens. Returns count, primary code, 3-char category, validity."""
    s = normalize_text(text).upper()
    tokens = [t for t in _ICD_SPLIT.split(s) if t]
    primary = tokens[0] if tokens else ""
    categories = dict.fromkeys(t.replace(".", "")[:3] for t in tokens if _ICD_CATEGORY.match(t.replace(".", "")[:3]))
    return {
        "icd_categories": "|".join(categories) or None,  # every code counts: any of them can justify a service
        "n_icd": len(tokens),
        "icd_primary": primary,
        "icd_category": primary.replace(".", "")[:3],
        "icd_format_ok": bool(tokens) and all(_ICD_VALID.match(t) for t in tokens),
    }


_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_AGE_TOKEN = re.compile(r"(\d+(?:\.\d+)?)\s*([A-Z؀-ۿ]*)")
_YEAR, _MONTH, _WEEK, _DAY = 1.0, 1 / 12, 7 / 365.25, 1 / 365.25
AGE_UNIT_YEARS: dict[str, float] = {
    "": _YEAR, "Y": _YEAR, "YR": _YEAR, "YRS": _YEAR, "YEAR": _YEAR, "YEARS": _YEAR,
    "سنة": _YEAR, "سنه": _YEAR, "سنوات": _YEAR, "عام": _YEAR, "أعوام": _YEAR,
    "M": _MONTH, "MO": _MONTH, "MOS": _MONTH, "MON": _MONTH, "MONTH": _MONTH, "MONTHS": _MONTH,
    "شهر": _MONTH, "اشهر": _MONTH, "أشهر": _MONTH, "شهور": _MONTH,
    "W": _WEEK, "WK": _WEEK, "WKS": _WEEK, "WEEK": _WEEK, "WEEKS": _WEEK,
    "اسبوع": _WEEK, "أسبوع": _WEEK, "أسابيع": _WEEK, "اسابيع": _WEEK,
    "D": _DAY, "DAY": _DAY, "DAYS": _DAY, "يوم": _DAY, "ايام": _DAY, "أيام": _DAY,
}


def normalize_digits(text: object) -> str:
    """Arabic-Indic and Persian digits to ASCII digits."""
    return str(text).translate(_ARABIC_DIGITS)


def parse_age_years(text: object) -> float:
    """Age in years from the formats seen in hospital exports; NaN when it cannot be read safely.

    '34', '34 Years', '34Y', '5 Y 3 M' (5.25), '8 Months', '10 Days', '٣٤ سنة' are understood.
    A lone number followed by 'M' is ambiguous (months or male) and is NOT parsed; several numbers
    without units ('5 3 2', dates of birth) are NOT parsed either. Those show up in the shape profile.
    """
    s = normalize_digits(normalize_text(text)).upper()
    s = re.sub(r"(?<=[A-Z])\.", "", s)
    tokens = _AGE_TOKEN.findall(s)
    if not tokens or "-" in s:  # a minus sign means a negative number, a range or a date: never guess
        return float("nan")
    if len(tokens) == 1 and tokens[0][1] == "M":
        return float("nan")
    total, bare = 0.0, 0
    for number, unit in tokens:
        if unit not in AGE_UNIT_YEARS:
            return float("nan")
        bare += unit == ""
        total += float(number) * AGE_UNIT_YEARS[unit]
    if bare and len(tokens) > 1:
        return float("nan")
    return total


def value_shape(text: object, mask_letters: bool = False) -> str:
    """Non-identifying outline of a value: digit runs become '9' ('34 Years' -> '9 YEARS').

    With mask_letters, letter runs become 'A' too (ICD 'E11.9' -> 'A9.9'). Used to see which formats
    fail to parse, without printing the values themselves.
    """
    s = re.sub(r"\d+", "9", normalize_digits(normalize_text(text)).upper())
    return re.sub(r"[A-Z]+", "A", s) if mask_letters else s


# --------------------------------------------------------------------------------------
# Service names and duplicates
# --------------------------------------------------------------------------------------
_TRAILING_PAREN = re.compile(r"^(.*?)\s*\(([A-Z0-9]{2,8})\)\s*$")
_NON_WORD = re.compile(r"[\W_]+")


def _initialism(words: str) -> str:
    tokens = [t for t in _NON_WORD.split(words) if t]
    return "".join(t[0] for t in tokens) if len(tokens) >= 2 else ""


def canonical_service_name(name: object, aliases: dict[str, str] | None = None) -> str:
    """Canonical key for duplicate detection.

    - upper-case, punctuation removed, whitespace collapsed
    - a trailing '(ABC)' is dropped only when ABC is exactly the initialism of the words before it
      ('RANDOM BLOOD SUGAR(RBS)' -> 'RANDOM BLOOD SUGAR'); anything else is kept as words
    - then the explicit alias map is applied ('RBS' -> 'RANDOM BLOOD SUGAR')
    """
    aliases = SERVICE_ALIASES if aliases is None else aliases
    s = normalize_text(name).upper()
    m = _TRAILING_PAREN.match(s)
    if m and _initialism(m.group(1)) == m.group(2):
        s = m.group(1)
    s = _NON_WORD.sub(" ", s).strip()
    return aliases.get(s, s)


def find_acronym_alias_candidates(names: Iterable[str], aliases: dict[str, str] | None = None) -> list[tuple[str, str]]:
    """Pairs (ACRONYM, FULL NAME) where one service is named just 'ACRONYM' and another is
    'FULL NAME(ACRONYM)'. These are candidates for SERVICE_ALIASES, to be reviewed by a human."""
    aliases = SERVICE_ALIASES if aliases is None else aliases
    expansions: dict[str, set[str]] = {}
    bare: set[str] = set()
    for raw in names:
        s = normalize_text(raw).upper()
        m = _TRAILING_PAREN.match(s)
        if m:
            expansions.setdefault(m.group(2), set()).add(_NON_WORD.sub(" ", m.group(1)).strip())
        else:
            bare.add(_NON_WORD.sub(" ", s).strip())
    pairs = []
    for acronym, fulls in expansions.items():
        if acronym in bare and acronym not in aliases:
            pairs.extend((acronym, full) for full in sorted(fulls) if full)
    return sorted(pairs)


def learn_service_code_map(codes: pd.Series, canonical_names: pd.Series) -> dict[str, str]:
    """ServiceCode -> its most frequent canonical name (ties: alphabetical, so it is deterministic).

    Joins renamed services that kept their code. Save it with save_service_code_map and pass it back
    through clean_claims(service_map=...) at inference so both sides unify names the same way.
    """
    pairs = pd.DataFrame({"code": codes.to_numpy(), "name": canonical_names.to_numpy()})
    pairs = pairs[pairs["code"].ne("") & pairs["name"].ne("")]
    counts = pairs.groupby(["code", "name"]).size().reset_index(name="lines")
    counts = counts.sort_values(["code", "lines", "name"], ascending=[True, False, True])
    best = counts.drop_duplicates("code")
    return dict(zip(best["code"], best["name"]))


def apply_service_key(codes: pd.Series, canonical_names: pd.Series, mapping: dict[str, str]) -> pd.Series:
    """Unified service name: the code's mapped name when the code is known, else the canonical name."""
    mapped = codes.map(mapping)
    return mapped.where(mapped.notna(), canonical_names)


def save_service_code_map(mapping: dict[str, str], path: str) -> None:
    import json
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(mapping, fh, ensure_ascii=False, indent=0, sort_keys=True)


def load_service_code_map(path: str) -> dict[str, str]:
    import json
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


# --------------------------------------------------------------------------------------
# Reason text classification
# --------------------------------------------------------------------------------------
_PLACEHOLDER = re.compile(r"^(?:[\W_]*|N/?A|NIL|NONE|NULL)$", re.IGNORECASE)
_APPROVAL_BOILERPLATE = re.compile(r"^APPROVED\s+SUBJECT\s+TO\b", re.IGNORECASE)
_CHI_CODE = re.compile(r"\b([A-Z]{2,3}-\d{1,2}-\d{1,2})\b")
_GENERIC_NOT_JUSTIFIED = re.compile(r"^\W*NOT\s+(?:MEDICALLY\s+)?JUST\w*\W*$", re.IGNORECASE)


def normalize_remark(value: object) -> str:
    """Whitespace-collapsed remark without leading ':' / punctuation and surrounding quotes."""
    s = normalize_text(value)
    s = re.sub(r"^[\s:;,\-]+", "", s)
    return s.strip(" \"'")


def classify_text(value: object) -> str:
    """One of: empty, placeholder, approval_boilerplate, chi_code, generic_not_justified, free_text."""
    s = normalize_remark(value) if normalize_text(value) else ""
    raw = normalize_text(value)
    if not raw:
        return "empty"
    if _PLACEHOLDER.match(raw) or not s:
        return "placeholder"
    if _APPROVAL_BOILERPLATE.match(s):
        return "approval_boilerplate"
    if _CHI_CODE.search(s.upper()):
        return "chi_code"
    if _GENERIC_NOT_JUSTIFIED.match(s):
        return "generic_not_justified"
    return "free_text"


def extract_chi_codes(text: object) -> list[str]:
    """All distinct CHI-style codes in a text, in order of appearance.

    The export repeats the code ('MN-1-1; MN-1-1 - Service is not ...'), so duplicates are removed.
    """
    codes = _CHI_CODE.findall(normalize_text(text).upper())
    return list(dict.fromkeys(codes))


def reason_group(codes: Sequence[str], text: object = "") -> str:
    """Which part of the system can explain a cut line, first match in this order:

    history_dependent   needs the member's earlier visits/spend (HISTORY_DEPENDENT_CODES)
    medical_necessity   family MN
    documentation       family SE (history of present illness, results, ... missing)
    coverage_billing_admin  every other CHI family (CV, BE, AD, ...)
    free_text_only      a reason text without any CHI code
    no_reason           nothing usable
    A line with several codes lands in the first matching group; `chi_codes` keeps all of them.
    """
    if codes:
        if any(c in HISTORY_DEPENDENT_CODES for c in codes):
            return "history_dependent"
        families = {c.split("-", 1)[0] for c in codes}
        if "MN" in families:
            return "medical_necessity"
        if "SE" in families:
            return "documentation"
        return "coverage_billing_admin"
    return "free_text_only" if normalize_text(text) else "no_reason"


def reliable_months(
    flag: pd.Series, month: pd.Series, min_ratio: float = 0.5, min_rows: int = 200
) -> tuple[pd.Series, list[str]]:
    """Mark rows whose month looks like a capture/export defect for a boolean `flag` column.

    A month is a defect when its fill rate is below `min_ratio` x the median monthly fill rate (months
    with fewer than `min_rows` rows are too small to judge and are never flagged). Rows without a
    month are kept. Returns (reliable_mask, defect_months).
    """
    stats = pd.DataFrame({"f": flag.astype(float).to_numpy(), "m": month.to_numpy()}).dropna(subset=["m"])
    stats = stats.groupby("m")["f"].agg(["mean", "size"])
    judged = stats[stats["size"] >= min_rows]
    if judged.empty or judged["mean"].median() <= 0:
        return pd.Series(True, index=flag.index), []
    bad = judged.index[judged["mean"] < min_ratio * judged["mean"].median()].tolist()
    return ~month.isin(bad), [str(b) for b in bad]


def assign_time_split(
    month: pd.Series, defect: pd.Series, valid_months: int = 3, min_month_share: float = 0.1
) -> tuple[pd.Series, dict[str, list[str]]]:
    """Temporal split by month: train / valid / test_no_clinical / dropped.

    - dropped: no date, or a month with fewer than `min_month_share` x the median month's lines
      (partial months at the edge of the export).
    - test_no_clinical: months whose clinical fields are a data defect (they test the model without them).
    - valid: the last `valid_months` healthy months; train: the healthy months before them.
    Returns (split, {split name: months}).
    """
    sizes = month.value_counts()
    if sizes.empty:
        return pd.Series("dropped", index=month.index), {}
    small = set(sizes.index[sizes < min_month_share * sizes.median()])
    defect_months = set(month[defect & month.notna()].unique()) - small
    healthy = sorted(set(sizes.index) - small - defect_months)
    valid = set(healthy[-valid_months:]) if valid_months > 0 else set()
    train = set(healthy) - valid
    mapping = {m: "train" for m in train} | {m: "valid" for m in valid} | {m: "test_no_clinical" for m in defect_months}
    split = month.map(mapping).fillna("dropped")
    names = {"train": train, "valid": valid, "test_no_clinical": defect_months, "dropped": small}
    return split, {k: sorted(v) for k, v in names.items()}


# --------------------------------------------------------------------------------------
# Outcome / label derivation
# --------------------------------------------------------------------------------------
def _status_to_outcome(status: object) -> str:
    key = re.sub(r"[^A-Z]", "", normalize_text(status).upper())
    if key.startswith("PARTIAL"):
        return "approved_partial"
    if key.startswith("REJECT") or key.startswith("DENIED") or key.startswith("DECLINE"):
        return "rejected"
    if key.startswith("APPROV"):
        return "approved_full"
    return "unknown"


def outcome_from_status(status: pd.Series) -> pd.Series:
    """APPROVED -> approved_full, PARTIALLY APPROVED -> approved_partial, REJECTED -> rejected."""
    return map_unique(status, _status_to_outcome)


def outcome_from_amounts(
    request_amount: pd.Series, approved_amount: pd.Series,
    request_qty: pd.Series | None = None, approved_qty: pd.Series | None = None,
) -> pd.Series:
    """Outcome implied by money alone (the fallback when the status is missing); 'unknown' when the request amount is not positive.

    A lower approved amount is NOT a partial approval by itself: co-pay and contracted prices lower it too.
    A line counts as partial only when the approved quantity is lower than the requested one. Without quantities,
    a shortfall is read as a fully approved line with an adjusted amount (see `approved_reduced`).
    """
    usable = request_amount.gt(0) & approved_amount.notna()
    rejected = usable & approved_amount.le(AMOUNT_TOL / 2)
    if request_qty is None or approved_qty is None:
        qty_cut = pd.Series(False, index=request_amount.index)
    else:
        qty_cut = approved_qty.notna() & request_qty.gt(0) & (approved_qty < request_qty - 1e-9)
    partial = usable & ~rejected & qty_cut
    full = usable & ~rejected & ~partial
    values = np.select(
        [rejected, partial, full], ["rejected", "approved_partial", "approved_full"], default="unknown"
    )
    return pd.Series(values, index=request_amount.index)


def combine_outcomes(by_status: pd.Series, by_amounts: pd.Series, priority: str = "status") -> pd.Series:
    """Final outcome. `priority` says which source wins when both are known and disagree.

    Disagreements are never hidden: see the `status_amount_conflict` column.
    """
    if priority not in ("status", "amounts"):
        raise ValueError(f"priority must be 'status' or 'amounts', got {priority!r}")
    first, second = (by_status, by_amounts) if priority == "status" else (by_amounts, by_status)
    return pd.Series(np.where(first != "unknown", first, second), index=by_status.index)


# --------------------------------------------------------------------------------------
# Cleaning
# --------------------------------------------------------------------------------------
def _unparseable(raw: pd.Series, parsed: pd.Series) -> int:
    return int((_nonempty(raw) & parsed.isna()).sum())


def clean_claims(
    raw: pd.DataFrame,
    date_order: str | None = None,
    outcome_priority: str = "status",
    service_map: dict[str, str] | None = None,
    icd_min_ratio: float = 0.5,
    icd_min_month_rows: int = 200,
    valid_months: int = 3,
    split_min_month_share: float = 0.1,
    trust_clinical: bool = False,
) -> tuple[pd.DataFrame, dict]:
    """Turn the raw string frame into typed, normalized columns plus diagnostics.

    Returns (clean_df, issues). `issues` holds counts of values that were present but unparseable,
    the learned `service_code_map` and the months flagged as ICD capture defects.

    service_map: ServiceCode -> canonical name from an earlier run (pass it at inference so names are
        unified exactly as in training). When None it is learned from `raw`.
    icd_min_ratio / icd_min_month_rows: a month with at least `icd_min_month_rows` lines whose ICD fill
        rate is below `icd_min_ratio` x the median month is treated as a data defect (`icd_reliable`
        False), not as "doctors left the ICD empty".
    valid_months / split_min_month_share: see assign_time_split (`split` column).
    trust_clinical: inference only. Defect months are a property of the TRAINING export, not of a patient:
        when True the clinical fields the caller supplied are kept as they are and `clinical_defect` is
        False. A line without ICD or text still goes to the reduced model (see predict.route_lines).
    """
    if len(raw) == 0:
        raise ClaimsParseError("The file has a header but no data rows.")
    issues: dict = {"rows": int(len(raw)), "unparseable": {}}
    out = pd.DataFrame(index=raw.index)

    # ---- dates ---------------------------------------------------------------------------
    info = detect_date_order(raw["VisitDateTime"], raw["ServiceDate"], raw["LastApprovalDateTime"])
    if date_order is None:
        if info["order"] == "MIXED":
            raise DateOrderError(
                f"Dates mix day-first and month-first values ({info}). Check the export, "
                "or pass date_order='MDY' / 'DMY' to force one."
            )
        used = "DMY" if info["order"] == "DMY" else "MDY"
        info["assumed"] = info["order"] == "AMBIGUOUS"
    else:
        used = date_order.upper()
        info["assumed"] = False
    info["used"] = used
    issues["date_order"] = info

    out["visit_dt"] = parse_datetime_series(raw["VisitDateTime"], used)
    out["service_dt"] = parse_datetime_series(raw["ServiceDate"], used)
    out["decision_dt"] = parse_datetime_series(raw["LastApprovalDateTime"], used)
    for col, name in (("VisitDateTime", "visit_dt"), ("ServiceDate", "service_dt"),
                      ("LastApprovalDateTime", "decision_dt")):
        issues["unparseable"][col] = _unparseable(raw[col], out[name])

    out["visit_to_request_hours"] = (out["service_dt"] - out["visit_dt"]).dt.total_seconds() / 3600
    out["post_decision_minutes"] = (out["decision_dt"] - out["service_dt"]).dt.total_seconds() / 60

    # ---- amounts and quantities ----------------------------------------------------------
    for col, name in (("RequestQuantity", "request_qty"), ("RequestAmount", "request_amount"),
                      ("ApprovedQuantity", "approved_qty"), ("ApprovedAmount", "approved_amount")):
        out[name] = parse_number_series(raw[col])
        issues["unparseable"][col] = _unparseable(raw[col], out[name])
    out["qty_cut"] = (
        out["approved_qty"].notna() & out["request_qty"].gt(0)
        & (out["approved_qty"] < out["request_qty"] - 1e-9)
    )

    # ---- identifiers and categorical text ------------------------------------------------
    out["payer_text"] = map_unique(raw["CategoryName"], lambda v: normalize_text(v).upper())
    out["payer_head"] = map_unique(raw["CategoryName"], payer_head)
    out["payer"] = map_unique(raw["CategoryName"], normalize_payer)
    out["payer_mapped"] = map_unique(raw["CategoryName"], payer_is_mapped).astype(bool)
    out["is_staff_policy"] = map_unique(raw["CategoryName"], is_staff_policy).astype(bool)
    out["payer_type"] = map_unique(out["payer"], payer_type)
    company_text = map_unique(raw["CompanyName"], normalize_text)
    out = out.join(split_company(company_text))
    out["department"] = map_unique(raw["DoctorDepartmentName"], lambda v: normalize_text(v).upper())
    out["service_category"] = map_unique(raw["ServiceCategory"], lambda v: normalize_text(v).upper())
    out["service_code"] = map_unique(raw["ServiceCode"], normalize_text)
    out["service_name"] = map_unique(raw["ServiceName"], normalize_text)
    out["service_name_canonical"] = map_unique(raw["ServiceName"], canonical_service_name)
    if service_map is None:
        service_map = learn_service_code_map(out["service_code"], out["service_name_canonical"])
    issues["service_code_map"] = service_map
    out["service_key"] = apply_service_key(out["service_code"], out["service_name_canonical"], service_map)
    out["is_pharmacy"] = out["service_category"].eq("PHARMACY")

    sub = split_subrequest(raw["SubRequest"])
    out = out.join(sub)
    issues["unparseable"]["SubRequest"] = int((_nonempty(raw["SubRequest"]) & sub["request_group_id"].isna()).sum())
    # A prefix alone is not always one visit (about 3% of prefixes span several visit times), so the
    # visit time is part of the key used for duplicate detection.
    visit_stamp = out["visit_dt"].dt.strftime("%Y%m%d%H%M%S").fillna("")
    out["request_key"] = out["request_group_id"] + "|" + visit_stamp
    out["event_dt"] = out["service_dt"].fillna(out["visit_dt"])
    out["event_month"] = out["event_dt"].dt.strftime("%Y-%m")

    out["grade_text"] = map_unique(raw["Grade"], normalize_text)
    grade = map_unique_to_columns(
        raw["Grade"], parse_grade, ["grade_class", "copay_pct", "cap_sar", "grade_parsed"]
    )
    out = out.join(grade)
    out["grade_parsed"] = out["grade_parsed"].astype(bool)
    out["grade_key"] = map_unique(raw["Grade"], lambda v: grade_key(parse_grade(v)))
    issues["unparseable"]["Grade"] = int((_nonempty(raw["Grade"]) & ~out["grade_parsed"]).sum())

    # ---- clinical context ----------------------------------------------------------------
    out["age_text"] = map_unique(raw["Age"], normalize_text)
    age = map_unique(raw["Age"], parse_age_years).astype(float)
    issues["unparseable"]["Age"] = _unparseable(raw["Age"], age)
    out_of_range = age.notna() & ~age.between(0, 120)
    issues["age_out_of_range"] = int(out_of_range.sum())
    out["age"] = age.where(~out_of_range)
    out["has_age"] = out["age"].notna()

    out["icd_text"] = map_unique(raw["ICDCODE"], lambda v: normalize_text(v).upper())
    icd = map_unique_to_columns(raw["ICDCODE"], parse_icd, ["n_icd", "icd_primary", "icd_category", "icd_categories", "icd_format_ok"])
    out = out.join(icd)
    out["n_icd"] = out["n_icd"].astype(int)
    out["icd_format_ok"] = out["icd_format_ok"].astype(bool)
    out["has_icd"] = out["n_icd"].gt(0)
    out["icd_reliable"], issues["icd_defect_months"] = reliable_months(
        out["has_icd"], out["event_month"], min_ratio=icd_min_ratio, min_rows=icd_min_month_rows
    )

    chief = raw["ChiefComplains"].str.strip()
    out["chief_complains"] = chief
    out["chief_len"] = chief.str.len()
    out["has_text"] = out["chief_len"].gt(0)

    # ---- decision, label and reasons -----------------------------------------------------
    out["status"] = map_unique(raw["LastStatus"], lambda v: normalize_text(v).upper())
    issues["empty_status_rows"] = int(out["status"].eq("").sum())
    out["outcome_from_status"] = outcome_from_status(raw["LastStatus"])
    out["outcome_from_amounts"] = outcome_from_amounts(
        out["request_amount"], out["approved_amount"], out["request_qty"], out["approved_qty"]
    )
    # The label comes from the status. Approved < requested is NOT a conflict by itself: co-pay and
    # contracted prices reduce the approved amount of fully approved lines (see `approved_reduced`).
    # Only real contradictions are flagged and kept out of training.
    requested, approved = out["request_amount"], out["approved_amount"]
    priced = requested.gt(0) & approved.notna()
    from_status = out["outcome_from_status"]
    conflict_masks = [
        ("approved_zero_amount", from_status.eq("approved_full") & priced & approved.le(AMOUNT_TOL / 2)),
        ("partial_not_partial", from_status.eq("approved_partial") & priced
         & (approved.le(AMOUNT_TOL / 2) | (approved + AMOUNT_TOL >= requested))),
        ("rejected_with_money", from_status.eq("rejected") & priced & approved.gt(AMOUNT_TOL / 2)),
    ]
    out["conflict_type"] = np.select(
        [m.to_numpy() for _, m in conflict_masks], [name for name, _ in conflict_masks], default=""
    )
    out["status_amount_conflict"] = out["conflict_type"].ne("")
    out["approved_ratio"] = (approved / requested).where(requested.gt(0))
    out["outcome"] = combine_outcomes(out["outcome_from_status"], out["outcome_from_amounts"], outcome_priority)
    # Fully approved, but the approved amount is lower: co-pay or a contracted price, not a denial.
    out["approved_reduced"] = (
        out["outcome"].eq("approved_full") & priced & approved.gt(AMOUNT_TOL / 2) & (approved + AMOUNT_TOL < requested)
    )
    out["target_reject"] = out["outcome"].eq("rejected")
    out["target_any_cut"] = out["outcome"].isin(["rejected", "approved_partial"])

    out["rejection_reason_norm"] = map_unique(raw["rejection_reason"], normalize_remark)
    out["remarks_norm"] = map_unique(raw["LastApprovalStaffRemarks"], normalize_remark)
    out["rejection_reason_kind"] = map_unique(raw["rejection_reason"], classify_text)
    out["remarks_kind"] = map_unique(raw["LastApprovalStaffRemarks"], classify_text)

    # Reason text only for lines the payer cut or rejected. Remarks on fully approved lines are
    # request-level noise ("not justified" is copied onto approved lines of the same request).
    cut = out["outcome"].isin(["rejected", "approved_partial"])
    use_reason = cut & out["rejection_reason_kind"].isin(USABLE_REASON_KINDS)
    use_remarks = cut & ~use_reason & out["remarks_kind"].isin(USABLE_REASON_KINDS)
    out["reason_text"] = out["rejection_reason_norm"].where(use_reason, out["remarks_norm"].where(use_remarks))
    out["reason_source"] = np.select(
        [use_reason, use_remarks], ["rejection_reason", "remarks"], default="none"
    )
    out["chi_code"] = out["reason_text"].str.upper().str.extract(_CHI_CODE)[0]
    codes = map_unique(out["reason_text"], extract_chi_codes)
    out["chi_codes"] = codes.map(lambda c: "|".join(c))
    out["n_chi_codes"] = codes.map(len).astype(int)
    out["chi_family"] = out["chi_code"].map(lambda c: c.split("-", 1)[0] if isinstance(c, str) else np.nan)
    out["reason_group"] = np.where(
        cut, [reason_group(c, t) for c, t in zip(codes.tolist(), out["reason_text"].fillna("").tolist())], "not_cut"
    )

    # A fully approved line that still carries a CHI rejection code in `rejection_reason`: probably
    # rejected first and approved after an appeal (the status is the final one). Flagged, not trusted.
    out["stale_denial"] = out["outcome"].eq("approved_full") & out["rejection_reason_kind"].eq("chi_code")
    # Same idea without a code: an approved line whose rejection_reason still reads like a rejection
    # (older wording such as "not clinically indicated"). A separate class, kept apart from stale_denial.
    rejection_like = map_unique(raw["rejection_reason"], has_rejection_wording).astype(bool)
    out["stale_text"] = out["outcome"].eq("approved_full") & ~out["stale_denial"] & rejection_like

    # ---- flags ---------------------------------------------------------------------------
    flag = pd.Series(False, index=raw.index)
    for col in ("CategoryName", "CompanyName", "ServiceName", "ServiceCategory"):
        hit = map_unique(raw[col], lambda v: any(p in normalize_text(v).upper() for p in NON_INSURANCE_PATTERNS))
        flag = flag | hit.astype(bool)
    out["is_non_insurance"] = flag

    has_group = out["request_group_id"].notna()
    out["dup_code_in_request"] = (
        has_group & out["service_code"].ne("")
        & out.duplicated(subset=["request_key", "service_code"], keep=False)
    )
    out["dup_service_in_request"] = (
        has_group & out["service_key"].ne("")
        & out.duplicated(subset=["request_key", "service_key"], keep=False)
    )

    # ---- training eligibility (label quality; icd_reliable is the separate feature-quality flag) ----
    reasons = [
        ("unknown_outcome", out["outcome"].eq("unknown")),
        ("non_insurance", out["is_non_insurance"]),
        ("internal_payer", out["payer_type"].eq("internal")),
        ("status_amount_conflict", out["status_amount_conflict"]),
        ("stale_denial", out["stale_denial"]),
        ("stale_text", out["stale_text"]),
    ]
    out["exclude_reason"] = np.select([m.to_numpy() for _, m in reasons], [r for r, _ in reasons], default="")
    out["train_eligible"] = out["exclude_reason"].eq("")

    # ---- clinical defect months and the time split --------------------------------------------
    # In a defect month ICD, complaint text and age are missing for the export, not for the patient:
    # the model-facing clinical columns become NaN and `clinical_defect` says so. The has_* flags keep
    # what was observed (diagnostics); do not use them as features in defect months.
    out["clinical_defect"] = ~out["icd_reliable"] & (not trust_clinical)
    out["split"], issues["split_months"] = assign_time_split(
        out["event_month"], out["clinical_defect"], valid_months=valid_months, min_month_share=split_min_month_share
    )
    for col in CLINICAL_MODEL_COLUMNS:
        out[col] = out[col].where(~out["clinical_defect"])
    return out, issues


def save_clean(df: pd.DataFrame, path: str) -> str:
    """Save the cleaned frame; returns the path actually written.

    '.parquet' needs pyarrow or fastparquet. If neither is installed, the data is written as CSV next
    to the requested path (same name, '.csv' extension) instead of failing a finished run.
    """
    if path.lower().endswith(".parquet"):
        try:
            df.to_parquet(path, index=False)
            return path
        except ImportError:
            path = path[: -len(".parquet")] + ".csv"
    df.to_csv(path, index=False)
    return path


def load_claims(
    path: str,
    nrows: int | None = None,
    date_order: str | None = None,
    outcome_priority: str = "status",
    allow_missing: bool = False,
    encoding: str = "utf-8-sig",
    service_map: dict[str, str] | None = None,
) -> tuple[pd.DataFrame, dict]:
    """read_raw + clean_claims."""
    raw = read_raw(path, nrows=nrows, encoding=encoding, allow_missing=allow_missing)
    return clean_claims(raw, date_order=date_order, outcome_priority=outcome_priority, service_map=service_map)
