"""The appeal letter for one case: a draft a person reviews, never sent by the system.

Evidence in (a closed set of facts from the case, no patient data), letter out. The wording comes from the local model
when one runs here (rcm.services.llm_engine), is checked by the same deterministic verifier as the advice (language, numbers and codes only from the
evidence, no promises, no links), and falls back to a fixed template whenever the model is off, fails or is rejected.
The template is also what the person sees without a key, so the section works from day one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from rcm.advice.llm import LlmClient, LlmError
from rcm.advice.verifier import Rejected, verify_texts
from rcm.logging import get_logger
from rcm.outcomes.words import WORDS, label

log = get_logger(__name__)
SOURCE_LLM, SOURCE_TEMPLATE = "llm", "template"
MAX_SUBJECT, MAX_BODY = 150, 2200
LANGUAGE_NAME = {"en": "English", "ar": "Arabic"}


@dataclass(frozen=True)
class Letter:
    source: str
    subject: str
    body: str
    model: str | None = None
    fallback_reason: str | None = None
    enclosures: list[str] = field(default_factory=list)


def _money(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".") if value % 1 else f"{int(value):,}"


def letter_evidence(case: dict, lang: str) -> dict:
    """The facts the letter may use. Names in `lang` when the file has them; no patient field exists in a case."""
    ar = lang == "ar"
    services = (case.get("services_ar") if ar and case.get("services_ar") else case["services"]) or []
    reason_text = (case.get("reason_text_ar") if ar and case.get("reason_text_ar") else case.get("reason_text")) or ""
    return {
        "lang": lang,
        "payer": (case.get("payer_ar") if ar and case.get("payer_ar") else case["payer"]) or "",
        "request_id": case.get("request_id") or "",
        "service_date": case.get("service_date") or "",
        "decision_date": case.get("decision_date") or "",
        "lines": case["lines"],
        "services": list(services),
        "amount_denied": _money(case["amount_denied"]),
        "currency": WORDS[lang]["currency"],
        "reason_group": label(lang, "reason_group", case["reason_group"]),
        "reason_codes": [case["reason_code"]] if case.get("reason_code") else [],
        "reason_text": reason_text,
        "documents": [label(lang, "checklist", k) for k in case["checklist"]],
    }


TEMPLATE = {
    "en": {
        "subject": "Request for reconsideration - claim {request}",
        "intro": "Dear {payer} Claims Review Team,",
        "body": (
            "We request reconsideration of claim {request} ({services}), service date {date}, {lines} line(s), "
            "with a rejected amount of {amount} {currency}. The decision gives the reason: {reason}."
        ),
        "closing": "We have attached the documents listed below and kindly ask you to review the claim again.",
        "enclosures": "Enclosures:",
        "sign": "Sincerely,\n[Name and title]\n[Hospital name]",
    },
    "ar": {
        "subject": "طلب إعادة النظر في المطالبة {request}",
        "intro": "السادة فريق مراجعة المطالبات في {payer}،",
        "body": (
            "نطلب إعادة النظر في المطالبة {request} ({services}) بتاريخ الخدمة {date} وعدد البنود {lines}، "
            "والمبلغ المرفوض {amount} {currency}. وقد ورد سبب القرار كما يلي: {reason}."
        ),
        "closing": "أرفقنا المستندات المبينة أدناه، ونرجو التكرم بمراجعة المطالبة مرة أخرى.",
        "enclosures": "المرفقات:",
        "sign": "وتفضلوا بقبول فائق الاحترام،\n[الاسم والمسمى الوظيفي]\n[اسم المستشفى]",
    },
}


def template_letter(evidence: dict, reason: str | None = None) -> Letter:
    t = TEMPLATE[evidence["lang"]]
    reason_text = evidence["reason_text"] or (evidence["reason_codes"][0] if evidence["reason_codes"] else evidence["reason_group"])
    codes = f" ({', '.join(evidence['reason_codes'])})" if evidence["reason_codes"] and evidence["reason_text"] else ""
    fill = {
        "request": evidence["request_id"] or "-", "payer": evidence["payer"] or "-", "services": "، ".join(evidence["services"]) if evidence["lang"] == "ar" else ", ".join(evidence["services"]),
        "date": evidence["service_date"] or "-", "lines": evidence["lines"], "amount": evidence["amount_denied"],
        "currency": evidence["currency"], "reason": reason_text + codes,
    }
    body = "\n\n".join([t["intro"].format(**fill), t["body"].format(**fill), t["closing"],
                        t["enclosures"] + "\n" + "\n".join(f"- {d}" for d in evidence["documents"]), t["sign"]])
    return Letter(SOURCE_TEMPLATE, t["subject"].format(**fill), body, None, reason, list(evidence["documents"]))


WRITER_SYSTEM = """You help a hospital's revenue-cycle team draft an appeal letter to an insurer about one denied claim.
You are given EVIDENCE about the case as JSON. Write a short, formal, polite letter using only that evidence.

Rules:
- Use only facts in the EVIDENCE. Never invent codes, numbers, dates, policies, clinical facts or names.
- Do not mention patients and do not ask for personal data. Do not add links or contact details.
- Never promise or predict the insurer's decision. Ask for reconsideration; say what is attached (EVIDENCE.documents).
- Leave the signature as the placeholders [Name and title] and [Hospital name] (in Arabic: [الاسم والمسمى الوظيفي] and [اسم المستشفى]).
- Write in the language named in EVIDENCE.lang.
- Answer with JSON only: {"subject": string (max 150 chars), "body": string (max 2200 chars, paragraphs separated by blank lines)}."""


def parse_letter(raw: str) -> tuple[str, str]:
    try:
        data = json.loads(raw)
    except ValueError:
        raise Rejected("not json") from None
    subject, body = (data.get("subject"), data.get("body")) if isinstance(data, dict) else (None, None)
    if not isinstance(subject, str) or not isinstance(body, str) or not subject.strip() or not body.strip():
        raise Rejected("bad shape")
    if len(subject) > MAX_SUBJECT or len(body) > MAX_BODY:
        raise Rejected("too long")
    return subject.strip(), body.strip()


class AppealService:
    def __init__(self, client: LlmClient | None) -> None:
        self.client = client

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def draft(self, case: dict, lang: str) -> Letter:
        evidence = letter_evidence(case, lang)
        if self.client is None:
            return template_letter(evidence, "llm_disabled")
        prompt = "EVIDENCE:\n" + json.dumps(evidence, ensure_ascii=False, indent=1) + f"\n\nWrite the letter in {LANGUAGE_NAME[lang]}."
        try:
            subject, body = parse_letter(self.client.generate_json(WRITER_SYSTEM, prompt))
            verify_texts([subject, body], evidence)
        except (LlmError, Rejected) as exc:
            log.warning("letter fell back: %s", exc)
            return template_letter(evidence, str(exc))
        return Letter(SOURCE_LLM, subject, body, self.client.model, None, list(evidence["documents"]))
