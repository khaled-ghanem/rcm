import json

from fastapi.testclient import TestClient
from tests.api.test_batches import upload

from rcm.advice.service import AdviceService
from rcm.api.app import create_app

GOOD = {"headline": "Check this line before sending.", "steps": ["Review the documentation for this service."], "why": []}


class Fake:
    model = "fake"

    def __init__(self, answer=GOOD):
        self.answer, self.calls = answer, 0

    def generate_json(self, system, prompt):
        self.calls += 1
        return json.dumps(self.answer if "ADVICE" not in prompt else {"grounded": True, "problems": []})


def flagged_row(client, token, batch_id):
    lines = client.get(f"/v1/batches/{batch_id}/lines?view=needs_action&page_size=5", headers=token("viewer")).json()["lines"]
    return lines[0]["row"] if lines else None


def test_advice_without_a_key_returns_the_standard_wording(client, token, synthetic_csv, tmp_path):
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=120).json()["batch_id"]
    row = flagged_row(client, token, batch_id)
    assert row is not None
    r = client.get(f"/v1/batches/{batch_id}/lines/{row}/advice", headers=token("viewer"))
    assert r.status_code == 200 and r.json()["source"] == "template" and r.json()["fallback_reason"] == "llm_disabled"


def test_advice_with_a_model_is_verified_cached_and_tenant_scoped(settings, service, token, synthetic_csv, tmp_path):
    fake = Fake()
    client = TestClient(create_app(settings, service, AdviceService(fake)), raise_server_exceptions=False)
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=120).json()["batch_id"]
    row = flagged_row(client, token, batch_id)
    url = f"/v1/batches/{batch_id}/lines/{row}/advice"
    first = client.get(url, headers=token("viewer")).json()
    assert first["source"] == "llm" and first["steps"] == GOOD["steps"] and first["cached"] is False
    calls = fake.calls
    assert client.get(url, headers=token("viewer")).json()["cached"] is True and fake.calls == calls
    assert client.get(url, headers=token("viewer", tenant="other")).status_code == 404


def test_green_lines_never_reach_the_model(settings, service, token, synthetic_csv, tmp_path):
    fake = Fake()
    client = TestClient(create_app(settings, service, AdviceService(fake)), raise_server_exceptions=False)
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=120).json()["batch_id"]
    green = client.get(f"/v1/batches/{batch_id}/lines?view=all&light=green&page_size=1", headers=token("viewer")).json()["lines"]
    assert green
    r = client.get(f"/v1/batches/{batch_id}/lines/{green[0]['row']}/advice", headers=token("viewer")).json()
    assert r["source"] == "template" and r["fallback_reason"] == "not_flagged" and fake.calls == 0


def test_unknown_row_and_bad_language(client, token, synthetic_csv, tmp_path):
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=60).json()["batch_id"]
    assert client.get(f"/v1/batches/{batch_id}/lines/99999/advice", headers=token("viewer")).status_code == 404
    assert client.get(f"/v1/batches/{batch_id}/lines/2/advice?lang=fr", headers=token("viewer")).status_code == 422


def test_lines_carry_factors_with_a_kind(client, token, synthetic_csv, tmp_path):
    batch_id = upload(client, token, synthetic_csv, tmp_path, n=200).json()["batch_id"]
    lines = client.get(f"/v1/batches/{batch_id}/lines?view=needs_action&page_size=50", headers=token("viewer")).json()["lines"]
    factors = [f for ln in lines for f in ln["factors"]]
    assert factors and {f["kind"] for f in factors} <= {"actionable", "context"}
    assert all(ln["factors"] == [] for ln in client.get(f"/v1/batches/{batch_id}/lines?view=all&light=green&page_size=20",
                                                        headers=token("viewer")).json()["lines"])
