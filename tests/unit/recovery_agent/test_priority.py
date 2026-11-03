"""The order of the work: expected money with its basis, the 15 days running out, and the sorts a person picks."""

from datetime import date, timedelta

import pytest

from rcm.recovery_agent import priority

TODAY = date(2026, 11, 3)


def row(ref, at_stake, *, bucket="ready", action="appeal", confidence=0.9, code="BE-1-4", payer="BUPA", left=10,
        waiting=False):
    return {"claim_ref": ref, "item_seq": 1, "at_stake": at_stake, "bucket": bucket, "action": action,
            "confidence": confidence, "code": code, "payer": payer, "waiting": waiting,
            "deadline": None if left is None else TODAY + timedelta(days=left)}


def test_the_chance_always_has_its_basis():
    assert priority.chance(row("A", 100)) == (0.9, "agent")
    assert priority.chance(row("A", 100, action="clinician_task", confidence=0, code="MN-1-1")) == (0.65, "prior")
    assert priority.chance(row("A", 100, action="human_review", confidence=0, code="CV-1-8")) == (0.03, "prior")
    assert priority.chance(row("A", 100, action="human_review", confidence=0, code=None)) == (0.5, "prior")
    assert priority.chance(row("A", 100, bucket="close")) == (0.0, "closed")
    measured = priority.chance(row("A", 100), learned=lambda payer, code: 0.4 if payer == "BUPA" else None)
    assert measured == (0.4, "measured")


def test_the_last_days_count_double_and_waiting_or_lapsed_lines_sink():
    assert priority.urgency(row("A", 1, left=15), TODAY) == 1.0
    assert priority.urgency(row("A", 1, left=0), TODAY) == 2.0
    assert priority.urgency(row("A", 1, left=-1), TODAY) == priority.LAPSED
    assert priority.urgency(row("A", 1, waiting=True), TODAY) == 0.0
    assert priority.urgency(row("A", 1, left=None), TODAY) == 1.0


def test_the_default_order_is_the_money_likely_back_today_and_other_sorts_are_offered():
    rows = [row("BIG-LATER", 1000, left=14), row("SMALL-NOW", 600, left=0), row("CLOSED", 5000, bucket="close"),
            row("WAITING", 9000, waiting=True)]
    priority.annotate(rows, TODAY)
    assert [r["claim_ref"] for r in priority.order(rows)] == ["SMALL-NOW", "BIG-LATER", "WAITING", "CLOSED"]
    assert rows[0]["expected"] == 900.0 and rows[0]["basis"] == "agent"
    assert [r["claim_ref"] for r in priority.order(rows, "amount")][0] == "WAITING"
    assert [r["claim_ref"] for r in priority.order(rows, "amount", descending=False)][0] == "SMALL-NOW"
    assert [r["claim_ref"] for r in priority.order(rows, "deadline")] == ["SMALL-NOW", "CLOSED", "WAITING", "BIG-LATER"]
    assert [r["claim_ref"] for r in priority.order(rows, "claim")] == ["BIG-LATER", "CLOSED", "SMALL-NOW", "WAITING"]
    with pytest.raises(ValueError):
        priority.order(rows, "nonsense")
