"""The claims physician's desk and the measures around it (docs/services/recovery.md, C8, C9, C41, C44, C47, C49,
C50, C51).

* **Questions to the treating doctors** (C9, C35, C43): a link and a PIN per question, the doctor's answer kept with the
  addendum built from it, then taken by the claims physician (the addendum read like any paper) or closed (the doctor
  says it was not assessed: the physician confirms the denial was right). The doctors' directory fills itself the
  first time a doctor is asked (C44).
* **The escalation bar** (C41): open clinical lines by the hours left of the 15 days; a question unanswered for 48 hours
  turns red; the medical director's report per department.
* **The reviewer's labels** (C51): in a supervised pilot, the physician's verdict beside the reviewer's on each line.
* **The scorecard** (C47, with C12 / C45): per category, what Teriaq prepared and the hospital sent, answered and won;
  the share sent inside the 15 days; how fast packages were approved and doctors answered; the reviewer's agreement.
* **The prevention report** (C50): where the denials start, by team, department, and (for the physicians and the
  administrator) by treating doctor.
* **The validation month** (C49): its payers and dates, the backtest's baseline, and the deletion of everything the
  organization uploaded when it does not subscribe.
"""

from __future__ import annotations

import io
import statistics
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.batch import storage
from rcm.batch.excel import sanitize_cell
from rcm.config import get_settings
from rcm.db.crypto import encrypting
from rcm.db.models import AuditLog, Tenant
from rcm.db.world_models import (
    ApprovalLink,
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    ClaimPayment,
    Clinician,
    ClinicianLink,
    Member,
    PayerCriterion,
    PriorAuthorization,
    RecoveryLineState,
    RecoveryPackage,
    RecoveryResolution,
    ReviewerLabel,
    UploadProfile,
    WorkEvent,
)
from rcm.recovery_agent import links, outcomes, reviewer, triage
from rcm.recovery_agent.service import RecoveryService
from rcm.world.mechanisms import ROUTE_DISPUTE
from rcm.world.official import RESPONSE_DAYS

ESCALATE_DAYS = 3  # a clinical line whose answer is due within this many days joins the escalation bar
CATEGORIES = ("fast_cash", "clinical", "contract")
LABELS = ("agree", "ask", "valid")


class DeskError(ValueError):
    """What the desk cannot do with this line or link (the code names it for the app)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _aware(when: datetime | None) -> datetime | None:
    return when if when is None or when.tzinfo else when.replace(tzinfo=UTC)


# ---- the lines, as the desk shows them now ------------------------------------------------------------------------------
def with_queries(rows: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """Each line's doctor question as it stands this hour: open / answered / expired ..., how long it has been open,
    and whether it is overdue (48 hours unanswered). The cached rows are copied, never changed."""
    now = now or datetime.now(UTC)
    out = []
    for r in rows:
        q = r.get("query")
        if q:
            st = links.state(q["status"], _aware(q["expires_at"]) or now, now)
            hours = links.hours_open(_aware(q["created_at"]) or now, now)
            q = {**q, "state": st, "hours_open": hours, "overdue": st == "open" and hours >= links.OVERDUE_HOURS}
            r = {**r, "query": q}
        out.append(r)
    return out


def hours_left(row: dict[str, Any], now: datetime | None = None) -> float | None:
    """Hours to the end of the day the answer is due (art. 90-13's 15 days), or None."""
    if not row.get("deadline"):
        return None
    now = now or datetime.now(UTC)
    end = datetime.combine(row["deadline"], datetime.max.time(), tzinfo=UTC)
    return round((end - now).total_seconds() / 3600, 1)


def escalation(rows: list[dict[str, Any]], now: datetime | None = None) -> list[dict[str, Any]]:
    """The clinical lines still open whose answer is due within ESCALATE_DAYS or whose doctor has not answered for 48
    hours: overdue questions first, then the least time left (C41)."""
    out = []
    for r in rows:
        if r.get("queue") != triage.PHYSICIAN or triage.view_of(r) not in ("ready", "document"):
            continue
        left = hours_left(r, now)
        overdue = bool((r.get("query") or {}).get("overdue"))
        if overdue or (left is not None and left <= ESCALATE_DAYS * 24):
            out.append({**r, "hours_left": left})
    return sorted(out, key=lambda r: (not (r.get("query") or {}).get("overdue"),
                                      r["hours_left"] if r["hours_left"] is not None else 1e9))


DIRECTOR = {
    "en": {"sheets": ("By department", "Lines"), "department": "Department", "pending": "Questions waiting",
           "overdue": "Unanswered over 48 h", "lines": "Clinical lines open", "at_risk": "Money at risk (SAR)",
           "claim": "Claim", "item": "Item", "service": "Service", "doctor": "Treating doctor", "code": "Code",
           "amount": "Denied (SAR)", "hours_left": "Hours left", "asked": "Asked", "hours_open": "Hours open"},
    "ar": {"sheets": ("حسب القسم", "البنود"), "department": "القسم", "pending": "أسئلة تنتظر",
           "overdue": "دون رد أكثر من 48 ساعة", "lines": "بنود سريرية مفتوحة", "at_risk": "المبلغ المعرض (ريال)",
           "claim": "المطالبة", "item": "البند", "service": "الخدمة", "doctor": "الطبيب المعالج", "code": "الرمز",
           "amount": "المرفوض (ريال)", "hours_left": "الساعات المتبقية", "asked": "سُئل", "hours_open": "ساعات الانتظار"},
}


def director_report(rows: list[dict[str, Any]], lang: str = "en", now: datetime | None = None) -> bytes:
    """The medical director's report (C41): per department, the questions waiting, those unanswered for 48 hours, the
    clinical lines open and the money at risk; then the lines, least time left first."""
    w = DIRECTOR["ar" if lang == "ar" else "en"]
    open_rows = [r for r in rows if r.get("queue") == triage.PHYSICIAN and triage.view_of(r) in ("ready", "document")]
    by_dept: dict[str, dict[str, Any]] = defaultdict(lambda: {"pending": 0, "overdue": 0, "lines": 0, "at_risk": 0.0})
    for r in open_rows:
        d = by_dept[r.get("department") or "-"]
        q = r.get("query") or {}
        d["lines"] += 1
        d["at_risk"] = round(d["at_risk"] + r["at_stake"], 2)
        if q.get("state") == "open":
            d["pending"] += 1
            d["overdue"] += int(bool(q.get("overdue")))
    summary = pd.DataFrame([{"department": k, **v} for k, v in sorted(by_dept.items(), key=lambda kv: -kv[1]["at_risk"])],
                           columns=["department", "pending", "overdue", "lines", "at_risk"])
    detail = pd.DataFrame([{
        "claim": r["claim_ref"], "item": r["item_seq"], "department": r.get("department") or "",
        "service": f"{r['service_code']} {r['service_name']}".strip(), "doctor": r.get("doctor") or "",
        "code": r.get("code") or "", "amount": r["at_stake"], "hours_left": hours_left(r, now),
        "asked": (r.get("query") or {}).get("state") or "", "hours_open": (r.get("query") or {}).get("hours_open")}
        for r in sorted(open_rows, key=lambda r: hours_left(r, now) or 1e9)],
        columns=["claim", "item", "department", "service", "doctor", "code", "amount", "hours_left", "asked", "hours_open"])
    return _book(w, (summary, detail), lang)


def _book(words: dict[str, Any], frames: tuple[pd.DataFrame, ...], lang: str) -> bytes:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for name, frame in zip(words["sheets"], frames, strict=True):
            frame.map(sanitize_cell).rename(columns={k: v for k, v in words.items() if isinstance(v, str)}).to_excel(
                writer, index=False, sheet_name=name)
            if lang == "ar":
                writer.sheets[name].sheet_view.rightToLeft = True
    return buffer.getvalue()


# ---- the doctors and their questions -----------------------------------------------------------------------------------
def clinicians(db: Session, tenant: str) -> list[dict[str, Any]]:
    counts = Counter(db.scalars(select(ClinicianLink.clinician_id).where(ClinicianLink.tenant_id == tenant)))
    return [{"id": c.id, "name": c.name, "department": c.department, "channel": c.channel, "active": c.active,
             "has_contact": bool(c.contact), "questions": counts.get(c.id, 0)}
            for c in db.scalars(select(Clinician).where(Clinician.tenant_id == tenant).order_by(Clinician.name))]


def _clinician(db: Session, tenant: str, user: str, clinician_id: int | None, new: dict[str, Any] | None,
               doctor: str | None, department: str | None) -> Clinician | None:
    """The doctor asked: one of the directory, a new one, or the claim's treating doctor (added the first time)."""
    if clinician_id is not None:
        row = db.get(Clinician, clinician_id)
        if row is None or row.tenant_id != tenant:
            raise DeskError("not_found", "No such doctor in your directory")
        return row
    name = ((new or {}).get("name") or doctor or "").strip()
    if not name:
        return None
    row = db.scalar(select(Clinician).where(Clinician.tenant_id == tenant, Clinician.name == name[:200]))
    if row is None:
        contact = {k: str(v).strip() for k, v in (new or {}).items() if k in ("phone", "email") and v}
        row = Clinician(tenant_id=tenant, name=name[:200], department=((new or {}).get("department") or department or None),
                        contact=contact or None, created_by=user)
        db.add(row)
        db.flush()
    return row


def _asked(row: dict[str, Any]) -> list[dict[str, Any]]:
    """The question for the line: the reviewer's missing criteria, else the gate's (one per group with nothing found),
    else the required groups the router named; for a stay, the denied days."""
    request = row.get("request") or {}
    if request.get("days"):
        return links.questions([], request["days"])
    reading = row.get("resolution") or {}
    review = reading.get("review") or {}
    if review.get("ask"):
        findings = {f["key"]: f for f in review.get("findings") or []}
        return links.questions([findings[k] for k in review["ask"] if k in findings])
    found = {q["key"] for q in reading.get("found") or []}
    groups = [g for g in request.get("groups") or [] if not any(k in found for k in g)]
    return links.questions([{"key": g[0], "type": g[0]} for g in groups if g])


def create_link(sessions: sessionmaker[Session], triage_svc: triage.TriageService, tenant: str, claim_ref: str,
                seq: int, user: str, secret: str, *, clinician_id: int | None = None,
                clinician: dict[str, Any] | None = None) -> dict[str, Any]:
    """A question to the treating doctor about a clinical line that waits for a paper or whose paper did not answer
    the payer. An open question for the line is replaced. The token and the PIN are returned once, never kept."""
    if get_settings().env == "prod" and not encrypting():  # the card holds the record number, age and sex
        raise DeskError("data_key", "set RCM_DATA_KEY before asking doctors: the question's card is stored encrypted")
    _tools, case, denied, row = triage_svc.one(tenant, claim_ref, seq)
    reading = row.get("resolution") or {}
    if row.get("queue") != triage.PHYSICIAN or not (row["bucket"] == triage.DOCUMENT or reading.get("sufficient") is False):
        raise DeskError("not_asked", "Only a clinical line that waits for the doctor's documentation can be asked about")
    asked = _asked(row)
    if not asked:
        raise DeskError("not_asked", "Nothing is missing that the treating doctor could add")
    ids = case.identifiers
    visit = {"sex": ids.get("sex"), "age": ids.get("age"), "mrn": ids.get("mrn"), "department": case.department or None,
             "date": case.service_date.isoformat(), "payer": case.payer, "payer_ar": row.get("payer_ar"),
             "service": denied.item.service_name, "service_code": denied.item.service_code, "amount": denied.at_stake,
             "code": denied.code, "meaning_en": row.get("meaning_en"), "meaning_ar": row.get("meaning_ar"),
             "visit_class": row.get("encounter_class")}
    doc = next((d for d in case.documents if d.doc_ref == reading.get("doc_ref")), None)
    note = "\n".join(s.get("text") or "" for s in doc.sections) if doc is not None else None
    token, pin = links.new_token(), links.new_pin()
    digest = links.token_hash(token, secret)
    with sessions() as db:
        who = _clinician(db, tenant, user, clinician_id, clinician, ids.get("doctor"), case.department)
        now = datetime.now(UTC)
        for old in db.scalars(select(ClinicianLink).where(
                ClinicianLink.tenant_id == tenant, ClinicianLink.claim_ref == claim_ref, ClinicianLink.item_seq == seq,
                ClinicianLink.status == "open")):
            old.status, old.decided_by, old.decided_at = "revoked", user, now
        visit["doctor"] = who.name if who is not None else ids.get("doctor")
        link = ClinicianLink(tenant_id=tenant, claim_ref=claim_ref, item_seq=seq,
                             clinician_id=who.id if who is not None else None, token_hash=digest,
                             pin_hash=links.pin_hash(pin, digest, secret), status="open",
                             card=links.card(visit, note, asked), created_by=user, expires_at=links.expires(now))
        db.add(link)
        db.add(AuditLog(tenant_id=tenant, user_id=user, action="doctor_question_sent", object_type="claim",
                        object_id=claim_ref, detail={"item": seq, "questions": len(asked)}))
        db.commit()
        return {"id": link.id, "token": token, "pin": pin, "expires_at": link.expires_at, "questions": len(asked),
                "clinician": who.name if who is not None else None}


def find_link(db: Session, token: str, secret: str) -> ClinicianLink | None:
    if not token or len(token) > 100:
        return None
    return db.scalar(select(ClinicianLink).where(ClinicianLink.token_hash == links.token_hash(token, secret)))


def peek(row: ClinicianLink) -> dict[str, Any]:
    """What anyone holding the link may know before the PIN: its state and when it ends, nothing of the visit."""
    return {"state": links.state(row.status, _aware(row.expires_at) or datetime.now(UTC)), "expires_at": row.expires_at}


def _unlock(db: Session, row: ClinicianLink, pin: str, secret: str) -> None:
    st = links.state(row.status, _aware(row.expires_at) or datetime.now(UTC))
    if st != "open":
        raise DeskError(f"link_{st}", f"This question is {st}")
    if links.pin_ok(pin, row.pin_hash, row.token_hash, secret):
        return
    row.attempts += 1
    left = links.MAX_TRIES - row.attempts
    if left <= 0:
        row.status = "locked"
    db.add(AuditLog(tenant_id=row.tenant_id, user_id="doctor-link", action="doctor_link_wrong_pin",
                    object_type="claim", object_id=row.claim_ref, detail={"item": row.item_seq, "left": max(left, 0)}))
    db.commit()
    raise DeskError("link_locked" if left <= 0 else "wrong_pin",
                    "Too many wrong PINs: ask the claims physician for a new link" if left <= 0
                    else f"Wrong PIN ({left} tries left)")


def open_card(db: Session, row: ClinicianLink, pin: str, secret: str) -> dict[str, Any]:
    """The card, once the PIN is right."""
    _unlock(db, row, pin, secret)
    if row.opened_at is None:
        row.opened_at = datetime.now(UTC)
        db.add(AuditLog(tenant_id=row.tenant_id, user_id="doctor-link", action="doctor_link_opened", object_type="claim",
                        object_id=row.claim_ref, detail={"item": row.item_seq}))
        db.commit()
    return {**row.card, "expires_at": row.expires_at}


def answer_link(db: Session, row: ClinicianLink, pin: str, secret: str, answers: list[dict[str, Any]], words: str,
                none_assessed: bool) -> dict[str, Any]:
    """The doctor's answer: checked against the card, the addendum written from it, kept; the link answers once."""
    _unlock(db, row, pin, secret)
    card = row.card or {}
    asked = card.get("questions") or []
    words = " ".join((words or "").split())[:1500]
    try:
        cleaned = ([{"key": q["key"], "type": q["type"], "choice": "not_assessed", "words": "", "value": "",
                     "day": q.get("day"), "date": q.get("date"), "icu": bool(q.get("icu"))} for q in asked] if none_assessed
                   else links.clean_answers(asked, answers))
    except links.LinkError as exc:
        raise DeskError(exc.code, str(exc)) from exc
    if not cleaned:
        raise DeskError("invalid_answer", "Answer the question, or say that none of it was assessed")
    visit = card.get("visit") or {}
    today = datetime.now(UTC).date()
    note = links.addendum(visit, cleaned, words, visit.get("doctor"), today)
    bad = links.unsupported(note["en"], visit, cleaned, words, visit.get("doctor"), today) if note else []
    if bad:  # cannot happen from the template; kept as the agent's own rule
        raise DeskError("invalid_answer", f"The late entry would state what the answer does not: {', '.join(bad[:5])}")
    row.answer = {"answers": cleaned, "words": words, "none_assessed": bool(none_assessed) or note is None,
                  "addendum": note}
    row.status, row.answered_at = "answered", datetime.now(UTC)
    db.add(AuditLog(tenant_id=row.tenant_id, user_id="doctor-link", action="doctor_link_answered", object_type="claim",
                    object_id=row.claim_ref, detail={"item": row.item_seq, "addendum": note is not None}))
    db.commit()
    return {"answered": True, "addendum": note is not None}


def line_links(db: Session, tenant: str, claim_ref: str, seq: int) -> list[dict[str, Any]]:
    """The questions about a line, newest first: who, when, the state, and an answer once there is one."""
    names = {c.id: c.name for c in db.scalars(select(Clinician).where(Clinician.tenant_id == tenant))}
    now = datetime.now(UTC)
    return [{"id": r.id, "clinician": names.get(r.clinician_id) if r.clinician_id else None,
             "state": links.state(r.status, _aware(r.expires_at) or now, now), "created_by": r.created_by,
             "created_at": r.created_at, "expires_at": r.expires_at, "opened_at": r.opened_at,
             "answered_at": r.answered_at, "decided_by": r.decided_by, "decided_at": r.decided_at,
             "hours_open": links.hours_open(_aware(r.created_at) or now, now), "attempts": r.attempts,
             "questions": (r.card or {}).get("questions") or [], "answer": r.answer}
            for r in db.scalars(select(ClinicianLink).where(ClinicianLink.tenant_id == tenant,
                                                            ClinicianLink.claim_ref == claim_ref,
                                                            ClinicianLink.item_seq == seq)
                                .order_by(ClinicianLink.id.desc()))]


def _link(db: Session, tenant: str, link_id: int) -> ClinicianLink:
    row = db.get(ClinicianLink, link_id)
    if row is None or row.tenant_id != tenant:
        raise DeskError("not_found", "No such question")
    return row


def take(sessions: sessionmaker[Session], triage_svc: triage.TriageService, tenant: str, link_id: int, user: str,
         emr_confirmed: bool) -> dict[str, Any]:
    """The claims physician takes the doctor's addendum (C9, C43): only once it was copied into the medical record;
    then it is read with the line's paper like any paper, and the line moves to "appeal ready" if it now answers."""
    if not emr_confirmed:
        raise DeskError("emr_required", "Copy the addendum into the hospital's medical record first, then confirm it")
    with sessions() as db:
        row = _link(db, tenant, link_id)
        answer = row.answer or {}
        if row.status != "answered" or not answer.get("addendum"):
            raise DeskError("link_state", "Only an answered question with a late entry can be taken")
        claim_ref, seq, text = row.claim_ref, row.item_seq, answer["addendum"]["en"]
    reading = triage_svc.evaluate(tenant, claim_ref, seq, user, addendum=text,
                                  source={"addendum_link": link_id, "emr_confirmed_by": user})
    with sessions() as db:
        row = _link(db, tenant, link_id)
        row.status, row.decided_by, row.decided_at = "used", user, datetime.now(UTC)
        db.add(AuditLog(tenant_id=tenant, user_id=user, action="doctor_addendum_taken", object_type="claim",
                        object_id=claim_ref, detail={"item": seq, "emr_confirmed": True,
                                                     "sufficient": reading.get("sufficient")}))
        db.commit()
    return reading


def close(sessions: sessionmaker[Session], triage_svc: triage.TriageService, recovery: RecoveryService, tenant: str,
          link_id: int, user: str) -> dict[str, Any]:
    """The doctor said it was not assessed at the visit: the claims physician confirms the denial was right and the
    line is written off, with that reason (C35: "not assessed" -> valid denial)."""
    with sessions() as db:
        row = _link(db, tenant, link_id)
        answer = row.answer or {}
        if row.status != "answered" or not answer.get("none_assessed"):
            raise DeskError("link_state", "Only a question the doctor answered as not assessed closes the line")
        claim_ref, seq, asked_on = row.claim_ref, row.item_seq, row.created_at
    _tools, _case, _denied, line = triage_svc.one(tenant, claim_ref, seq)
    reason = (f"The treating doctor answered that it was not assessed at the visit (question of "
              f"{asked_on.date().isoformat()}); the claims physician confirmed the denial.")
    done = recovery.decide_lines(tenant, [{**line, "summary_en": reason}], triage.WRITTEN_OFF, user)
    with sessions() as db:
        row = _link(db, tenant, link_id)
        row.status, row.decided_by, row.decided_at = "closed", user, datetime.now(UTC)
        db.commit()
    return done


def revoke(sessions: sessionmaker[Session], tenant: str, link_id: int, user: str) -> dict[str, Any]:
    with sessions() as db:
        row = _link(db, tenant, link_id)
        if row.status != "open":
            raise DeskError("link_state", "Only an open question can be withdrawn")
        row.status, row.decided_by, row.decided_at = "revoked", user, datetime.now(UTC)
        db.add(AuditLog(tenant_id=tenant, user_id=user, action="doctor_question_withdrawn", object_type="claim",
                        object_id=row.claim_ref, detail={"item": row.item_seq}))
        db.commit()
        return {"id": row.id, "state": "revoked"}


# ---- the reviewer's labels (C51) ------------------------------------------------------------------------------------------
def label(sessions: sessionmaker[Session], triage_svc: triage.TriageService, tenant: str, claim_ref: str, seq: int,
          verdict: str, user: str) -> dict[str, Any]:
    """The claims physician's verdict on a line the reviewer read, kept beside the reviewer's (the labelled set)."""
    if verdict not in LABELS:
        raise DeskError("invalid_request", f"verdict is one of {', '.join(LABELS)}")
    _tools, _case, _denied, row = triage_svc.one(tenant, claim_ref, seq)
    review = (row.get("resolution") or {}).get("review") or {}
    if not review:
        raise DeskError("no_review", "The reviewer has not read this line")
    model = review.get("model") or {}
    their = model.get("verdict") or review.get("verdict")
    card = (model.get("card") or review.get("card") or {})
    with sessions() as db:
        db.add(ReviewerLabel(tenant_id=tenant, claim_ref=claim_ref, item_seq=seq, reviewer_verdict=their,
                             physician_verdict=verdict,
                             card=f"{card.get('key')}@{card.get('version')}" if card.get("version") else card.get("key"),
                             read_by=model.get("read_by") or review.get("read_by") or "rules", created_by=user))
        db.commit()
    return {"reviewer": their, "physician": verdict}


def labels_summary(db: Session, tenant: str) -> dict[str, Any]:
    rows = db.scalars(select(ReviewerLabel).where(ReviewerLabel.tenant_id == tenant)).all()
    latest: dict[tuple[str, int], ReviewerLabel] = {}
    for r in rows:  # a line's last verdict counts
        latest[(r.claim_ref, r.item_seq)] = r
    out = reviewer.agreement([(r.reviewer_verdict, r.physician_verdict) for r in latest.values()])
    out["by_reader"] = {reader: reviewer.agreement([(r.reviewer_verdict, r.physician_verdict) for r in latest.values()
                                                    if r.read_by == reader])
                        for reader in sorted({r.read_by for r in latest.values()})}
    return out


# ---- the scorecard (C47, C12, C45) --------------------------------------------------------------------------------------
def category(action: dict[str, Any]) -> str:
    """Fast cash (approvals, coding, fields, reasons), clinical appeals (medical necessity, documentation), contract
    disputes (the agreed price, a dispute route)."""
    code = action.get("reason_code") or ""
    if code == "BE-1-3" or action.get("route") in (ROUTE_DISPUTE, "chi_settlement"):
        return "contract"
    if code[:2] in triage.CLINICAL_FAMILIES:
        return "clinical"
    return "fast_cash"


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def scorecard(db: Session, tenant: str, small_sar: float = triage.SMALL_SAR) -> dict[str, Any]:
    """Only what Teriaq prepared and the hospital sent counts: per category, lines and SAR prepared, sent, answered and
    won; the share sent inside the 15 days of the denial; how fast packages were approved (and clinical ones, the
    physician's review time) and doctors answered; the reviewer's agreement; the validation month's baseline."""
    cells = {c: {k: {"lines": 0, "amount": 0.0} for k in ("prepared", "sent", "answered", "won")} for c in CATEGORIES}
    inside = {c: [0, 0] for c in CATEGORIES}

    def add(cat: str, kind: str, amount: float) -> None:
        cells[cat][kind]["lines"] += 1
        cells[cat][kind]["amount"] = round(cells[cat][kind]["amount"] + amount, 2)

    decided = {(ref, d.item_seq, d.round): d.decided_on for ref, d in db.execute(
        select(Claim.claim_ref, ClaimDecision).join(Claim, Claim.id == ClaimDecision.claim_id)
        .where(Claim.tenant_id == tenant))}
    approve_hours: dict[str, list[float]] = {"all": [], "clinical": []}
    for p in db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                      RecoveryPackage.status.in_(("draft", "approved", "sent")))):
        acts = [a for a in (p.body or {}).get("actions", []) if a.get("action") in ("appeal", "correct", "request_reason")]
        for a in acts:
            cat = category(a)
            add(cat, "sent" if p.status == "sent" else "prepared", float(a.get("at_stake") or 0))
            if p.status == "sent" and p.sent_on is not None:
                on = decided.get((p.claim_ref, a.get("item_seq"), p.round))
                if on is not None:
                    inside[cat][1] += 1
                    inside[cat][0] += int(p.sent_on <= on + timedelta(days=RESPONSE_DAYS))
        if p.reviewed_at is not None and p.status in ("approved", "sent"):
            hours = (_aware(p.reviewed_at) - _aware(p.created_at)).total_seconds() / 3600  # type: ignore[operator]
            approve_hours["all"].append(hours)
            if any(category(a) == "clinical" for a in acts):
                approve_hours["clinical"].append(hours)
    small_recovered = 0.0
    for x in outcomes.answered(db, tenant):
        cat = category({"reason_code": x["code"]})
        add(cat, "answered", x["at_stake"])
        if x["won"]:
            add(cat, "won", x["recovered"])
            if x["at_stake"] < small_sar:
                small_recovered = round(small_recovered + x["recovered"], 2)
    asked = db.scalars(select(ClinicianLink).where(ClinicianLink.tenant_id == tenant)).all()
    turnaround = [(_aware(r.answered_at) - _aware(r.created_at)).total_seconds() / 3600  # type: ignore[operator]
                  for r in asked if r.answered_at is not None]
    tenant_row = db.get(Tenant, tenant)
    return {
        "categories": {c: {**cells[c], "inside_deadline": {"sent": inside[c][1], "inside": inside[c][0],
                                                             "rate": round(inside[c][0] / inside[c][1], 3)
                                                             if inside[c][1] else None}} for c in CATEGORIES},
        "approve_hours_median": _median(approve_hours["all"]),
        "physician_review_hours_median": _median(approve_hours["clinical"]),
        "doctors": {"asked": len(asked), "answered": len(turnaround),
                    "within_48h": sum(1 for h in turnaround if h <= links.OVERDUE_HOURS),
                    "turnaround_hours_median": _median(turnaround)},
        "small_lines_recovered": small_recovered,
        "staff": staff_time(db, tenant, sum(cells[c]["won"]["amount"] for c in CATEGORIES)),
        "reviewer": labels_summary(db, tenant),
        "pilot": ((tenant_row.config_json or {}).get("pilot") if tenant_row is not None else None),
    }


# ---- staff time (C12, C47) -----------------------------------------------------------------------------------------------
SPAN_CAP_HOURS = 2.0  # a line left open overnight is not two days' work: one claim's span counts at most this


def record_work(db: Session, tenant: str, user: str, kind: str, claim_ref: str, item_seq: int | None = None) -> None:
    """A moment of the work (opened, approved, sent): times and ids only."""
    db.add(WorkEvent(tenant_id=tenant, user_id=user[:100], kind=kind, claim_ref=claim_ref[:64], item_seq=item_seq))
    db.commit()


def staff_time(db: Session, tenant: str, recovered: float) -> dict[str, Any]:
    """Staff hours from the first opening of a claim's line to its package's approval (each claim at most
    SPAN_CAP_HOURS), and hours per 1,000 riyals recovered; the method is said beside the number."""
    opened: dict[str, datetime] = {}
    approved: dict[str, datetime] = {}
    for e in db.scalars(select(WorkEvent).where(WorkEvent.tenant_id == tenant).order_by(WorkEvent.at)):
        at = _aware(e.at) or datetime.now(UTC)
        if e.kind == "opened":
            opened.setdefault(e.claim_ref, at)
        elif e.kind == "approved" and e.claim_ref in opened:
            approved.setdefault(e.claim_ref, at)
    spans = [min(SPAN_CAP_HOURS, max(0.0, (approved[c] - opened[c]).total_seconds() / 3600)) for c in approved]
    hours = round(sum(spans), 1)
    return {"claims": len(spans), "hours": hours,
            "hours_per_1000_sar": round(hours / (recovered / 1000), 2) if recovered > 0 and spans else None,
            "method_en": f"From the first opening of a claim's line to its package's approval, at most {SPAN_CAP_HOURS:g} "
                         "hours a claim; recovered = what payers' later answers paid.",
            "method_ar": f"من أول فتح لسطر من المطالبة حتى اعتماد حزمتها، بحد أقصى {SPAN_CAP_HOURS:g} ساعة للمطالبة؛ "
                         "والمسترد هو ما دفعته ردود شركات التأمين اللاحقة."}


# ---- the executive page (C52) --------------------------------------------------------------------------------------------
def executive(score: dict[str, Any], prevention_groups: list[dict[str, Any]], summary: dict[str, Any],
              lang: str = "ar") -> str:
    """One printable page for the finance director: the money (denied, still recoverable, prepared, sent, paid back),
    where the denials start, and the team's time. Only measured numbers: payment is what payers' answers paid."""
    from html import escape

    ar = lang == "ar"
    owners = triage.WORDS["ar" if ar else "en"]["owner"]
    cats = score["categories"]
    paid = sum(c["won"]["amount"] for c in cats.values())
    sent = sum(c["sent"]["amount"] for c in cats.values())
    prepared = sum(c["prepared"]["amount"] for c in cats.values())
    closed = summary["buckets"]["close"]["at_stake"]

    def w(en: str, a: str) -> str:
        return a if ar else en

    money = [(w("Denied, in reach", "المرفوض المتاح"), summary["at_stake"]),
             (w("Still recoverable (not closed)", "قابل للاسترداد (غير مغلق)"), max(0.0, summary["at_stake"] - closed)),
             (w("Prepared", "جُهّز"), prepared), (w("Sent to payers", "أُرسل لشركات التأمين"), sent),
             (w("Paid back by payers' answers", "استُرد بردود شركات التأمين"), paid)]
    rows = "".join(f"<tr><td>{escape(k)}</td><td class='n'>{v:,.2f}</td></tr>" for k, v in money)
    starts = "".join(f"<tr><td>{escape(owners.get(g['key'], g['key']))}</td><td class='n'>{g['lines']}</td>"
                     f"<td class='n'>{g['at_stake']:,.2f}</td></tr>" for g in prevention_groups[:6])
    staff = score.get("staff") or {}
    time = (w(f"Staff time: {staff['hours']} hours on {staff['claims']} claims", f"وقت الفريق: {staff['hours']} ساعة على "
              f"{staff['claims']} مطالبة") + (f" · {staff['hours_per_1000_sar']} " + w("hours per SAR 1,000 recovered",
                                                                                 "ساعة لكل 1,000 ريال مسترد")
                                             if staff.get("hours_per_1000_sar") is not None else "")
            if staff.get("claims") else w("Staff time is not measured yet.", "لم يُقَس وقت الفريق بعد."))
    title = w("Denial recovery: the executive page", "استرداد المرفوضات: صفحة الإدارة")
    style = ("@page{size:A4;margin:14mm}body{font-family:'IBM Plex Sans Arabic',Arial,sans-serif;font-size:11pt}"
             "table{border-collapse:collapse;width:100%;margin-block:3mm}td,th{border-block-end:0.3mm solid #ccc;"
             "padding:1.5mm;text-align:start}.n{text-align:end;font-variant-numeric:tabular-nums}.small{color:#555;"
             "font-size:9pt}")
    return (f'<!doctype html><html lang="{"ar" if ar else "en"}" dir="{"rtl" if ar else "ltr"}"><head><meta charset="utf-8">'
            f"<title>{escape(title)}</title><style>{style}</style></head><body><h1>{escape(title)}</h1>"
            f"<h2>{escape(w('The money (SAR)', 'الأموال (ريال)'))}</h2><table>{rows}</table>"
            f"<h2>{escape(w('Where denials start', 'من أين يبدأ الرفض'))}</h2><table><tr><th>"
            f"{escape(w('Team', 'الفريق'))}</th><th class='n'>{escape(w('Lines', 'البنود'))}</th><th class='n'>"
            f"{escape(w('Denied (SAR)', 'المرفوض (ريال)'))}</th></tr>{starts}</table><p>{escape(time)}</p>"
            f"<p class='small'>{escape(w('Paid back counts only what payers answered and paid; nothing is estimated.', 'المسترد هو ما دفعته ردود شركات التأمين فقط؛ لا يُقدَّر شيء.'))}</p>"
            "</body></html>")


# ---- the prevention report (C50) ----------------------------------------------------------------------------------------
PREVENTION = {
    "en": {"sheets": ("By team", "By department", "By doctor"), "group": "Where it started", "lines": "Lines",
           "amount": "Denied (SAR)", "codes": "First codes"},
    "ar": {"sheets": ("حسب الفريق", "حسب القسم", "حسب الطبيب"), "group": "مصدر المشكلة", "lines": "البنود",
           "amount": "المرفوض (ريال)", "codes": "أول الرموز"},
}


def prevention(rows: list[dict[str, Any]], by: str) -> list[dict[str, Any]]:
    """Where the denials start, with the money and the first reason codes of each: by the team that owns the cause,
    the department, or the treating doctor."""
    key = {"team": "owner", "department": "department", "doctor": "doctor"}[by]
    groups: dict[str, dict[str, Any]] = defaultdict(lambda: {"lines": 0, "at_stake": 0.0, "codes": Counter()})
    for r in rows:
        g = groups[r.get(key) or "-"]
        g["lines"] += 1
        g["at_stake"] = round(g["at_stake"] + r["at_stake"], 2)
        g["codes"][r.get("code") or "-"] += 1
    return [{"key": k, "lines": v["lines"], "at_stake": v["at_stake"],
             "codes": [{"code": c, "lines": n} for c, n in v["codes"].most_common(3)]}
            for k, v in sorted(groups.items(), key=lambda kv: -kv[1]["at_stake"])]


def prevention_book(rows: list[dict[str, Any]], lang: str, doctors: bool, owner_label) -> bytes:
    w = PREVENTION["ar" if lang == "ar" else "en"]
    frames = []
    for by in ("team", "department", "doctor"):
        data = prevention(rows, by) if by != "doctor" or doctors else []
        frames.append(pd.DataFrame([{"group": owner_label(x["key"]) if by == "team" else x["key"], "lines": x["lines"],
                                     "amount": x["at_stake"],
                                     "codes": ", ".join(f"{c['code']} ({c['lines']})" for c in x["codes"])} for x in data],
                                   columns=["group", "lines", "amount", "codes"]))
    return _book(w, tuple(frames), lang)


# ---- the validation month (C49) ---------------------------------------------------------------------------------------
def set_pilot(db: Session, tenant: str, payers: list[str], starts_on: date, ends_on: date) -> dict[str, Any]:
    """The organization's validation month: only these payers' lines are worked, between these dates."""
    row = db.get(Tenant, tenant)
    if row is None:
        raise DeskError("not_found", "No such organization")
    if ends_on < starts_on:
        raise DeskError("invalid_request", "The month ends after it starts")
    config = dict(row.config_json or {})
    old = config.get("pilot") or {}
    config["pilot"] = {"payers": sorted({p.strip() for p in payers if p.strip()}), "starts_on": starts_on.isoformat(),
                       "ends_on": ends_on.isoformat(), "baseline": old.get("baseline")}
    row.config_json = config
    return config["pilot"]


def end_pilot(db: Session, tenant: str) -> None:
    row = db.get(Tenant, tenant)
    if row is not None and (row.config_json or {}).get("pilot") is not None:
        config = dict(row.config_json or {})
        config.pop("pilot", None)
        row.config_json = config


def save_baseline(db: Session, tenant: str, result: dict[str, Any], user: str) -> dict[str, Any]:
    """The closed-month backtest's totals (aggregates only, no line) as the validation month's baseline (C47)."""
    row = db.get(Tenant, tenant)
    if row is None:
        raise DeskError("not_found", "No such organization")
    baseline = {"denied": result["denied"], "team_recovered": result["team_recovered"], "lines": result["count"],
                "actionable": {k: v for k, v in result["summary"].items()}, "saved_by": user,
                "saved_at": datetime.now(UTC).isoformat()}
    config = dict(row.config_json or {})
    config["pilot"] = {**(config.get("pilot") or {}), "baseline": baseline}
    row.config_json = config
    return baseline


def purge(sessions: sessionmaker[Session], tenant: str, data_dir: str | Path, user: str) -> dict[str, int]:
    """Everything the organization uploaded for Denial Recovery, deleted (the end of a validation month without a
    subscription, C49): claims with their items, answers and documents, approvals, members, the readings and their
    papers' files, packages, decisions on lines, questions to doctors and the directory, saved layouts, payer
    conditions and labels. A synthetic world is never purged this way."""
    from rcm.platform.privacy.models import DataPolicy
    from rcm.platform.sandbox import is_sandbox

    counts: dict[str, int] = {}
    with sessions() as db:
        if is_sandbox(db, tenant):
            raise DeskError("sandbox_tenant", "A demonstration organization is reset, not purged")
        policy = db.get(DataPolicy, tenant)
        if policy and (policy.legal_hold or (policy.preserve_until and policy.preserve_until >= datetime.now(UTC).date())):
            raise DeskError("privacy_retention_hold", "The organization is subject to a retention hold")
        claim_ids = list(db.scalars(select(Claim.id).where(Claim.tenant_id == tenant)))
        refs = list(db.scalars(select(ClaimDocument.doc_ref).where(ClaimDocument.tenant_id == tenant)))
        for part in (ClaimDecision, ClaimItem):
            gone = db.execute(delete(part).where(part.claim_id.in_(claim_ids)))
            counts[part.__tablename__] = int(getattr(gone, "rowcount", 0) or 0)
        for owned in (ClaimDocument, ClaimPayment, Claim, PriorAuthorization, Member, RecoveryResolution,
                      RecoveryLineState, ApprovalLink, RecoveryPackage, ClinicianLink, Clinician, UploadProfile,
                      PayerCriterion, ReviewerLabel):
            gone = db.execute(delete(owned).where(owned.tenant_id == tenant))
            counts[owned.__tablename__] = int(getattr(gone, "rowcount", 0) or 0)
        end_pilot(db, tenant)
        db.add(AuditLog(tenant_id=tenant, user_id=user, action="recovery_data_purged", object_type="tenant",
                        object_id=tenant, detail={k: v for k, v in counts.items() if v}))
        db.commit()
    for ref in refs:
        storage.remove_file(triage.paper_path(data_dir, tenant, ref))
    counts["paper_files"] = len(refs)
    return counts
