"""An organization's way of writing to payers (backlog 16, C19): a style guide the administrator keeps, applied to every
letter the agent drafts for that organization, and proposals for it learned from the letters people edited.

**What a guide holds.** A salutation and a closing per language, and lines to leave out: for every payer, or for one
payer ("BUPA does not want the settlement-center sentence"). A guide only adds fixed words and removes whole lines, so
a letter it shapes stays inside what the verifier accepts; its words may not carry numbers or codes (they would be
statements the evidence does not hold).

**Versions.** draft -> active, like a criteria card: the administrator writes or edits a draft and activates it; the
previous active version retires. A proposal learned from edits is a suggestion the administrator adds to a draft.

**Learning, never silent.** When people edit a letter before approving it (or apply a change from the chat), the
agent's own wording is kept beside theirs (`letter_en_agent`). A line people removed from at least three letters to the
same payer is proposed as "leave this line out for that payer"; nothing changes until the administrator accepts it.
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from rcm.db.models import AuditLog
from rcm.db.world_models import RecoveryPackage, StyleGuide

TEXT_KEYS = ("salutation_en", "salutation_ar", "closing_en", "closing_ar")
MAX_TEXT = 400
MIN_REPEATS = 3  # a line removed from this many letters to one payer is proposed
DIGITS = re.compile(r"[0-9٠-٩]")
MARK = re.compile(r"\s*\[\d{1,3}\]")


class StyleError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def clean(body: dict[str, Any]) -> dict[str, Any]:
    """A guide's body as stored: its texts (no digits), the phrases whose lines are left out, per payer too."""
    out: dict[str, Any] = {}
    for key in TEXT_KEYS:
        text = " ".join(str(body.get(key) or "").split())[:MAX_TEXT]
        if DIGITS.search(text):
            raise StyleError("invalid_style", "A salutation or closing may not hold numbers: they would be statements "
                                              "the evidence does not support")
        out[key] = text

    def phrases(raw: Any) -> list[str]:
        items = [" ".join(str(p).split())[:120] for p in (raw or []) if str(p).strip()]
        if any(len(p) < 4 for p in items):
            raise StyleError("invalid_style", "A phrase to leave out needs at least four characters")
        return sorted(set(items))[:50]

    out["drop"] = phrases(body.get("drop"))
    out["payers"] = {str(p).upper()[:100]: {"drop": phrases(v.get("drop") if isinstance(v, dict) else v)}
                     for p, v in (body.get("payers") or {}).items() if str(p).strip()}
    return out


def active(db: Session, tenant: str) -> dict[str, Any] | None:
    row = db.scalar(select(StyleGuide).where(StyleGuide.tenant_id == tenant, StyleGuide.status == "active")
                    .order_by(StyleGuide.number.desc()))
    return dict(row.body) if row is not None else None


def versions(db: Session, tenant: str) -> list[dict[str, Any]]:
    return [{"number": v.number, "status": v.status, "body": v.body, "created_by": v.created_by,
             "created_at": v.created_at, "activated_by": v.activated_by, "activated_at": v.activated_at}
            for v in db.scalars(select(StyleGuide).where(StyleGuide.tenant_id == tenant)
                                .order_by(StyleGuide.number.desc()))]


def save_draft(db: Session, tenant: str, body: dict[str, Any], user: str) -> dict[str, Any]:
    """A new draft (or the open draft replaced): the administrator's words, checked."""
    cleaned = clean(body)
    draft = db.scalar(select(StyleGuide).where(StyleGuide.tenant_id == tenant, StyleGuide.status == "draft"))
    if draft is None:
        number = (db.scalar(select(func.max(StyleGuide.number)).where(StyleGuide.tenant_id == tenant)) or 0) + 1
        draft = StyleGuide(tenant_id=tenant, number=number, status="draft", body=cleaned, created_by=user)
        db.add(draft)
    else:
        draft.body, draft.created_by, draft.created_at = cleaned, user, datetime.now(UTC)
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="style_draft_saved", object_type="style_guide",
                    object_id=str(draft.number)))
    db.commit()
    return {"number": draft.number, "status": draft.status, "body": draft.body}


def activate(db: Session, tenant: str, number: int, user: str) -> dict[str, Any]:
    row = db.scalar(select(StyleGuide).where(StyleGuide.tenant_id == tenant, StyleGuide.number == number))
    if row is None:
        raise StyleError("not_found", "No such version")
    if row.status != "draft":
        raise StyleError("lifecycle", "Only a draft can be activated")
    for old in db.scalars(select(StyleGuide).where(StyleGuide.tenant_id == tenant, StyleGuide.status == "active")):
        old.status = "retired"
    row.status, row.activated_by, row.activated_at = "active", user, datetime.now(UTC)
    db.add(AuditLog(tenant_id=tenant, user_id=user, action="style_activated", object_type="style_guide",
                    object_id=str(number)))
    db.commit()
    return {"number": number, "status": "active"}


def _norm(line: str) -> str:
    return " ".join(MARK.sub("", line).lower().split())


def _left_out(line: str, phrases: list[str]) -> bool:
    text = _norm(line)
    return any(_norm(p) in text for p in phrases)


def apply(letter: str, guide: dict[str, Any] | None, payer: str, lang: str) -> str:
    """The letter shaped by the guide: lines holding a phrase to leave out removed (the evidence list kept whole, so
    the numbers in the text still point at it), the salutation first and the closing last."""
    if not guide or not letter:
        return letter
    phrases = list(guide.get("drop") or []) + list(((guide.get("payers") or {}).get(payer.upper()) or {}).get("drop") or [])
    lines = letter.split("\n")
    evidence_at = next((i for i, x in enumerate(lines) if x.strip() in ("Evidence:", "الأدلة:")), len(lines))
    kept = [x for i, x in enumerate(lines) if i >= evidence_at or not (phrases and _left_out(x, phrases))]
    text = "\n".join(kept).strip()
    salutation, closing = guide.get(f"salutation_{lang}") or "", guide.get(f"closing_{lang}") or ""
    return "\n\n".join(p for p in (salutation, text, closing) if p)


def suggestions(db: Session, tenant: str) -> list[dict[str, Any]]:
    """Lines people removed from at least three letters to the same payer: proposed as "leave out for that payer"."""
    removed: Counter[tuple[str, str]] = Counter()
    sample: dict[tuple[str, str], str] = {}
    for row in db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                        RecoveryPackage.status.in_(("approved", "sent")))):
        body = row.body or {}
        for lang in ("en", "ar"):
            agent, final = body.get(f"letter_{lang}_agent"), body.get(f"letter_{lang}")
            if not agent or agent == final:
                continue
            kept = {_norm(x) for x in (final or "").split("\n")}
            for line in agent.split("\n"):
                norm = _norm(line)
                if len(norm) >= 20 and norm not in kept and not norm.startswith(("evidence", "الأدلة")):
                    key = ((row.payer or "").upper(), norm[:80])
                    removed[key] += 1
                    sample.setdefault(key, MARK.sub("", line).strip()[:120])
    return [{"payer": payer, "drop": sample[(payer, key)], "letters": n}
            for (payer, key), n in removed.most_common() if n >= MIN_REPEATS and payer]
