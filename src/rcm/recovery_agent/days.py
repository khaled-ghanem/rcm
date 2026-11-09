"""The inpatient days path (docs/recovery_change_plan.md C27): when a payer cuts days of a stay (ward or ICU days, the
length of stay), the answer is day by day. Only the denied days' own notes are asked for (the progress notes, vital
signs and medication record of those days: the one exception to "one paper per line"), and each denied day is argued
with a sentence of that day that shows the patient still needed hospital care: an intravenous medicine, oxygen, a fever
or unstable vital signs, a drain, close monitoring, or waiting for a procedure. The discharge summary alone is not asked
for these. The amount of each day is shown.

A day is found in the paper by its date (14/10/2026, 2026-10-14, 14 Oct 2026, 14/10) or by its number in the stay
("Day 4", "Hospital day 4", "D4", "اليوم 4"); every sentence after such a marker belongs to that day until the next one.
"""

from __future__ import annotations

import re
from contextlib import suppress
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from rcm.recovery_agent import sufficiency
from rcm.recovery_agent.router import iso

BED_DAY = re.compile(r"\b(BED|ROOM|WARD|ICU|CCU|NICU|PICU|HDU|ACCOMMODATION|ADMISSION DAY|PER DAY|DAILY CHARGE|"
                     r"INPATIENT DAY|STAY|LODGING)\b")
ACUTE = sufficiency.DETECT["acute_day"]  # hospital care that day (the pattern lives with the other readers)
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
DAY_NUMBER = re.compile(r"(?i)^\s*(?:hospital\s+)?(?:day|d)\s*[#:.-]?\s*(\d{1,2})\b|^\s*(?:اليوم|يوم)\s*(\d{1,2})")
DATE_MARK = (
    (re.compile(r"\b(20\d{2})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})[/.](\d{1,2})[/.](20\d{2})\b"), "dmy"),
    (re.compile(r"(?i)\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(20\d{2})\b"), "dmony"),
    (re.compile(r"^\s*(\d{1,2})[/.](\d{1,2})\b(?![/.]\d)"), "dm"),
)


@dataclass(frozen=True)
class Day:
    number: int  # the day of the stay, 1 = the admission day
    on: date


def is_bed_day(category: str, name: str) -> bool:
    return bool(BED_DAY.search(f"{category or ''} {name or ''}".upper()))


def denied_days(service_date: date, quantity: float, approved_qty: float | None, details: dict | None) -> list[Day]:
    """The days the payer did not pay: the last ones of the stay (payers approve the first days and cut the end)."""
    total = int(round(quantity or 0))
    paid = int(round(approved_qty or 0))
    if total <= 0 or paid >= total:
        return []
    start = service_date
    raw = (details or {}).get("admission_date")
    if raw:
        with suppress(ValueError):  # an unreadable admission date: the service date starts the stay
            start = date.fromisoformat(str(raw)[:10])
    return [Day(n, start + timedelta(days=n - 1)) for n in range(paid + 1, total + 1)]


def _marks(line: str, year: int) -> tuple[int | None, date | None]:
    """The day number or the date a line of the notes starts (or carries), if any."""
    m = DAY_NUMBER.search(line)
    if m:
        return int(m.group(1) or m.group(2)), None
    for rx, how in DATE_MARK:
        m = rx.search(line)
        if not m:
            continue
        try:
            if how == "ymd":
                return None, date(int(m[1]), int(m[2]), int(m[3]))
            if how == "dmy":
                return None, date(int(m[3]), int(m[2]), int(m[1]))
            if how == "dmony":
                return None, date(int(m[3]), MONTHS.index(m[2][:3].lower()) + 1, int(m[1]))
            return None, date(year, int(m[2]), int(m[1]))
        except ValueError:
            continue
    return None, None


def blocks(sections: list[tuple[str, str]], days: list[Day]) -> dict[int, list[tuple[str, str]]]:
    """The sentences of each denied day, by the markers in the notes."""
    wanted = {d.number: d for d in days}
    by_date = {d.on: d.number for d in days}
    year = days[0].on.year if days else date.today().year
    out: dict[int, list[tuple[str, str]]] = {n: [] for n in wanted}
    for ref, text in sections:
        current: int | None = None
        for line in (text or "").splitlines():
            number, on = _marks(line, year)
            if number is not None or on is not None:
                current = number if number is not None else by_date.get(on) if on is not None else None
                if current is not None and current not in wanted:
                    current = None
            if current is None or not line.strip():
                continue
            out[current] += [(ref, s) for _r, s in sufficiency.sentences([(ref, line)])]
    return out


def assess(sections: list[tuple[str, str]], days: list[Day], kind: str = "acute_day") -> list[dict[str, Any]]:
    """Each denied day with the sentence of that day that shows acute care (verbatim), or nothing found. `kind`
    "icu_care": an intensive-care day, argued only by intensive care (a ward-level sentence does not answer it)."""
    found = blocks(sections, days)
    icu = sufficiency.DETECT["icu_care"]
    patterns = (icu,) if kind == "icu_care" else (ACUTE, icu)  # intensive care is hospital care too
    out = []
    for d in days:
        hit = next(((ref, s) for ref, s in found.get(d.number, [])
                    if any(sufficiency._affirmed(rx, s) for rx in patterns)), None)
        out.append({"day": d.number, "date": d.on.isoformat(), "kind": kind, "status": "met" if hit else "not_found",
                    "quote": hit[1][:sufficiency.QUOTE_CHARS] if hit else None, "section": hit[0] if hit else None,
                    "seen": bool(found.get(d.number))})
    return out


def justification(i: sufficiency.Item, rows: list[dict[str, Any]], unit: float, title: str,
                  regulation: dict | None = None) -> dict[str, str]:
    """Day by day: each denied day, the sentence of that day that shows the patient still needed hospital care, and the
    day's amount (English, Arabic)."""
    en = [f"Re-adjudication request: claim {i.claim_ref}, item {i.seq} ({i.service_name}), {len(rows)} day(s) not paid "
          f"({i.code or '-'}).", f"Day by day, from the attached notes ({title}):"]
    ar = [f"طلب إعادة تقييم: المطالبة {i.claim_ref}، البند {i.seq} ({iso(i.service_name)})، {len(rows)} يوم غير مدفوع "
          f"({i.code or '-'}).", f"يومًا بيوم، من الملاحظات المرفقة ({iso(title)}):"]
    for r in rows:
        en.append(f"- Day {r['day']} ({r['date']}), SAR {unit:.2f}: \"{r['quote']}\" [{title}, {r['section']}]")
        ar.append(f"- اليوم {r['day']} ({r['date']})، {unit:.2f} ريال: «{iso(r['quote'])}» [{iso(title)}، {r['section']}]")
    if regulation:
        en.append(f"The supporting notes are provided under article {regulation['ref']} of the CHI Executive Regulation.")
        ar.append(f"وتُقدَّم الملاحظات المؤيدة استنادًا إلى المادة {regulation['ref']} من اللائحة التنفيذية لنظام الضمان الصحي التعاوني.")
    en.append(f"Kindly re-adjudicate item {i.seq} and pay SAR {unit * len(rows):.2f}.")
    ar.append(f"نرجو إعادة تقييم البند {i.seq} وصرف {unit * len(rows):.2f} ريال.")
    return {"en": "\n".join(en), "ar": "\n".join(ar)}


def cdi_query(i: sufficiency.Item, rows: list[dict[str, Any]], title: str) -> dict[str, str]:
    """The question to the treating doctor: which denied days the notes do not show acute care for."""
    open_days = [r for r in rows if r["status"] != "met"]
    days_en = ", ".join(f"day {r['day']} ({r['date']})" for r in open_days)
    days_ar = "، ".join(f"اليوم {r['day']} ({r['date']})" for r in open_days)
    if rows and rows[0].get("kind") == "icu_care":
        return _icu_query(i, rows, title, days_en, days_ar)
    en = [f"Documentation query: claim {i.claim_ref}, item {i.seq} ({i.service_name}): the payer did not pay "
          f"{len(rows)} day(s) of the stay ({i.code or '-'}).",
          f"The notes provided ({title}) do not show why the patient still needed hospital care on: {days_en}.",
          "If the patient received intravenous medicines, oxygen, close monitoring, or was waiting for a procedure on "
          "those days, please add a dated addendum for each day, marked as an addendum. If not, please say so: nothing "
          "will be sent to the payer for those days."]
    ar = [f"استفسار توثيق: المطالبة {i.claim_ref}، البند {i.seq} ({iso(i.service_name)}): لم تدفع شركة التأمين "
          f"{len(rows)} يوم من التنويم ({i.code or '-'}).",
          f"الملاحظات المقدَّمة ({iso(title)}) لا تبيّن سبب حاجة المريض إلى البقاء في المستشفى في: {days_ar}.",
          "إن كان المريض قد تلقى أدوية وريدية أو أكسجين أو مراقبة مستمرة أو كان ينتظر إجراءً في تلك الأيام، فأضف ملحقًا "
          "مؤرخًا لكل يوم يوضح أنه ملحق. وإن لم يكن فاذكر ذلك صراحةً: لن يُرسل شيء لشركة التأمين عن تلك الأيام."]
    return {"en": "\n".join(en), "ar": "\n".join(ar)}


def _icu_query(i: sufficiency.Item, rows: list[dict[str, Any]], title: str, days_en: str, days_ar: str) -> dict[str, str]:
    en = [f"Documentation query: claim {i.claim_ref}, item {i.seq} ({i.service_name}): the payer did not pay "
          f"{len(rows)} intensive-care day(s) as such ({i.code or '-'}).",
          f"The notes provided ({title}) do not show intensive care on: {days_en}.",
          "If the patient needed a drug to support the blood pressure, breathing support (a ventilator, BiPAP or "
          "high-flow oxygen), a titrated infusion or hourly neurological checks on those days, please add a dated "
          "addendum for each day, marked as an addendum. If not, please say so: those days will not be argued as "
          "intensive care."]
    ar = [f"استفسار توثيق: المطالبة {i.claim_ref}، البند {i.seq} ({iso(i.service_name)}): لم تدفع شركة التأمين "
          f"{len(rows)} يوم عناية مركزة بصفتها هذه ({i.code or '-'}).",
          f"الملاحظات المقدَّمة ({iso(title)}) لا تبيّن رعاية مركزة في: {days_ar}.",
          "إن احتاج المريض في تلك الأيام دواءً لدعم ضغط الدم، أو دعمًا للتنفس (جهاز تنفس صناعي أو BiPAP أو أكسجين عالي "
          "التدفق)، أو تسريبًا يُعاير، أو فحصًا عصبيًا كل ساعة، فأضف ملحقًا مؤرخًا لكل يوم يوضح أنه ملحق. وإن لم يكن "
          "فاذكر ذلك صراحةً: لن تُطلب تلك الأيام بصفتها عناية مركزة."]
    return {"en": "\n".join(en), "ar": "\n".join(ar)}
