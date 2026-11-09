"""Talking to the agent about a package (backlog 16), instead of a review note: "remove point 5", "remove the paragraph
about the settlement center", "check that the approval was valid on the service date", "make it shorter".

Three kinds of message, in this order:
1. **A command the rules understand** (remove a numbered point, remove the lines about something): done at once, no
   model; the agent answers with the changed letter as a proposal.
2. **A question**: answered from the package's own evidence, with the evidence's number and words; when the evidence
   does not hold it, the answer says so ("not found"), never a guess.
3. **Anything else is a rewording**, done by the language model in the background (it is slow on a CPU): the model gets
   the letter, the evidence, the organization's style guide and the request, and returns new letters.

**Nothing changes by itself.** Every change is a proposal the person applies or dismisses; applying checks the letter
again with the verifier (`verify.supported`: no number, date or code the evidence and the claim do not hold), and only a
draft package can change. The agent's own first wording is kept beside the person's (`letter_*_agent`), which is what
the style guide learns from (rcm.recovery_agent.style). The messages are kept encrypted with the package's tenant.
"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from rcm.advice.llm import UNTRUSTED, LlmClient, LlmError, data_block, json_text
from rcm.db.models import AuditLog
from rcm.db.world_models import Claim, RecoveryChat, RecoveryPackage
from rcm.logging import get_logger
from rcm.recovery_agent import style
from rcm.recovery_agent.verify import supported

log = get_logger(__name__)
MAX_TEXT = 1000
REMOVE_POINT = re.compile(r"(?:احذف|احذفي|شيل|امسح|اشطب|remove|delete|drop)\s+(?:ال)?(?:بند|نقطة|نقطه|دليل|مرجع|point|"
                          r"item|reference|evidence)?\s*(?:رقم|number|no\.?|#)?\s*\[?(\d{1,2})\]?\s*$", re.I)
REMOVE_ABOUT = re.compile(r"(?:احذف|شيل|امسح|اشطب|remove|delete|drop)\s+(?:the\s+)?(?:ال)?(?:فقرة|فقره|سطر|جملة|جمله|"
                          r"paragraph|line|sentence|part)s?\s+(?:about\s+|on\s+|عن\s+|بتاعة\s+|بتاع\s+|الخاصة\s+ب)?(.{3,80})$",
                          re.I)
QUESTION = re.compile(r"^(?:اتأكد|تأكد|اتاكد|تاكد|هل|فين|أين|اين|ايه|ما|check|verify|confirm|is|are|does|did|was|"
                      r"where|what|which)\b|[?؟]\s*$", re.I)
SYNONYMS = {  # Arabic words of a question -> the English words the evidence summaries use
    "موافقة": "approval authorization", "الموافقة": "approval authorization", "عقد": "contract", "العقد": "contract",
    "سعر": "price", "السعر": "price", "تاريخ": "date", "التاريخ": "date", "لائحة": "regulation article",
    "اللائحة": "regulation article", "تغطية": "coverage policy", "التغطية": "coverage policy", "وثيقة": "policy",
    "مستند": "document", "ملاحظة": "note document", "سارية": "valid", "صالحة": "valid", "رفض": "denied denial",
}
REWRITE_SYSTEM = (
    "You edit an appeal letter a hospital sends to a health insurer, as the hospital's staff ask. Keep every statement "
    "as it is unless asked to remove it; never add a fact, number, date, code, name or promise that is not in the letter "
    "or the evidence given. Keep the [n] evidence markers of the statements you keep. Return both languages. " + UNTRUSTED)
REWRITE_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["letter_en", "letter_ar"],
                  "properties": {"letter_en": {"type": "string"}, "letter_ar": {"type": "string"}}}


class ChatError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _package(db: Session, tenant: str, package_id: int) -> RecoveryPackage:
    row = db.get(RecoveryPackage, package_id)
    if row is None or row.tenant_id != tenant:
        raise ChatError("not_found", "No such package")
    return row


def _row(m: RecoveryChat) -> dict[str, Any]:
    return {"id": m.id, "role": m.role, "status": m.status, "created_by": m.created_by, "created_at": m.created_at,
            **(m.body or {})}


def history(db: Session, tenant: str, package_id: int) -> list[dict[str, Any]]:
    _package(db, tenant, package_id)
    return [_row(m) for m in db.scalars(select(RecoveryChat).where(RecoveryChat.tenant_id == tenant,
                                                                   RecoveryChat.package_id == package_id)
                                        .order_by(RecoveryChat.id))]


# ---- what the rules do ---------------------------------------------------------------------------------------------------
def _without_point(letter: str, n: int) -> str:
    """The letter with evidence point n gone: its line in the evidence list, and its [n] marker in the text."""
    lines = [x for x in letter.split("\n") if not re.match(rf"\s*\[{n}\]\s", x)]
    return re.sub(rf"\s*\[{n}\]", "", "\n".join(lines))


def _without_lines(letter: str, about: str) -> tuple[str, int]:
    words = [w for w in re.findall(r"\w{3,}", about.lower())]
    if not words:
        return letter, 0
    lines = letter.split("\n")
    evidence_at = next((i for i, x in enumerate(lines) if x.strip() in ("Evidence:", "الأدلة:")), len(lines))
    kept, gone = [], 0
    for i, x in enumerate(lines):
        low = x.lower()
        if i < evidence_at and x.strip() and all(w in low for w in words):
            gone += 1
            continue
        kept.append(x)
    return "\n".join(kept), gone


def _answer(question: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """The evidence that answers a question, by the words they share (the question's Arabic words read in English too)."""
    asked = set(re.findall(r"\w{3,}", question.lower()))
    for w in list(asked):
        asked |= set(SYNONYMS.get(w, "").split())
    asked -= {"the", "and", "that", "this", "was", "with", "for", "check", "verify", "اتأكد", "تأكد", "هل", "من", "على"}
    scored = []
    for n, e in enumerate(evidence, start=1):
        text = f"{e.get('kind', '')} {e.get('summary', '')}".lower()
        hits = sum(1 for w in asked if w in text)
        if hits:
            scored.append((hits, n, e))
    scored.sort(key=lambda x: (-x[0], x[1]))
    found = [{"id": e["id"], "n": n, "summary": e.get("summary", "")} for _h, n, e in scored[:3]]
    if not found:
        return {"text_en": "Not found in this package's evidence: the agent cannot confirm it.",
                "text_ar": "غير موجود في أدلة هذه الحزمة: لا يستطيع الوكيل تأكيده.", "evidence": []}
    return {"text_en": "From the package's evidence:", "text_ar": "من أدلة الحزمة:", "evidence": found}


def post(sessions: sessionmaker[Session], tenant: str, package_id: int, user: str, text: str,
         model: bool) -> tuple[dict[str, Any], bool]:
    """The person's message and the agent's answer (a proposal, an answer, or a rewording queued for the model).
    Returns (the agent's message, whether the model must now run on it)."""
    text = " ".join((text or "").split())[:MAX_TEXT]
    if not text:
        raise ChatError("invalid_request", "Write what the agent should do")
    with sessions() as db:
        row = _package(db, tenant, package_id)
        body = row.body or {}
        db.add(RecoveryChat(tenant_id=tenant, package_id=package_id, role="person", body={"text": text}, created_by=user))
        answer: dict[str, Any]
        status, run = "done", False
        if m := REMOVE_POINT.search(text):
            n = int(m.group(1))
            if not re.search(rf"\[{n}\]", body.get("letter_en", "") + body.get("letter_ar", "")):
                answer = {"kind": "command", "text_en": f"The letter has no point [{n}].",
                          "text_ar": f"لا يحتوي الخطاب على النقطة [{n}]."}
            else:
                cited = list(body.get("citations") or [])
                answer = {"kind": "command", "text_en": f"Point [{n}] removed (its evidence line and its mentions).",
                          "text_ar": f"حُذفت النقطة [{n}] (سطر دليلها والإشارات إليها).",
                          "proposal": {"letter_en": _without_point(body.get("letter_en", ""), n),
                                       "letter_ar": _without_point(body.get("letter_ar", ""), n),
                                       "citations": [c for i, c in enumerate(cited, start=1) if i != n]}}
                status = "proposed"
        elif m := REMOVE_ABOUT.search(text):
            en, gone_en = _without_lines(body.get("letter_en", ""), m.group(1))
            ar, gone_ar = _without_lines(body.get("letter_ar", ""), m.group(1))
            if gone_en + gone_ar == 0:
                answer = {"kind": "command", "text_en": "No line of the letter mentions that.",
                          "text_ar": "لا يوجد سطر في الخطاب يذكر ذلك."}
            else:
                answer = {"kind": "command", "text_en": f"{gone_en + gone_ar} line(s) removed.",
                          "text_ar": f"حُذف {gone_en + gone_ar} سطر.", "proposal": {"letter_en": en, "letter_ar": ar}}
                status = "proposed"
        elif QUESTION.search(text):
            answer = {"kind": "answer", **_answer(text, list(body.get("evidence") or []))}
        elif not model:
            answer = {"kind": "answer", "text_en": "Rewording needs the language model, which is not set up here; the "
                      "commands (remove a point, remove the lines about something) and questions still work.",
                      "text_ar": "إعادة الصياغة تحتاج إلى النموذج اللغوي، وهو غير مُعدّ هنا؛ وتعمل الأوامر (احذف نقطة، "
                      "احذف الأسطر عن موضوع) والأسئلة."}
        else:
            answer = {"kind": "rewrite", "request": text, "text_en": "Rewording…", "text_ar": "جارٍ إعادة الصياغة…"}
            status, run = "working", True
        msg = RecoveryChat(tenant_id=tenant, package_id=package_id, role="agent", body=answer, status=status,
                           created_by="agent")
        db.add(msg)
        db.commit()
        return _row(msg), run


def rewrite(sessions: sessionmaker[Session], tenant: str, message_id: int, client: LlmClient) -> None:
    """The model's rewording of the letter (in the background); kept as a proposal only when the verifier passes it."""
    with sessions() as db:
        msg = db.get(RecoveryChat, message_id)
        if msg is None or msg.tenant_id != tenant or msg.status != "working":
            return
        row = _package(db, tenant, msg.package_id)
        body, request = dict(row.body or {}), (msg.body or {}).get("request", "")
        guide = style.active(db, tenant)
        facts = _facts(db, tenant, row.claim_ref)
    evidence = "\n".join(f"[{i}] {e.get('summary', '')}" for i, e in enumerate(body.get("evidence") or [], start=1))
    prompt = (f"The letter in English:\n{data_block(body.get('letter_en', ''))}\n\nThe letter in Arabic:\n"
              f"{data_block(body.get('letter_ar', ''))}\n\nThe evidence:\n{data_block(evidence)}\n\n"
              f"The organization's style guide: {json.dumps(guide or {}, ensure_ascii=False)}\n\n"
              f"What the staff ask:\n{data_block(request)}")
    result: dict[str, Any]
    try:
        out = json.loads(json_text(client.generate_json(REWRITE_SYSTEM, prompt, REWRITE_SCHEMA)))
        en, ar = str(out.get("letter_en") or ""), str(out.get("letter_ar") or "")
        bad = sorted(set(supported(en, body, facts) + supported(ar, body, facts)))
        if not en or not ar:
            raise ValueError("empty")
        if bad:
            result = {"status": "failed", "text_en": "The model's version stated what the evidence does not hold ("
                      f"{', '.join(bad[:6])}); it was not kept. Try a narrower request.",
                      "text_ar": f"ذكرت صياغة النموذج ما لا تحمله الأدلة ({'، '.join(bad[:6])})، فلم تُحفظ. جرّب طلبًا أضيق."}
        else:
            result = {"status": "proposed", "text_en": "Reworded: check it, then apply it.",
                      "text_ar": "أُعيدت الصياغة: راجعها ثم طبّقها.", "proposal": {"letter_en": en, "letter_ar": ar}}
    except (LlmError, ValueError, TypeError, json.JSONDecodeError) as exc:
        log.warning("chat rewrite failed: %s", type(exc).__name__)
        result = {"status": "failed", "text_en": "The model could not reword it this time.",
                  "text_ar": "تعذّرت إعادة الصياغة هذه المرة."}
    with sessions() as db:
        msg = db.get(RecoveryChat, message_id)
        if msg is None:
            return
        status = result.pop("status")
        msg.body, msg.status = {**(msg.body or {}), **result}, status
        db.commit()


def _facts(db: Session, tenant: str, claim_ref: str) -> dict[str, Any]:
    claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant, Claim.claim_ref == claim_ref))
    if claim is None:
        return {"claim_ref": claim_ref}
    return {"claim_ref": claim.claim_ref, "payer": claim.payer, "service_date": claim.service_date,
            "submitted_on": claim.submitted_on}


def decide(db: Session, tenant: str, message_id: int, user: str, action: str) -> dict[str, Any]:
    """Apply a proposal to the draft package (checked again) or dismiss it."""
    msg = db.get(RecoveryChat, message_id)
    if msg is None or msg.tenant_id != tenant or msg.role != "agent":
        raise ChatError("not_found", "No such message")
    if msg.status != "proposed":
        raise ChatError("chat_state", "Only a proposed change can be applied or dismissed")
    if action == "dismiss":
        msg.status = "dismissed"
        db.commit()
        return _row(msg)
    row = _package(db, tenant, msg.package_id)
    if row.status != "draft":
        raise ChatError("chat_state", "Only a draft package can change")
    proposal = (msg.body or {}).get("proposal") or {}
    body = dict(row.body or {})
    facts = _facts(db, tenant, row.claim_ref)
    for lang in ("en", "ar"):
        text = proposal.get(f"letter_{lang}")
        if text is None:
            continue
        bad = supported(text, body, facts)
        if bad:
            raise ChatError("unsupported", f"The change states what the evidence does not hold: {', '.join(sorted(set(bad))[:8])}")
        body.setdefault(f"letter_{lang}_agent", body.get(f"letter_{lang}", ""))
        body[f"letter_{lang}"] = text
    if "citations" in proposal:
        body["citations"] = proposal["citations"]
    row.body = body
    msg.status = "applied"
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="recovery_chat_applied", object_type="recovery_package",
                    object_id=str(row.id), detail={"message": message_id, "kind": (msg.body or {}).get("kind")}))
    db.commit()
    return _row(msg)
