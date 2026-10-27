import importlib.util
from datetime import date, timedelta
from pathlib import Path

import pytest

from rcm.world import kb
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world

_spec = importlib.util.spec_from_file_location("world_fixtures", Path(__file__).parents[1] / "unit" / "world" / "conftest.py")
_fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_fixtures)


@pytest.fixture(scope="module")
def small_world():
    base = BasePopulation.from_frame(_fixtures.make_clean_frame(800), source={"path": "synthetic test frame"})
    return generate_world(base, WorldConfig(seed=5, claims=200, rates=dict(_fixtures.BOOSTED)))


@pytest.fixture()
def sandbox(client, small_world):
    kb.write_world(client.app.state.sessions, small_world, "sandbox")
    return small_world


def test_queue_prepare_review_and_answer(client, token, sandbox):
    viewer, operator = token("viewer", tenant="sandbox"), token("operator", tenant="sandbox")
    queue = client.get("/v1/recovery/queue", headers=viewer).json()["claims"]
    assert queue and all(r["package"] is None for r in queue)
    case = next(c for c in sandbox.cases if c["issues"][0]["mechanism"] == "coverage_wrongly_denied")
    assert client.post(f"/v1/recovery/claims/{case['claim_ref']}/prepare", headers=viewer).status_code == 403
    r = client.post(f"/v1/recovery/claims/{case['claim_ref']}/prepare", headers=operator)
    assert r.status_code == 201, r.text
    package = r.json()
    assert package["status"] == "draft" and package["actions"][0]["action"] == "appeal"
    body = client.get(f"/v1/recovery/packages/{package['id']}", headers=viewer).json()["body"]
    assert "[1]" in body["letter_en"] and body["citations"]
    bad = client.post(f"/v1/recovery/packages/{package['id']}/approve", json={"letter_en": "Pay SAR 123456 now."}, headers=operator)
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "recovery_state"
    assert client.post(f"/v1/recovery/packages/{package['id']}/approve", json={"note": "ok"}, headers=operator).json()["status"] == "approved"
    sent = client.post(f"/v1/recovery/packages/{package['id']}/sent", json={"sent_on": str(date(2026, 1, 5))}, headers=operator)
    assert sent.json()["status"] == "sent" and sent.json()["sent_on"] == "2026-01-05"
    items = [{"item_seq": i["item_seq"], "outcome": "approved", "approved_amount": i["billed"]} for i in case["issues"]]
    answer = client.post(f"/v1/recovery/claims/{case['claim_ref']}/responses",
                         json={"decided_on": str(date(2026, 1, 5) + timedelta(days=9)), "items": items}, headers=operator)
    assert answer.status_code == 201 and answer.json()["round"] == 2
    summary = client.get("/v1/recovery/summary", headers=viewer).json()
    assert summary["recovered"] > 0 and summary["packages"]["sent"] == 1
    assert case["claim_ref"] not in {r["claim_ref"] for r in client.get("/v1/recovery/queue", headers=viewer).json()["claims"]}


def test_patterns_and_errors(client, token, sandbox):
    viewer = token("viewer", tenant="sandbox")
    patterns = client.get("/v1/recovery/patterns?min_total=1", headers=viewer).json()["patterns"]
    assert patterns and {"payer", "reason_code", "at_stake"} <= set(patterns[0])
    assert client.post("/v1/recovery/claims/CLM-NOPE/prepare", headers=token("operator", tenant="sandbox")).status_code == 404
    assert client.get("/v1/recovery/packages/999999", headers=viewer).status_code == 404
    assert client.get("/v1/recovery/queue", headers=token("viewer", tenant="demo")).json()["claims"] == []  # tenant-scoped
