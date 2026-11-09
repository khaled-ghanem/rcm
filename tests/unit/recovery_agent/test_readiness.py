"""Workflow contracts across the designed denial cases, stale drafts and human correction review."""

from __future__ import annotations

import re
from datetime import timedelta
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from rcm.db.models import AuditLog
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.db.world_models import Claim, ClaimDecision, ClaimDocument, RecoveryPackage, RecoveryResolution
from rcm.recovery_agent import triage
from rcm.recovery_agent.agent import PlaybookAgent
from rcm.recovery_agent.deadlines import today
from rcm.recovery_agent.evaluation import bench
from rcm.recovery_agent.readiness import assess
from rcm.recovery_agent.service import FourEyes, RecoveryError, RecoveryService, ReplyBlocked
from rcm.recovery_agent.tools import Toolbox
from rcm.recovery_agent.triage import TriageService

TENANT = "quality-synthetic"


@pytest.fixture()
def quality(tmp_path, monkeypatch):
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr("rcm.db.crypto.cipher", lambda: cipher)
    engine = make_engine(f"sqlite:///{tmp_path / 'quality.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    bench.write_bench(sessions, TENANT)
    yield sessions, RecoveryService(sessions)
    engine.dispose()


def correction_review(seq=1):
    return [{"item_seq": seq, "source_reference": "HIS-SYNTHETIC-RECORD-ONLY",
             "change": "Verified principal diagnosis type against the original coded record", "confirmed": True}]


def test_every_ready_line_has_the_same_verified_sending_action_in_its_reply(quality):
    sessions, _ = quality
    lines = TriageService(sessions).items(TENANT)
    agent = PlaybookAgent(sessions, TENANT)
    for line in lines:
        if line["bucket"] != "ready":
            continue
        reply = agent.prepare("quality-case", line["claim_ref"], 1, [])
        action = reply.action_for(line["item_seq"])
        assert action is not None and action.action in {"appeal", "request_reason"}, line["claim_ref"]
        assert action.action == line["action"]
        assert not any(t["kind"] in {"review", "emergency_care"} and
                       t.get("item_seq") in (None, line["item_seq"]) for t in reply.tasks)
    for ref in ("SAMPLE-01", "SAMPLE-02", "SAMPLE-03", "SAMPLE-04"):
        line = next(row for row in lines if row["claim_ref"] == ref)
        assert line["bucket"] == "review" and line["work_kind"] == "correction"


def test_old_draft_is_detected_without_rewriting_its_history_and_cannot_be_approved(quality):
    sessions, service = quality
    made = service.prepare(TENANT, "SAMPLE-04", "preparer")
    with sessions.begin() as db:
        row = db.get(RecoveryPackage, made["id"])
        body = dict(row.body)
        body.pop("preparation")
        body["actions"][0]["action"] = "human_review"
        row.body, row.sending = body, False
    reply = service.get(TENANT, made["id"])
    assert reply["readiness"]["state"] == "stale"
    assert reply["actions"][0]["action"] == "human_review"
    with pytest.raises(ReplyBlocked):
        service.review(TENANT, made["id"], "approve", "approver")
    fresh = service.prepare(TENANT, "SAMPLE-04", "preparer")
    assert fresh["id"] != made["id"] and fresh["actions"][0]["action"] == "correct"
    assert service.get(TENANT, made["id"])["status"] == "superseded"
    assert fresh["readiness"]["state"] == "ready_for_review"


def test_correction_requires_a_complete_separately_audited_human_review(quality):
    sessions, service = quality
    made = service.prepare(TENANT, "SAMPLE-03", "preparer")
    for invalid in (None, [], correction_review(99), correction_review() * 2,
                    [{**correction_review()[0], "confirmed": False}]):
        with pytest.raises(ReplyBlocked):
            service.review(TENANT, made["id"], "approve", "approver", correction_reviews=invalid)
    with pytest.raises(FourEyes):
        service.review(TENANT, made["id"], "approve", "preparer", four_eyes=True,
                       correction_reviews=correction_review())
    approved = service.review(TENANT, made["id"], "approve", "independent-approver", four_eyes=True,
                              correction_reviews=correction_review())
    assert approved["status"] == "approved"
    detail = service.get(TENANT, made["id"])
    assert detail["body"]["correction_reviews"][0]["reviewed_by"] == "independent-approver"
    with sessions() as db:
        raw = db.scalar(text("select body from recovery_packages where id=:id"), {"id": made["id"]})
        assert "HIS-SYNTHETIC-RECORD-ONLY" not in raw and '"enc"' in raw
        events = db.scalars(select(AuditLog).where(AuditLog.action == "recovery_approve")).all()
        assert len(events) == 1 and "HIS-SYNTHETIC" not in str(events[0].detail)


def test_a_source_change_blocks_sending_even_after_an_approval(quality):
    sessions, service = quality
    made = service.prepare(TENANT, "SAMPLE-03", "preparer")
    approved = service.review(TENANT, made["id"], "approve", "approver", correction_reviews=correction_review())
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == "SAMPLE-03"))
        claim.diagnoses = ["Z00.0"]
    detail = service.get(TENANT, made["id"])
    assert detail["readiness"]["state"] == "stale" and not detail["readiness"]["can_mark_sent"]
    with pytest.raises(ReplyBlocked):
        service.review(TENANT, made["id"], "sent", "clerk", expected_version=approved["version"])
    assert service.get(TENANT, made["id"])["status"] == "approved"


def test_paid_item_and_changed_payer_answer_invalidate_an_unsent_draft(quality):
    sessions, service = quality
    made = service.prepare(TENANT, "SAMPLE-04", "preparer")
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == "SAMPLE-04"))
        decision = db.scalar(select(ClaimDecision).where(ClaimDecision.claim_id == claim.id))
        decision.outcome, decision.approved_amount, decision.approved_qty = "partial", 100, 0.2
    assert service.get(TENANT, made["id"])["readiness"]["state"] == "stale"
    fresh = service.prepare(TENANT, "SAMPLE-04", "preparer")
    assert all(a["route"] != "corrected_resubmission" for a in fresh["actions"])
    assert all(step["kind"] != "resubmission" for step in service.get(TENANT, fresh["id"])["body"]["sheet"])


def test_readiness_never_turns_missing_evidence_or_a_global_review_task_into_a_sendable_reply():
    action = {"item_seq": 1, "action": "appeal", "route": "justified_resubmission",
              "assertions": [{"key": "necessity_documented", "evidence": ["absent"]}]}
    body = {"actions": [action], "letter_en": "Evidence needs checking", "evidence": [],
            "tasks": [{"kind": "review", "item_seq": None}]}
    state = assess(body, "draft")
    assert {"stale_reply", "unsupported_assertion", "unresolved_verification"} <= set(state["blockers"])
    assert not state["can_approve"]
    # A sent record stays historical even when current preparation rules have changed.
    assert assess(body, "sent")["state"] == "sent"


def test_correction_with_fix_resend_kind_does_not_require_an_appeal_route():
    body = {"actions": [{"item_seq": 1, "action": "correct", "correction": "fix_resend"}]}
    assert "missing_route" not in assess(body, "draft")["blockers"]


def test_appeal_without_a_route_is_blocked():
    body = {"actions": [{"item_seq": 1, "action": "appeal"}]}
    assert "missing_route" in assess(body, "draft")["blockers"]


def test_old_document_reading_cannot_quote_text_that_has_been_removed(quality):
    sessions, _ = quality
    n = next(i for i, c in enumerate(bench.CASES, start=1) if c.on_file and c.lines[0].reasons == ("MN-1-1",))
    ref = bench.claim_ref(n)
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == ref))
        doc = db.scalar(select(ClaimDocument).where(ClaimDocument.claim_id == claim.id))
        section = doc.sections[0]
        db.add(RecoveryResolution(tenant_id=TENANT, claim_ref=ref, item_seq=1, doc_type=doc.doc_type,
                                 doc_ref=doc.doc_ref, sufficient=True, created_by="synthetic-reviewer",
                                 body={"found": [{"section": section["ref"], "quote": re.sub(r"\s+", " ", section["text"]).strip()}]}))
    agent = PlaybookAgent(sessions, TENANT)
    before = agent.prepare("test", ref, 1, [])
    assert before.actions[0].action == "appeal"
    with sessions.begin() as db:
        doc = db.scalar(select(ClaimDocument).join(Claim, Claim.id == ClaimDocument.claim_id).where(
            Claim.tenant_id == TENANT, Claim.claim_ref == ref))
        doc.sections = [{**s, "text": "Seen today. No indication recorded."} for s in doc.sections]
    after = agent.prepare("test", ref, 1, [])
    assert after.actions[0].action != "appeal"
    assert not after.sending()


def test_worklist_cache_is_bounded_and_decision_refresh_rechecks_in_place_edits(quality, monkeypatch):
    sessions, _ = quality
    clock = [0.0]
    monkeypatch.setattr(triage, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    service = TriageService(sessions)
    first = service.items(TENANT)
    first[0]["summary_en"] = "a caller must not change another caller's cached worklist"
    assert service.items(TENANT)[0]["summary_en"] != first[0]["summary_en"]
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == "SAMPLE-04"))
        decision = db.scalar(select(ClaimDecision).where(ClaimDecision.claim_id == claim.id))
        decision.reason_codes = ["CV-1-8"]
    fresh = next(row for row in service.items(TENANT, refresh=True) if row["claim_ref"] == "SAMPLE-04")
    assert fresh["pathway"] == "patient_collection"
    # A plain worklist read also expires without a change to aggregate row counts/IDs.
    clock[0] += triage.CACHE_TTL_SECONDS + 1
    assert next(row for row in service.items(TENANT) if row["claim_ref"] == "SAMPLE-04")["code"] == "CV-1-8"


def test_duplicate_decisions_do_not_rest_on_dates_alone(quality):
    sessions, service = quality
    ref = next(bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1) if c.key == "true-duplicate")
    first = service.prepare(TENANT, ref, "preparer")
    assert first["actions"][0]["action"] == "human_review" and not first["sending"]
    assert service.get(TENANT, first["id"])["body"]["evidence"]  # comparison evidence is visible to the specialist
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == ref))
        other = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.member_key == claim.member_key,
                                             Claim.claim_ref != ref))
        other.service_date -= timedelta(days=1)
    second = service.prepare(TENANT, ref, "preparer")
    assert second["actions"][0]["action"] == "human_review" and not second["sending"]
    detail = service.get(TENANT, second["id"])
    assert "Different dates alone" in detail["actions"][0]["note"]
    assert detail["body"]["sheet"] == []


def test_history_uses_latest_adjudication_not_a_superseded_approval(quality):
    sessions, _ = quality
    ref = next(bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1) if c.key == "true-duplicate")
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == ref))
        other = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.member_key == claim.member_key,
                                             Claim.claim_ref != ref))
        decision = db.scalar(select(ClaimDecision).where(ClaimDecision.claim_id == other.id))
        member, payer, other_ref = claim.member_key, claim.payer, other.claim_ref
        service_code = bench.CASES[next(i for i, c in enumerate(bench.CASES) if c.key == "true-duplicate")].lines[0].code
        db.add(ClaimDecision(claim_id=other.id, item_seq=1, round=2, outcome="denied", approved_amount=0,
                             approved_qty=0, reason_codes=["CV-1-4"], decided_on=decision.decided_on + timedelta(days=1)))
    tools = Toolbox(sessions, TENANT)
    current = next(e for e in tools.claim_history(member, payer, service_code, exclude=ref) if e.data["claim_ref"] == other_ref)
    assert current.data["outcome"] == "denied" and current.data["paid"] == 0
    assert not tools.paid_items(payer, service_code, exclude=ref)
    stats = tools.service_stats(payer, service_code, exclude=ref)
    assert stats["paid"] == 0 and stats["not_covered"] == 1


def test_no_draft_is_created_for_a_fully_accepted_claim(quality):
    sessions, service = quality
    with sessions.begin() as db:
        claim = db.scalar(select(Claim).where(Claim.tenant_id == TENANT, Claim.claim_ref == "SAMPLE-04"))
        decision = db.scalar(select(ClaimDecision).where(ClaimDecision.claim_id == claim.id))
        decision.outcome, decision.approved_amount, decision.approved_qty = "approved", 450, 1
    with pytest.raises(ReplyBlocked, match="no remaining denied items"):
        service.prepare(TENANT, "SAMPLE-04", "preparer")
    with sessions() as db:
        assert db.scalar(select(RecoveryPackage).where(RecoveryPackage.claim_ref == "SAMPLE-04")) is None


def test_future_sending_cannot_move_an_approved_reply_to_the_payer_queue(quality):
    _, service = quality
    made = service.prepare(TENANT, "SAMPLE-03", "preparer")
    service.review(TENANT, made["id"], "approve", "approver", correction_reviews=correction_review())
    with pytest.raises(RecoveryError, match="future"):
        service.review(TENANT, made["id"], "sent", "clerk", sent_on=today() + timedelta(days=1))
    assert service.get(TENANT, made["id"])["status"] == "approved"
