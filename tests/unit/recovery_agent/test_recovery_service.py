from datetime import date, timedelta

import pytest

from rcm.recovery_agent.service import NotFound, RecoveryError, RecoveryService
from rcm.recovery_agent.tools import Toolbox


@pytest.fixture()
def service(agent_sessions):
    return RecoveryService(agent_sessions)


def _case(world, mechanism):
    return next(c for c in world.cases if any(i["mechanism"] == mechanism for i in c["issues"])
                and all(i["recoverable"] for i in c["issues"]))


def test_the_full_round_trip(service, agent_world, tenant):
    case = _case(agent_world, "coverage_wrongly_denied")
    draft = service.prepare(tenant, case["claim_ref"], "agent-runner")
    assert draft["status"] == "draft" and draft["round"] == 1 and draft["sending"]
    assert all(a["action"] == "appeal" for a in draft["actions"])
    full = service.get(tenant, draft["id"])
    assert full["body"]["letter_ar"] and full["body"]["evidence"]
    with pytest.raises(RecoveryError, match="evidence does not contain"):
        service.review(tenant, draft["id"], "approve", "reviewer", letter_en=full["body"]["letter_en"] + " Total SAR 999999.")
    approved = service.review(tenant, draft["id"], "approve", "reviewer", note="checked",
                              letter_en=full["body"]["letter_en"] + "\nWe look forward to your reply.")
    assert approved["status"] == "approved" and approved["reviewed_by"] == "reviewer"
    with pytest.raises(RecoveryError):
        service.prepare(tenant, case["claim_ref"], "x") and service.review(tenant, draft["id"], "approve", "x")
    sent = service.review(tenant, draft["id"], "sent", "reviewer")
    assert sent["status"] == "sent"
    with pytest.raises(RecoveryError, match="not recorded"):
        service.prepare(tenant, case["claim_ref"], "agent-runner")  # waiting for the payer's answer
    claim = agent_world.claim(case["claim_ref"])
    answered = [{"item_seq": i["item_seq"], "outcome": "denied", "reason_codes": ["CV-2-1"],
                 "remark": "After review, the denial is maintained."} for i in case["issues"]]
    decided = max(d.decided_on for d in claim.decisions) + timedelta(days=10)
    assert service.record_response(tenant, case["claim_ref"], decided, answered, "clerk")["round"] == 2
    with pytest.raises(RecoveryError, match="already recorded"):
        service.record_response(tenant, case["claim_ref"], decided, answered, "clerk")
    second = service.prepare(tenant, case["claim_ref"], "agent-runner")
    assert second["round"] == 2
    assert {a["route"] for a in second["actions"] if a["action"] == "appeal"} <= {"contract_dispute"}  # escalated


def test_queue_summary_and_patterns(service, agent_world, tenant):
    queue = service.queue(tenant, limit=1000)
    assert queue and all(r["at_stake"] >= 0 and r["denied_items"] >= 1 for r in queue)
    assert len({r["claim_ref"] for r in queue}) == len(queue)
    summary = service.summary(tenant)
    assert set(summary) == {"packages", "expected_recovery", "recovered"}
    patterns = service.patterns(tenant, min_total=1.0)
    assert patterns == sorted(patterns, key=lambda r: -r["at_stake"]) and patterns[0]["reason_code"]


def test_unknown_claim_and_package(service, tenant):
    with pytest.raises(NotFound):
        service.prepare(tenant, "CLM-NOPE", "x")
    with pytest.raises(NotFound):
        service.get(tenant, 999_999)
    with pytest.raises(NotFound):
        service.get("another-tenant", 1)


def test_every_denial_has_a_deadline_and_the_queue_puts_live_ones_first(service, agent_world, tenant):
    windows = Toolbox(service.sessions, tenant).resubmission_windows()
    case = _case(agent_world, "pa_unlinked")
    draft = service.prepare(tenant, case["claim_ref"], "agent-runner")
    queue = service.queue(tenant, limit=None)
    for r in queue:
        if r["payer_due"] is None:
            assert r["deadline"] == r["decided_on"] + timedelta(days=windows(r["payer"], r["service_date"]))
        else:  # a sent package: the payer holds the ball
            assert r["deadline"] is None and r["package"]["status"] == "sent"
    row = next(r for r in queue if r["claim_ref"] == case["claim_ref"])
    assert row["deadline"] == draft["deadline"]  # the agent and the queue read the same windows
    today = date.today()

    def group(r):
        if r["deadline"] is not None and r["deadline"] >= today:
            return 0
        return (1 if r["payer_due"] < today else 2) if r["payer_due"] is not None else 3

    groups = [group(r) for r in queue]
    assert groups == sorted(groups)


class _Refiner:
    """A stand-in for the model-assisted agent: the playbook's package with a polished English letter."""

    name = "model-test"

    def __init__(self, sessions, tenant, fail=False):
        from rcm.recovery_agent.agent import PlaybookAgent

        self.inner, self.fail = PlaybookAgent(sessions, tenant), fail

    def prepare(self, *args):
        if self.fail:
            raise RuntimeError("the model is down")
        package = self.inner.prepare(*args)
        package.letter_en = package.letter_en + "\\nThank you for your review."
        return package


def test_the_rules_make_the_package_at_once_and_a_model_refines_it_after(agent_sessions, agent_world, tenant):
    service = RecoveryService(agent_sessions, refiner=lambda s, t: _Refiner(s, t))
    case = _case(agent_world, "coverage_wrongly_denied")
    draft = service.prepare(tenant, case["claim_ref"], "agent-runner")
    assert draft["agent"] == "playbook-v1"  # what the person sees at once, without the model
    assert service.refine(tenant, case["claim_ref"], draft["id"], "agent-runner")
    refined = service.get(tenant, draft["id"])  # the same package, refined in place
    assert refined["agent"] == "model-test" and refined["body"]["letter_en"].endswith("Thank you for your review.")
    # a draft reviewed before the model finishes is never overwritten; a failing model leaves the rules' package
    other = _case(agent_world, "document_not_attached")
    second = service.prepare(tenant, other["claim_ref"], "agent-runner")
    service.review(tenant, second["id"], "approve", "reviewer")
    assert not service.refine(tenant, other["claim_ref"], second["id"], "agent-runner")
    assert service.get(tenant, second["id"])["agent"] == "playbook-v1"
    broken = RecoveryService(agent_sessions, refiner=lambda s, t: _Refiner(s, t, fail=True))
    third = broken.prepare(tenant, _case(agent_world, "exclusion_misapplied")["claim_ref"], "agent-runner")
    assert not broken.refine(tenant, third["claim_ref"], third["id"], "agent-runner")
    assert broken.get(tenant, third["id"])["agent"] == "playbook-v1"
