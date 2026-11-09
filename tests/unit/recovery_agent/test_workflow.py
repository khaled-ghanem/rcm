"""Receipt provenance, partial replies, isolation, and encrypted reply persistence."""
from datetime import date

import pandas as pd
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text
from sqlalchemy.orm.exc import StaleDataError

from rcm.config import get_settings
from rcm.db.models import Base
from rcm.db.session import make_engine, make_session_factory
from rcm.db.world_models import Claim, ClaimDecision, ClaimItem, RecoveryPackage
from rcm.recovery_agent.deadlines import DeadlineWindows, Window, describe
from rcm.recovery_agent.outcomes import load_responses
from rcm.recovery_agent.reencrypt import rewrite
from rcm.recovery_agent.service import RecoveryError, RecoveryService
from rcm.recovery_agent.workflow import followup


@pytest.fixture()
def replies(monkeypatch):
    monkeypatch.setattr(get_settings(), "data_key", "")
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    sessions = make_session_factory(engine)
    with sessions() as db:
        claim = Claim(tenant_id="hospital", claim_ref="C1", member_key="anon", payer="PAYER", site_id=7,
                      encounter_type="outpatient", service_date=date(2026, 1, 1), submitted_on=date(2026, 1, 2), origin="synthetic")
        db.add(claim)
        db.flush()
        for seq in (1, 2, 3):
            db.add(ClaimItem(claim_id=claim.id, seq=seq, service_code=f"S{seq}", quantity=1, unit_price=100,
                             amount=100, invoice_no="I1"))
            db.add(ClaimDecision(claim_id=claim.id, item_seq=seq, round=1, outcome="denied", approved_amount=0,
                                 decided_on=date(2026, 1, 5)))
        db.add(RecoveryPackage(tenant_id="hospital", claim_ref="C1", payer="PAYER", round=1, status="sent",
                               agent="playbook-v1", sending=True, created_by="preparer", sent_on=date(2026, 1, 10),
                               body={"actions": [{"item_seq": n, "action": "appeal", "reason_code": "BE-1-4", "route": "re_adjudication", "note": "Review", "confidence": .8, "at_stake": 100} for n in (1, 2)],
                                     "evidence": [{"text": "private clinical excerpt"}]}))
        db.commit()
    yield sessions
    engine.dispose()


def test_deadline_uses_actual_receipt_and_marks_missing_policy_or_receipt():
    decision = {"decided_on": date(2026, 1, 5), "received_on": date(2026, 1, 9)}
    documented = Window(days=30, source="payer_setting", reference="Signed policy v2", documented=True)
    info = describe(documented, decision)
    assert info["date"] == date(2026, 2, 8) and info["start_event"] == "received" and not info["estimated"]
    assert describe(Window(), decision)["estimated"]
    assert describe(documented, {"decided_on": date(2026, 1, 5)})["estimated"]
    assert describe(Window(documented=True, synthetic=True), decision)["estimated"]
    windows = DeadlineWindows({"P": documented}, [(1, "P", date(2025, 1, 1), None)], {1: Window(days=15)})
    assert windows("P", date(2026, 1, 1)) == 30
    assert windows.policy("OTHER", date(2026, 1, 1)).source == "operational_default"


def test_partial_response_keeps_unanswered_lines_waiting_and_retains_full_acceptance(replies):
    svc = RecoveryService(replies)
    svc.record_response("hospital", "C1", date(2026, 1, 12), [{"item_seq": 1, "outcome": "approved", "approved_amount": 100}], "clerk",
                        received_on=date(2026, 1, 14))
    row = followup(replies, "hospital")[0]
    assert row["stage"] == "waiting" and row["pending_items"] == [2] and row["answered_items"] == [1]
    with pytest.raises(RecoveryError, match="not recorded"):
        svc.prepare("hospital", "C1", "preparer")
    with pytest.raises(RecoveryError, match="already recorded"):
        svc.record_response("hospital", "C1", date(2026, 1, 12), [{"item_seq": 1, "outcome": "approved"}], "clerk")
    with pytest.raises(RecoveryError, match="unknown item"):
        svc.record_response("hospital", "C1", date(2026, 1, 12), [{"item_seq": 3, "outcome": "approved"}], "clerk")
    svc.record_response("hospital", "C1", date(2026, 1, 15), [{"item_seq": 2, "outcome": "approved", "approved_amount": 100}], "clerk")
    row = followup(replies, "hospital")[0]
    assert row["stage"] == "answered" and row["next_action"] == "reconcile" and row["pending_items"] == []
    assert followup(replies, "other") == []
    assert followup(replies, "hospital", frozenset({8})) == []
    assert len(followup(replies, "hospital", frozenset({7}))) == 1


def test_internal_rejection_is_not_reported_as_a_payer_answer(replies, monkeypatch):
    monkeypatch.setattr("rcm.recovery_agent.workflow.today", lambda: date(2026, 11, 5))
    with replies() as db:
        db.get(RecoveryPackage, 1).status = "rejected"
        db.commit()
    row = followup(replies, "hospital")[0]
    assert row["stage"] == "to_approve" and row["next_action"] == "revise"
    assert row["deadline"] == row["deadline_info"]["date"]
    assert row["answered_items"] == []
    assert row["overdue"]  # preparation targets count too, while the case remains open for review


def test_response_import_preserves_line_dates_and_does_not_invent_missing_dates(replies):
    svc = RecoveryService(replies)
    frame = pd.DataFrame([
        {"claim_ref": "C1", "item_seq": 1, "outcome": "partial", "approved_amount": 50, "decided_on": "2026-01-12", "received_on": "2026-01-14"},
        {"claim_ref": "C1", "item_seq": 2, "outcome": "denied", "approved_amount": 0, "decided_on": "2026-01-15"},
    ])
    assert load_responses(svc, replies, "hospital", "clerk", frame) == {"claims": 1, "lines": 2, "skipped": 0}
    with replies() as db:
        rows = db.scalars(select(ClaimDecision).where(ClaimDecision.round == 2).order_by(ClaimDecision.item_seq)).all()
        assert rows[0].received_on == date(2026, 1, 14)
        assert rows[1].decided_on == date(2026, 1, 15) and rows[1].received_on is None
    missing = pd.DataFrame([{"claim_ref": "C1", "item_seq": 2, "outcome": "denied"}])
    assert load_responses(svc, replies, "hospital", "clerk", missing)["skipped"] == 1


def test_response_import_respects_branch_access(replies):
    frame = pd.DataFrame([{"claim_ref": "C1", "item_seq": 1, "outcome": "approved",
                           "approved_amount": 100, "decided_on": "2026-01-12"}])
    svc = RecoveryService(replies)
    assert load_responses(svc, replies, "hospital", "clerk", frame, frozenset({8}))["skipped"] == 1
    with replies() as db:
        assert db.scalar(select(ClaimDecision).where(ClaimDecision.round == 2)) is None
    assert load_responses(svc, replies, "hospital", "clerk", frame, frozenset({7}))["lines"] == 1


@pytest.mark.parametrize("amount", [-1, 101, float("nan"), float("inf")])
def test_response_refuses_invalid_amounts_without_partial_writes(replies, amount):
    with pytest.raises(RecoveryError, match="accepted amount"):
        RecoveryService(replies).record_response("hospital", "C1", date(2026, 1, 12), [
            {"item_seq": 1, "outcome": "approved", "approved_amount": 100},
            {"item_seq": 2, "outcome": "partial", "approved_amount": amount}], "clerk")
    with replies() as db:
        assert db.scalar(select(ClaimDecision).where(ClaimDecision.round == 2)) is None


def test_encryption_backfill_is_explicit_and_preserves_legacy_evidence(replies, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_key", Fernet.generate_key().decode())
    assert rewrite(replies, "hospital") == 1
    with replies() as db:
        assert "private clinical excerpt" in db.execute(text("SELECT body FROM recovery_packages")).scalar_one()
    assert rewrite(replies, "other", apply=True) == 0
    assert rewrite(replies, "hospital", apply=True) == 1
    with replies() as db:
        raw = db.execute(text("SELECT body FROM recovery_packages")).scalar_one()
        assert '"enc"' in raw and "private clinical excerpt" not in raw
        assert db.scalar(select(RecoveryPackage)).body["evidence"][0]["text"] == "private clinical excerpt"


def test_concurrent_review_cannot_overwrite_a_newer_reply(replies):
    with replies() as first, replies() as second:
        a, b = first.get(RecoveryPackage, 1), second.get(RecoveryPackage, 1)
        a.review_note = "first reviewer"
        first.commit()
        b.review_note = "stale reviewer"
        with pytest.raises(StaleDataError):
            second.commit()


def test_review_checks_the_version_the_person_actually_read(replies):
    svc = RecoveryService(replies)
    seen = svc.get("hospital", 1)
    with replies() as db:
        row = db.get(RecoveryPackage, 1)
        row.status = "draft"
        row.review_note = "changed after the reviewer opened the page"
        db.commit()
    with pytest.raises(RecoveryError, match="changed during your review"):
        svc.review("hospital", 1, "approve", "reviewer", expected_version=seen["version"])


def test_preparation_does_not_replace_a_reply_approved_while_the_agent_worked(replies):
    from rcm.recovery_agent.types import Package

    with replies() as db:
        db.get(RecoveryPackage, 1).status = "draft"
        db.commit()

    class ConcurrentAgent:
        name = "test-concurrent"

        def prepare(self, *args):
            with replies() as db:
                db.get(RecoveryPackage, 1).status = "approved"
                db.commit()
            return Package(case_id="C1", claim_ref="C1", round=1, actions=[])

    svc = RecoveryService(replies, agent_factory=lambda *_: ConcurrentAgent())
    with pytest.raises(RecoveryError, match="changed during preparation"):
        svc.prepare("hospital", "C1", "preparer")
    with replies() as db:
        assert db.get(RecoveryPackage, 1).status == "approved"
        assert len(list(db.scalars(select(RecoveryPackage)))) == 1
