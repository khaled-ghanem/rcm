"""The treating doctor answers from a link, with no sign-in (docs/recovery_change_plan.md C9, C35, C43, C44).

The claims physician presses "ask the doctor" on a clinical line whose paper does not answer the payer. A link and a
PIN are made: the physician sends them by hand at first (two messages, the link's text carrying no patient data), and
the doctor opens a card on the phone that shows the minimum of the visit (sex, age, record number, department, date,
payer, the denied service and amount, the doctor's own short note) and ONE question built from what is missing.

**Balanced choices** (compliant-query practice, AHIMA / ACDIS): each missing criterion is asked as present (with the
finding in the doctor's words, and a value where it is a number) / absent / not assessed at the visit / other; never a
list of findings to agree to. "None of these was assessed" closes the question.

**The addendum is written only from the doctor's choices and words**: a template marked as a late entry to the visit
of <date>, signed <today>, nothing added; every number, date and code in it must come from the doctor's answer or the
claim (the agent's own token check). It reaches the payer only after the claims physician takes it, confirming it was
copied into the hospital's medical record (the "copy into the EMR" step), when it is read like any other paper.

**Security**: the token and the PIN are kept only as HMACs; the PIN locks after five wrong tries; the link expires after
72 hours and answers once; every step is audited. One-time codes by SMS come with a provider (later).
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any

from rcm.recovery_agent.router import CRITERIA
from rcm.recovery_agent.verify import tokens

LINK_HOURS = 72
MAX_TRIES = 5
OVERDUE_HOURS = 48  # unanswered this long: the escalation bar turns red (C41)
PIN_DIGITS = 6
CHOICES = ("present", "absent", "not_assessed", "other")
NUMERIC = {"vitals", "results", "duration"}  # criteria whose finding is a value or a duration
NOTE_CHARS = 700  # the doctor's own note on the card: a short excerpt, not the record
# the late entry, one sentence per criterion the doctor said was present, in words the paper reader recognises
SENTENCES = {
    "complaint": "The patient presented with {v}.",
    "duration": "The complaint had been present for {v}.",
    "red_flags": "Red flag at the visit: {v}.",
    "exam": "On examination at the visit: {v}.",
    "vitals": "Vital signs at the visit: {v}.",
    "results": "An abnormal result called for it: {v}.",
    "failed_treatment": "Treatment already tried without improvement: {v}.",
    "indication": "{service} was ordered because {v}.",
    "diagnosis": "Assessment: {v}.",
    "history": "History of {v}.",
    "plan": "Plan: {v}.",
    "admission": "The patient was admitted because {v}.",
    "change": "Since the last one: {v}.",
    "acute_day": "Hospital care that day: {v}.",
    "tooth": "Tooth treated: {v}.",
    "dental_finding": "Finding on the tooth: {v}.",
    "infection": "Signs of a bacterial infection: {v}.",
    "icu_care": "Intensive care that day: {v}.",
}
SENTENCES_AR = {
    "complaint": "حضر المريض بـ {v}.", "duration": "استمرت الشكوى {v}.", "red_flags": "علامة خطورة في الزيارة: {v}.",
    "exam": "بالفحص في الزيارة: {v}.", "vitals": "العلامات الحيوية في الزيارة: {v}.",
    "results": "نتيجة غير طبيعية استدعتها: {v}.", "failed_treatment": "علاج جُرِّب دون تحسن: {v}.",
    "indication": "طُلبت {service} بسبب {v}.", "diagnosis": "التقييم: {v}.", "history": "سوابق: {v}.",
    "plan": "الخطة: {v}.", "admission": "أُدخل المريض بسبب {v}.", "change": "منذ المرة السابقة: {v}.",
    "acute_day": "الرعاية في المستشفى ذلك اليوم: {v}.",
    "tooth": "السن المعالَج: {v}.", "dental_finding": "الموجود في السن: {v}.",
    "infection": "دلائل العدوى البكتيرية: {v}.", "icu_care": "الرعاية المركزة ذلك اليوم: {v}.",
}


class LinkError(ValueError):
    """The link cannot be used (expired, answered, locked) or the answer is not one (the message says which)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def new_token() -> str:
    return secrets.token_urlsafe(24)


def new_pin() -> str:
    return "".join(secrets.choice("0123456789") for _ in range(PIN_DIGITS))


def token_hash(token: str, secret: str) -> str:
    return hmac.new(f"{secret}:ask-link".encode(), token.encode(), hashlib.sha256).hexdigest()


def pin_hash(pin: str, token_digest: str, secret: str) -> str:
    return hmac.new(f"{secret}:ask-pin:{token_digest}".encode(), pin.encode(), hashlib.sha256).hexdigest()


def pin_ok(pin: str, stored: str, token_digest: str, secret: str) -> bool:
    return hmac.compare_digest(pin_hash((pin or "").strip(), token_digest, secret), stored)


def state(status: str, expires_at: datetime, now: datetime | None = None) -> str:
    """What the link is now: open | answered | used | closed | revoked | locked | expired."""
    now = now or datetime.now(UTC)
    when = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
    if status == "open" and when <= now:
        return "expired"
    return status


def questions(missing: list[dict[str, Any]], days: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """One question per missing criterion (C35): its words, whether its finding is a value, and the balanced choices.
    For the denied days of a stay (C27), one per day."""
    if days:
        return [{"key": f"acute_day:{d['day']}", "type": "acute_day", "day": d["day"], "date": d["date"],
                 "icu": d.get("kind") == "icu_care",
                 "en": (f"Day {d['day']} ({d['date']}): what intensive care did the patient receive that day?"
                        if d.get("kind") == "icu_care" else
                        f"Day {d['day']} ({d['date']}): why did the patient still need hospital care that day?"),
                 "ar": (f"اليوم {d['day']} ({d['date']}): ما الرعاية المركزة التي تلقاها المريض ذلك اليوم؟"
                        if d.get("kind") == "icu_care" else
                        f"اليوم {d['day']} ({d['date']}): لماذا احتاج المريض للبقاء في المستشفى ذلك اليوم؟"),
                 "numeric": False, "choices": list(CHOICES)} for d in days]
    out = []
    for m in missing:
        kind = m.get("type") or m.get("key")
        if kind not in CRITERIA:
            continue
        out.append({"key": m.get("key") or kind, "type": kind, "en": m.get("en") or CRITERIA[kind].en,
                    "ar": m.get("ar") or CRITERIA[kind].ar, "numeric": kind in NUMERIC, "choices": list(CHOICES)})
    return out


def card(visit: dict[str, Any], note: str | None, asked: list[dict[str, Any]]) -> dict[str, Any]:
    """What the doctor sees: the minimum of the visit, their own short note, the question."""
    excerpt = (note or "").strip()
    if len(excerpt) > NOTE_CHARS:
        excerpt = excerpt[:NOTE_CHARS].rsplit(" ", 1)[0] + " ..."
    return {"visit": visit, "note": excerpt or None, "questions": asked}


def message(url: str) -> dict[str, str]:
    """The text the physician sends with the link: no patient, no service, no claim (C9)."""
    return {"en": f"Teriaq: a documentation question from the claims physician about one of your visits. Open: {url} "
                  "(the PIN comes in a separate message; the link works once, for 72 hours).",
            "ar": f"ترياق: سؤال توثيق من طبيب التأمين عن إحدى زياراتك. افتح: {url} "
                  "(الرقم السري في رسالة منفصلة؛ يعمل الرابط مرة واحدة لمدة 72 ساعة)."}


def clean_answers(asked: list[dict[str, Any]], answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The doctor's answer, checked against the card: a known question, a known choice, the finding in their words
    when present (and a value where the criterion is one), at most one answer per question."""
    by_key = {q["key"]: q for q in asked}
    out: dict[str, dict[str, Any]] = {}
    for a in answers:
        q = by_key.get(str(a.get("key")))
        choice = a.get("choice")
        if q is None or choice not in CHOICES:
            raise LinkError("invalid_answer", "Each answer names a question of the card and one of its choices")
        words = " ".join(str(a.get("words") or "").split())[:500]
        value = " ".join(str(a.get("value") or "").split())[:80]
        if choice in ("present", "other") and not words:
            raise LinkError("invalid_answer", f"{q['en']}: please write what was found")
        out[q["key"]] = {"key": q["key"], "type": q["type"], "choice": choice, "words": words, "value": value,
                         "day": q.get("day"), "date": q.get("date"), "icu": bool(q.get("icu"))}
    return list(out.values())


def addendum(visit: dict[str, Any], answers: list[dict[str, Any]], words: str, doctor: str | None,
             today: date | None = None) -> dict[str, str] | None:
    """The late entry, from the doctor's choices and words only (English for the payer, Arabic for the physician to
    read); None when nothing present was recorded."""
    today = today or datetime.now(UTC).date()
    service = visit.get("service") or "The service"
    who = (doctor or "the treating doctor").strip()
    head_en = (f"Addendum (late entry) to the visit of {visit.get('date')}, written on {today.isoformat()} by {who} "
               "from the doctor's own answers.")
    head_ar = (f"ملحق (قيد لاحق) لزيارة {visit.get('date')}، كُتب في {today.isoformat()} بواسطة {who} من إجابات الطبيب "
               "نفسه.")
    en, ar = [head_en], [head_ar]
    for a in answers:
        if a["choice"] == "present":
            v = a["words"] + (f" ({a['value']})" if a.get("value") else "")
            if a["type"] == "acute_day":
                care_en, care_ar = (("intensive care that day", "الرعاية المركزة ذلك اليوم") if a.get("icu")
                                    else ("hospital care that day", "الرعاية في المستشفى ذلك اليوم"))
                en.append(f"Day {a['day']} ({a['date']}): {care_en}: {v}.")
                ar.append(f"اليوم {a['day']} ({a['date']}): {care_ar}: {v}.")
                continue
            en.append(SENTENCES[a["type"]].format(v=v, service=service))
            ar.append(SENTENCES_AR[a["type"]].format(v=v, service=service))
        elif a["choice"] == "absent":
            label = CRITERIA[a["type"]].en if a["type"] in CRITERIA else a["type"]
            en.append(f"Assessed at the visit and not present: {label}.")
            ar.append(f"قُيِّم في الزيارة ولم يكن موجودًا: {CRITERIA[a['type']].ar if a['type'] in CRITERIA else label}.")
        elif a["choice"] == "other":
            en.append(f"The doctor adds: {a['words']}.")
            ar.append(f"يضيف الطبيب: {a['words']}.")
    if words:
        en.append(f"The doctor's note: {words}.")
        ar.append(f"ملاحظة الطبيب: {words}.")
    if not any(a["choice"] == "present" for a in answers):
        return None
    en.append(f"Signed as a late entry on {today.isoformat()}.")
    ar.append(f"وُقِّع كقيد لاحق في {today.isoformat()}.")
    return {"en": "\n".join(en), "ar": "\n".join(ar)}


def unsupported(text: str, visit: dict[str, Any], answers: list[dict[str, Any]], words: str, doctor: str | None,
                today: date) -> list[str]:
    """Numbers, dates and codes of the addendum that neither the doctor's answer nor the claim holds (empty = fine)."""
    pool = " ".join([str(visit.get(k) or "") for k in ("date", "service", "service_code")] + [today.isoformat(), words,
                    doctor or ""] + [f"{a['words']} {a.get('value') or ''} {a.get('day') or ''} {a.get('date') or ''}"
                                     for a in answers])
    return [t for t in tokens(text) if t not in pool]


def expires(now: datetime | None = None) -> datetime:
    return (now or datetime.now(UTC)) + timedelta(hours=LINK_HOURS)


def hours_open(created_at: datetime, now: datetime | None = None) -> float:
    now = now or datetime.now(UTC)
    when = created_at if created_at.tzinfo else created_at.replace(tzinfo=UTC)
    return round((now - when).total_seconds() / 3600, 1)
