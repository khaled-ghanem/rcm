"""The recovery workflow around the agent: the work queue, packages, human review, and the payer's answers.

* `prepare` runs the agent for the claim's next round. The history it reasons on is rebuilt from the database: every
  package that was sent, and the payer's answer to it (decisions of the following round). A claim whose last package
  was sent and not yet answered cannot get a new round.
* `review` is the person's step: approve (letters may be edited; an edited letter is checked again against the
  package's evidence, so no new number, date or code slips in), reject, or mark as sent.
* `record_response` stores the payer's answer to the last sent package as the next round of decisions.
* `queue` lists the tenant's denied claims, most urgent first (deadline, then expected recovery), with their latest
  package; `patterns` adds up the same payer's same reason across claims (one bulk dispute instead of many letters);
  `summary` gives the money: at stake, expected, recovered.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from math import isfinite
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from rcm.admin import branches
from rcm.db.models import AuditLog
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem, RecoveryLineState, RecoveryPackage, WorkEvent
from rcm.jsonutil import json_safe
from rcm.localize.glossary import arabic_name
from rcm.logging import get_logger
from rcm.recovery_agent import readiness, style
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.deadlines import for_item, today
from rcm.recovery_agent.tools import Toolbox
from rcm.recovery_agent.types import (
    ACTION_ASK_REASON,
    OUTCOME_INFO,
    OUTCOME_PAID,
    OUTCOME_REASON,
    OUTCOME_UPHELD,
    TASK_EMERGENCY_CARE,
    Assertion,
    Exchange,
    ItemAction,
    ItemResponse,
    Package,
    PayerResponse,
)
from rcm.recovery_agent.verify import supported
from rcm.recovery_agent.workflow import sent_items
from rcm.subscriptions import roles
from rcm.world.official import PAYER_REVIEW_DAYS

log = get_logger("recovery")

STATUS_DRAFT, STATUS_APPROVED, STATUS_SENT, STATUS_REJECTED, STATUS_SUPERSEDED = (
    "draft", "approved", "sent", "rejected", "superseded")
OUTCOMES = ("approved", "partial", "denied")


class RecoveryError(Exception):
    """A request that the workflow refuses; the message says why."""


class ReplyBlocked(RecoveryError):
    """A reply no longer matches its sources or has an unresolved safety prerequisite."""


class FourEyes(RecoveryError):
    """The organization's four-eyes rule: the preparer of a package may not approve it."""


class NotFound(LookupError):
    pass


class WrongDesk(RecoveryError):
    """The package belongs to the other desk (docs/services/recovery.md, C8): a clinical appeal is the claims
    physician's to decide, the rest the approver's."""


CLINICAL_FAMILIES = ("MN", "SE")  # medical necessity and clinical documentation: the claims physician's desk


def package_desk(body: dict) -> str:
    """The desk that decides a package: the claims physician's when it argues medical necessity or clinical
    documentation, or when the agent left him a clinical judgement (TASK_EMERGENCY_CARE: was a usually planned
    service part of the emergency care?); the specialist's (the approver) otherwise."""
    for a in (body or {}).get("actions", []):
        if a.get("action") == "appeal" and (a.get("reason_code") or "")[:2] in CLINICAL_FAMILIES:
            return roles.PHYSICIAN_DESK
    if any(t.get("kind") == TASK_EMERGENCY_CARE for t in (body or {}).get("tasks", [])):
        return roles.PHYSICIAN_DESK
    return roles.SPECIALIST_DESK


def package_from_body(body: dict) -> Package:
    actions = [ItemAction(**{**a, "assertions": [Assertion(**x) for x in a["assertions"]]}) for a in body["actions"]]
    fields = {k: v for k, v in body.items() if k in Package.__dataclass_fields__ and k != "actions"}
    if isinstance(fields.get("deadline"), str):
        fields["deadline"] = date.fromisoformat(fields["deadline"])
    return Package(actions=actions, **fields)


def stored(value):
    """A package as plain JSON: dates as ISO text, NaN as None (the JSON column keeps no Python objects)."""
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {k: stored(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [stored(v) for v in value]
    return json_safe(value)


def styled(db: Session, tenant: str, body: dict, payer: str) -> dict:
    """A new package's letters shaped by the organization's active style guide (backlog 16): fixed words added and whole
    lines left out, so the letters stay within what the verifier accepted."""
    guide = style.active(db, tenant)
    if not guide:
        return body
    return {**body, "letter_en": style.apply(body.get("letter_en", ""), guide, payer or "", "en"),
            "letter_ar": style.apply(body.get("letter_ar", ""), guide, payer or "", "ar"), "style": True}


class RecoveryService:
    def __init__(self, sessions: sessionmaker[Session], agent_factory: Callable = PlaybookAgent,
                 refiner: Callable | None = None) -> None:
        """`agent_factory` makes the package while the person waits (the rule-only playbook agent in the API);
        `refiner`, when a language model is available, refines it afterwards in the background (`refine`)."""
        self.sessions, self.agent_factory, self.refiner = sessions, agent_factory, refiner

    # ---- the agent -----------------------------------------------------------------------------------------------
    def prepare(self, tenant: str, claim_ref: str, user: str) -> dict:
        with self.sessions() as db:
            claim = self._claim(db, tenant, claim_ref)
            latest = db.scalar(select(RecoveryPackage).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref == claim_ref)
                .order_by(RecoveryPackage.id.desc()).limit(1))
            seen = (latest.id, latest.version) if latest else None
            approved = db.scalar(select(RecoveryPackage.id).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref == claim_ref,
                RecoveryPackage.status == STATUS_APPROVED, RecoveryPackage.sending.is_(True)))
            if approved is not None:
                raise RecoveryError("an approved reply is waiting to be sent; revise or send it before preparing another")
            history = self._history(db, tenant, claim)
            round_ = len(history) + 1
        agent = self.agent_factory(self.sessions, tenant)
        try:
            signature = readiness.source_signature(self.sessions, tenant, claim_ref, require_denials=True)
        except ValueError as exc:
            raise ReplyBlocked(str(exc)) from exc
        package = agent.prepare(f"CASE-{claim_ref}", claim_ref, round_, history)
        with self.sessions() as db:
            # Serialize changes to this claim while storing the reply. SQLite's
            # write lock and PostgreSQL's row lock cover the final version check.
            db.execute(update(Claim).where(Claim.id == claim.id, Claim.tenant_id == tenant)
                       .values(submitted_on=Claim.submitted_on))
            if readiness.source_signature(self.sessions, tenant, claim_ref) != signature:
                raise ReplyBlocked("The source data changed while preparing this reply. Reload and prepare it again.")
            current = db.scalar(select(RecoveryPackage).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref == claim_ref)
                .order_by(RecoveryPackage.id.desc()).limit(1))
            if ((current.id, current.version) if current else None) != seen:
                raise RecoveryError("this claim's reply changed during preparation; reload before preparing again")
            for older in db.scalars(select(RecoveryPackage).where(
                    RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref == claim_ref,
                    RecoveryPackage.round == round_, RecoveryPackage.status == STATUS_DRAFT)):
                older.status = STATUS_SUPERSEDED
            row = RecoveryPackage(
                tenant_id=tenant, claim_ref=claim_ref, round=round_, status=STATUS_DRAFT, agent=agent.name,
                payer=claim.payer, at_stake=round(sum(a.at_stake for a in package.actions), 2), priority=package.priority,
                deadline=package.deadline, sending=bool(package.sending()), body=styled(db, tenant, stored(asdict(package)),
                                                                                        claim.payer), created_by=user)
            row.body = {**row.body, "preparation": readiness.preparation(signature)}
            db.add(row)
            db.add(AuditLog(tenant_id=tenant, user_id=user, action="recovery_prepared", object_type="claim", object_id=claim_ref))
            db.commit()
            return self._row(row)

    # ---- many lines at once (the queues' batches, docs/services/recovery.md, C5 / C15 / C16) ---------------------
    def decide_lines(self, tenant: str, lines: list[dict], state: str | None, user: str) -> dict:
        """Record what people decided about lines the triage put in the write-off basket (`written_off`) or in
        patient accounts (`patient_collection`), or undo it (`state` None). `lines` are triage rows the caller already
        checked are in reach and in the right view; the agent's words at the time are kept as the reason."""
        done = 0
        with self.sessions() as db:
            existing = {(r.claim_ref, r.item_seq): r for r in db.scalars(
                select(RecoveryLineState).where(RecoveryLineState.tenant_id == tenant))}
            for line in lines:
                key = (line["claim_ref"], line["item_seq"])
                row = existing.get(key)
                if state is None:
                    if row is not None:
                        db.delete(row)
                        done += 1
                    continue
                if row is not None:
                    continue
                db.add(RecoveryLineState(tenant_id=tenant, claim_ref=key[0], item_seq=key[1], state=state,
                                         reason=(line.get("summary_en") or "")[:2000], owner=line.get("owner"),
                                         amount=float(line.get("at_stake") or 0.0), created_by=user))
                done += 1
            db.add(AuditLog(tenant_id=tenant, user_id=user, action=f"recovery_lines_{state or 'reopened'}",
                            object_type="recovery_lines", object_id=str(done),
                            detail={"lines": done, "at_stake": round(sum(float(x.get("at_stake") or 0) for x in lines), 2)}))
            db.commit()
        return {"done": done, "skipped": len(lines) - done}

    def prepare_many(self, tenant: str, claim_refs: list[str], user: str) -> dict:
        """A draft package for each claim that has none waiting for review (a batch of small lines or corrections)."""
        made = skipped = 0
        with self.sessions() as db:
            pending = set(db.scalars(select(RecoveryPackage.claim_ref).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref.in_(claim_refs),
                RecoveryPackage.status.in_((STATUS_DRAFT, STATUS_APPROVED, STATUS_SENT)))))
        for ref in dict.fromkeys(claim_refs):
            if ref in pending:
                skipped += 1
                continue
            self.prepare(tenant, ref, user)
            made += 1
        return {"prepared": made, "skipped": skipped}

    def approve_many(self, tenant: str, claim_refs: list[str], user: str, four_eyes: bool = False,
                     desks: frozenset[str] | None = None) -> dict:
        """Approve the latest draft of each claim. With four eyes on, the drafts this person prepared are skipped (a
        second person approves them); so are the drafts of a desk they do not decide (`desks`, C8). Nothing is
        edited, so the verified letters go as the agent wrote them."""
        approved = skipped = 0
        with self.sessions() as db:
            drafts = db.scalars(select(RecoveryPackage).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref.in_(claim_refs),
                RecoveryPackage.status == STATUS_DRAFT)).all()
            ids = [(p.id, p.created_by, package_desk(p.body)) for p in drafts]
        for package_id, creator, desk in ids:
            if (four_eyes and creator == user) or (desks is not None and desk not in desks):
                skipped += 1
                continue
            self.review(tenant, package_id, "approve", user, note="approved in a batch", four_eyes=four_eyes)
            approved += 1
        return {"approved": approved, "skipped": skipped + max(0, len(set(claim_refs)) - len(ids))}

    def refine(self, tenant: str, claim_ref: str, package_id: int, user: str) -> bool:
        """The model-assisted agent's package in place of the rule-made draft, if that draft is still untouched (not
        reviewed, not superseded) when the model has finished; the rule-made one stays on any failure."""
        if self.refiner is None:
            return False
        with self.sessions() as db:
            row = db.get(RecoveryPackage, package_id)
            if row is None or row.tenant_id != tenant or row.claim_ref != claim_ref or row.status != STATUS_DRAFT:
                return False
            if any(key in row.body for key in ("letter_en_agent", "letter_ar_agent")):
                return False  # an accepted human/chat edit is not replaced by background refinement
            history = self._history(db, tenant, self._claim(db, tenant, claim_ref))
            round_ = row.round
            seen_version = row.version
            stamp = dict(row.body.get("preparation", {}))
        try:
            agent = self.refiner(self.sessions, tenant)
            package = agent.prepare(f"CASE-{claim_ref}", claim_ref, round_, history)
        except Exception as exc:  # the model is an extra: never lose the package over it
            log.warning("recovery refine failed for a package: %s", type(exc).__name__)
            return False
        with self.sessions() as db:
            row = db.get(RecoveryPackage, package_id)
            if row is None or row.status != STATUS_DRAFT or row.reviewed_by or row.version != seen_version:
                return False  # reviewed or replaced while the model worked: the person's version wins
            if readiness.assess(row.body, row.status, current_signature=readiness.source_signature(
                    self.sessions, tenant, claim_ref))["state"] == "stale":
                return False
            row.agent, row.body, row.sending = agent.name, {**styled(db, tenant, stored(asdict(package)), row.payer),
                                                          "preparation": stamp}, bool(package.sending())
            row.at_stake = round(sum(a.at_stake for a in package.actions), 2)
            row.priority, row.deadline = package.priority, package.deadline
            db.add(AuditLog(tenant_id=tenant, user_id=user, action="recovery_refined", object_type="claim", object_id=claim_ref))
            db.commit()
            return True

    def _claim(self, db: Session, tenant: str, claim_ref: str) -> Claim:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == tenant, Claim.claim_ref == claim_ref))
        if claim is None:
            raise NotFound(claim_ref)
        return claim

    def _history(self, db: Session, tenant: str, claim: Claim) -> list[Exchange]:
        sent = db.scalars(select(RecoveryPackage).where(
            RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref == claim.claim_ref,
            RecoveryPackage.status == STATUS_SENT).order_by(RecoveryPackage.round)).all()
        decisions = db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id == claim.id)).all()
        by_round: dict[int, dict[int, ClaimDecision]] = {}
        for d in decisions:
            by_round.setdefault(d.round, {})[d.item_seq] = d
        history = []
        for row in sent:
            answer = by_round.get(row.round + 1)
            if not answer or not sent_items(row.body).issubset(answer):
                raise RecoveryError(f"round {row.round} was sent on {row.sent_on} and the payer's answer is not recorded yet")
            package = package_from_body(row.body)
            items = []
            for seq, d in answer.items():
                before = self._previous(by_round, row.round + 1, seq)
                action = package.action_for(seq)
                if d.outcome == "approved":
                    outcome = OUTCOME_PAID
                elif action is not None and action.action == ACTION_ASK_REASON and d.reason_codes:
                    outcome = OUTCOME_REASON
                elif d.info_request:
                    outcome = OUTCOME_INFO
                else:
                    outcome = OUTCOME_UPHELD
                paid = max(0.0, d.approved_amount - (before.approved_amount if before else 0.0))
                items.append(ItemResponse(seq, outcome, round(paid, 2), list(d.reason_codes or []), d.remark or "",
                                          d.info_request))
            decided = max(d.decided_on for d in answer.values())
            history.append(Exchange(package, PayerResponse(f"CASE-{claim.claim_ref}", row.round, decided, items),
                                    row.sent_on or decided))
        return history

    @staticmethod
    def _previous(by_round: dict[int, dict[int, ClaimDecision]], round_: int, seq: int) -> ClaimDecision | None:
        for r in range(round_ - 1, 0, -1):
            if seq in by_round.get(r, {}):
                return by_round[r][seq]
        return None

    # ---- people --------------------------------------------------------------------------------------------------
    def review(self, tenant: str, package_id: int, action: str, user: str, note: str | None = None,
               letter_en: str | None = None, letter_ar: str | None = None, sent_on: date | None = None,
               four_eyes: bool = False, desks: frozenset[str] | None = None, expected_version: int | None = None,
               correction_reviews: list[dict] | None = None, require_version: bool = False) -> dict:
        """`four_eyes`: the organization requires that whoever prepared a package does not approve it
        (docs/ARCHITECTURE.md, "Access model"). `desks`: the desks this person decides (C8); approving or rejecting a package of the
        other desk is refused."""
        with self.sessions() as db:
            row = db.get(RecoveryPackage, package_id)
            if row is None or row.tenant_id != tenant:
                raise NotFound(str(package_id))
            if action in ("approve", "reject") and desks is not None and package_desk(row.body) not in desks:
                raise WrongDesk("a clinical appeal is decided by the claims physician" if package_desk(row.body)
                                == roles.PHYSICIAN_DESK else "this package is decided by the recovery approver")
            if require_version and action in ("approve", "sent") and expected_version is None:
                raise ReplyBlocked("Reload the reply before approving or recording sending")
            if expected_version is not None and row.version != expected_version:
                raise RecoveryError("this reply changed during your review; reload and review it again")
            if action in ("approve", "sent"):
                claim = self._claim(db, tenant, row.claim_ref)
                db.execute(update(Claim).where(Claim.id == claim.id, Claim.tenant_id == tenant)
                           .values(submitted_on=Claim.submitted_on))
                state = readiness.assess(row.body, row.status, current_signature=readiness.source_signature(
                    self.sessions, tenant, row.claim_ref))
                if state["blockers"]:
                    raise ReplyBlocked("This reply needs preparation or evidence review before approval or sending: " +
                                       ", ".join(state["blockers"]))
            if action == "approve":
                if four_eyes and row.created_by == user:
                    raise FourEyes("the person who prepared this package cannot approve it; another approver must")
                if row.status != STATUS_DRAFT:
                    raise RecoveryError(f"only a draft can be approved (this package is {row.status})")
                if not row.sending:
                    raise RecoveryError("this reply has no sending action; resolve its tasks first")
                body = dict(row.body)
                try:
                    body["correction_reviews"] = readiness.correction_checks(body, correction_reviews, user,
                                                                            datetime.now(UTC).isoformat())
                except ValueError as exc:
                    raise ReplyBlocked(str(exc)) from exc
                claim = self._claim(db, tenant, row.claim_ref)
                facts = {"claim_ref": claim.claim_ref, "payer": claim.payer, "service_date": claim.service_date,
                         "submitted_on": claim.submitted_on}
                for name, text in (("letter_en", letter_en), ("letter_ar", letter_ar)):
                    if text is None:
                        continue
                    bad = supported(text, row.body, facts)
                    if bad:
                        raise RecoveryError(f"the edited {name[-2:]} letter has numbers or codes its evidence does not "
                                            f"contain: {', '.join(sorted(set(bad))[:10])}")
                    if text != body.get(name):  # the agent's own wording kept: what the style guide learns from
                        body.setdefault(f"{name}_agent", body.get(name, ""))
                    body[name] = text
                row.body, row.status = body, STATUS_APPROVED
            elif action == "reject":
                if row.status not in (STATUS_DRAFT, STATUS_APPROVED):
                    raise RecoveryError(f"a {row.status} package cannot be rejected")
                row.status = STATUS_REJECTED
            elif action == "sent":
                if row.status != STATUS_APPROVED or not row.sending:
                    raise RecoveryError("only an approved package that sends something can be marked as sent")
                if sent_on and sent_on > today():
                    raise RecoveryError("the sending date cannot be in the future")
                row.status, row.sent_on = STATUS_SENT, sent_on or today()
            else:
                raise RecoveryError(f"unknown action {action!r}")
            if action != "sent":
                row.reviewed_by, row.reviewed_at, row.review_note = user, datetime.now(UTC), note
            db.add(AuditLog(tenant_id=tenant, user_id=user, action=f"recovery_{action}", object_type="recovery_package",
                            object_id=str(package_id)))
            if action in ("approve", "sent"):  # staff time (C47): when the work on the claim ended
                db.add(WorkEvent(tenant_id=tenant, user_id=user[:100], kind="approved" if action == "approve" else "sent",
                                 claim_ref=row.claim_ref))
            if action == "approve":
                from rcm.platform.operations.metrics import activate

                activate(db, tenant, "recovery", "first_approved_reply")
            db.commit()
            return self._row(row)

    def record_response(self, tenant: str, claim_ref: str, decided_on: date, items: list[dict], user: str,
                        received_on: date | None = None) -> dict:
        """The payer's answer to the last sent package: one decision per answered item, as the next round."""
        with self.sessions() as db:
            claim = self._claim(db, tenant, claim_ref)
            sent = db.scalars(select(RecoveryPackage).where(
                RecoveryPackage.tenant_id == tenant, RecoveryPackage.claim_ref == claim_ref,
                RecoveryPackage.status == STATUS_SENT).order_by(RecoveryPackage.round.desc()).limit(1)).first()
            if sent is None:
                raise RecoveryError("no package of this claim was sent")
            round_ = sent.round + 1
            recorded = set(db.scalars(select(ClaimDecision.item_seq).where(
                ClaimDecision.claim_id == claim.id, ClaimDecision.round == round_)))
            seqs = sent_items(sent.body)
            provided = [x["item_seq"] for x in items]
            if not provided or len(set(provided)) != len(provided):
                raise RecoveryError("provide distinct answered items")
            if recorded.intersection(provided):
                raise RecoveryError(f"the answer to an item in round {sent.round} is already recorded")
            amounts = dict(db.execute(select(ClaimItem.seq, ClaimItem.amount).where(ClaimItem.claim_id == claim.id)).all())
            for x in items:
                decision_date = x.get("decided_on") or decided_on
                receipt_date = x.get("received_on") or received_on
                if receipt_date is not None and receipt_date < decision_date:
                    raise RecoveryError("receipt cannot precede the payer's decision")
                if x["item_seq"] not in seqs or x["outcome"] not in OUTCOMES:
                    raise RecoveryError(f"item {x['item_seq']}: unknown item or outcome")
                try:
                    amount = float(x.get("approved_amount") or 0)
                except (TypeError, ValueError) as exc:
                    raise RecoveryError("the accepted amount must be numeric") from exc
                if not isfinite(amount) or amount < 0 or amount > amounts[x["item_seq"]] + 0.01:
                    raise RecoveryError("the accepted amount must be between zero and the billed amount")
                db.add(ClaimDecision(claim_id=claim.id, round=round_, item_seq=x["item_seq"], outcome=x["outcome"],
                                     approved_qty=x.get("approved_qty"), approved_amount=float(x.get("approved_amount") or 0),
                                     reason_codes=list(x.get("reason_codes") or []), remark=x.get("remark"),
                                     info_request=x.get("info_request"), decided_on=decision_date,
                                     received_on=receipt_date))
            db.add(AuditLog(tenant_id=tenant, user_id=user, action="recovery_response", object_type="claim", object_id=claim_ref))
            db.commit()
        return {"claim_ref": claim_ref, "round": round_, "items": len(items)}

    # ---- reading -------------------------------------------------------------------------------------------------
    def get(self, tenant: str, package_id: int) -> dict:
        with self.sessions() as db:
            row = db.get(RecoveryPackage, package_id)
            if row is None or row.tenant_id != tenant:
                raise NotFound(str(package_id))
            signature = (readiness.source_signature(self.sessions, tenant, row.claim_ref)
                         if row.status in (STATUS_DRAFT, STATUS_APPROVED) else None)
            return {**self._row(row), "body": row.body,
                    "readiness": readiness.assess(row.body, row.status, current_signature=signature)}

    def queue(self, tenant: str, payer: str | None = None, status: str | None = None, limit: int | None = 200,
              sites: frozenset[int] | None = None) -> list[dict]:
        """`sites`: only these branches' claims (rcm.admin.branches); None = the whole hospital."""
        with self.sessions() as db:
            in_tenant = Claim.tenant_id == tenant
            own = [branches.clause(Claim.site_id, sites)] if sites is not None else []
            claims = {c.id: c for c in db.scalars(select(Claim).where(in_tenant, *own, *([Claim.payer == payer] if payer else [])))}
            amounts = {(cid, seq): amount for cid, seq, amount in db.execute(
                select(ClaimItem.claim_id, ClaimItem.seq, ClaimItem.amount).join(Claim, Claim.id == ClaimItem.claim_id)
                .where(in_tenant))}
            latest: dict[tuple[int, int], ClaimDecision] = {}
            for d in db.scalars(select(ClaimDecision).join(Claim, Claim.id == ClaimDecision.claim_id).where(in_tenant)):
                key = (d.claim_id, d.item_seq)
                if key not in latest or d.round > latest[key].round:
                    latest[key] = d
            packages: dict[str, RecoveryPackage] = {}
            for p in db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                              RecoveryPackage.status != STATUS_SUPERSEDED)):
                if p.claim_ref not in packages or (p.round, p.id) > (packages[p.claim_ref].round, packages[p.claim_ref].id):
                    packages[p.claim_ref] = p
            cut: dict[int, list[tuple[int, ClaimDecision]]] = {}
            for (cid, seq), d in latest.items():
                if cid in claims and d.outcome != "approved":
                    cut.setdefault(cid, []).append((seq, d))
            windows = Toolbox(self.sessions, tenant).resubmission_windows()
            rows = []
            for cid, items in cut.items():
                c = claims[cid]
                latest_package = packages.get(c.claim_ref)
                if status and (latest_package.status if latest_package else "new") != status:
                    continue
                decided = max(d.decided_on for _s, d in items)
                waiting = latest_package is not None and latest_package.status == STATUS_SENT and any(
                    (cid, seq) not in latest or latest[(cid, seq)].round <= latest_package.round
                    for seq in sent_items(latest_package.body))
                rows.append({"claim_ref": c.claim_ref, "payer": c.payer, "payer_ar": arabic_name(c.payer),
                             "service_date": c.service_date, "site_id": c.site_id,
                             "denied_items": len(items),
                             "at_stake": round(sum(amounts.get((cid, seq), 0.0) - d.approved_amount for seq, d in items), 2),
                             "decided_on": decided,
                             # the hospital's deadline to answer the latest denial; none while the payer holds the ball
                             "deadline": None if waiting else min(for_item(windows, c.payer, c.service_date,
                                 {"decided_on": d.decided_on, "received_on": d.received_on})["date"] for _s, d in items),
                             # when a sent package must be answered (art. 90-14); a late payer can be escalated
                             "payer_due": (latest_package.sent_on or decided) + timedelta(days=PAYER_REVIEW_DAYS)
                             if waiting and latest_package is not None else None,
                             "package": self._row(latest_package) if latest_package else None})
        today = date.today()

        def urgency(r: dict[str, Any]) -> tuple:
            """Live deadlines first (soonest first), then late payer answers, then answers awaited, then lapsed
            deadlines; within a group the larger expected recovery and amount first."""
            if r["deadline"] is not None and r["deadline"] >= today:
                group, when = 0, r["deadline"]
            elif r["payer_due"] is not None:
                group, when = (1 if r["payer_due"] < today else 2), r["payer_due"]
            else:
                group, when = 3, date.min
            return group, when, -((r["package"] or {}).get("priority") or 0), -r["at_stake"]

        rows.sort(key=urgency)
        return rows if limit is None else rows[:limit]

    def patterns(self, tenant: str, min_total: float = 0.0, sites: frozenset[int] | None = None) -> list[dict]:
        totals = Toolbox(self.sessions, tenant).denial_patterns(sites)
        return sorted(({"payer": p, "payer_ar": arabic_name(p), "reason_code": c, "at_stake": round(v, 2)}
                       for (p, c), v in totals.items() if v >= min_total), key=lambda r: -r["at_stake"])

    def summary(self, tenant: str, sites: frozenset[int] | None = None) -> dict:
        with self.sessions() as db:
            own = [branches.clause(Claim.site_id, sites)] if sites is not None else []
            refs = select(Claim.claim_ref).where(Claim.tenant_id == tenant, *own)
            packages = db.scalars(select(RecoveryPackage).where(RecoveryPackage.tenant_id == tenant,
                                                                *([RecoveryPackage.claim_ref.in_(refs)] if own else []))).all()
            claim_ids = select(Claim.id).where(Claim.tenant_id == tenant, *own)
            decisions = db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id.in_(claim_ids))).all()
        first: dict[tuple[int, int], float] = {}
        last: dict[tuple[int, int], ClaimDecision] = {}
        for d in decisions:
            key = (d.claim_id, d.item_seq)
            if d.round == 1:
                first[key] = d.approved_amount
            if key not in last or d.round > last[key].round:
                last[key] = d
        recovered = sum(max(0.0, d.approved_amount - first.get(k, 0.0)) for k, d in last.items() if d.round > 1)
        by_status: dict[str, int] = {}
        for p in packages:
            by_status[p.status] = by_status.get(p.status, 0) + 1
        live = [p for p in packages if p.status in (STATUS_DRAFT, STATUS_APPROVED, STATUS_SENT)]
        return {"packages": by_status, "expected_recovery": round(sum(p.priority for p in live), 2),
                "recovered": round(recovered, 2)}

    @staticmethod
    def _row(row: RecoveryPackage) -> dict:
        body = row.body or {}
        return json_safe({
            "id": row.id, "claim_ref": row.claim_ref, "round": row.round, "status": row.status, "agent": row.agent,
            "version": row.version,
            "readiness": readiness.assess(body, row.status),
            "payer": row.payer, "payer_ar": arabic_name(row.payer), "at_stake": row.at_stake, "priority": row.priority,
            "deadline": row.deadline,
            "sending": row.sending, "created_at": row.created_at, "created_by": row.created_by,
            "desk": package_desk(body), "reviewed_at": row.reviewed_at,
            "reviewed_by": row.reviewed_by, "sent_on": row.sent_on,
            "actions": [{k: a.get(k, "") if k == "note_ar" else a[k]
                         for k in ("item_seq", "action", "route", "reason_code", "note", "note_ar", "confidence", "at_stake")}
                        for a in body.get("actions", [])],
            "tasks": body.get("tasks", []),
        })
