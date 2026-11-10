import io

import pandas as pd
import pytest
from tests.api.test_batches import make_xlsx

from rcm.outcomes.words import WORDS

pytestmark = pytest.mark.filterwarnings("ignore")


def upload_adjudicated(client, token, synthetic_csv, tmp_path, n=600, lang="en", headers=None):
    client.app.state.settings.data_dir = tmp_path
    files = {"file": ("answers.xlsx", make_xlsx(synthetic_csv, n), "application/octet-stream")}
    return client.post(f"/v1/batches?kind=adjudicated&lang={lang}", files=files, headers=headers or token())


@pytest.fixture()
def loaded(client, token, synthetic_csv, tmp_path):
    r = upload_adjudicated(client, token, synthetic_csv, tmp_path)
    assert r.status_code == 202 and r.json()["kind"] == "adjudicated"
    return r.json()["batch_id"]


@pytest.mark.slow
def test_adjudicated_upload_is_kept_apart_from_the_auditor_history(client, token, loaded):
    assert client.get(f"/v1/batches/{loaded}", headers=token("viewer")).json()["status"] == "done"
    audit = client.get("/v1/batches", headers=token("viewer")).json()["batches"]
    answers = client.get("/v1/batches?kind=adjudicated", headers=token("viewer")).json()["batches"]
    assert [b["batch_id"] for b in answers] == [loaded] and audit == []


def test_file_without_answers_is_refused_with_a_clear_message(client, token, synthetic_csv, tmp_path):
    client.app.state.settings.data_dir = tmp_path
    frame = pd.read_excel(io.BytesIO(make_xlsx(synthetic_csv, 80)), dtype=object)
    buf = io.BytesIO()
    frame.drop(columns=["LastStatus", "ApprovedAmount", "ApprovedQuantity", "rejection_reason", "LastApprovalStaffRemarks", "LastApprovalDateTime"]).to_excel(buf, index=False)
    r = client.post("/v1/batches?kind=adjudicated", files={"file": ("x.xlsx", buf.getvalue(), "application/octet-stream")}, headers=token())
    status = client.get(f"/v1/batches/{r.json()['batch_id']}", headers=token("viewer")).json()
    assert status["status"] == "failed" and "no payer answers" in status["error"]


@pytest.mark.slow
def test_intelligence_has_the_executive_blocks(client, token, loaded):
    body = client.get("/v1/outcomes/intelligence?min_lines=5", headers=token("viewer")).json()
    assert body["empty"] is False
    k = body["kpis"]
    assert k["lines"] > 0 and 0 <= k["denial_rate"] <= 1 and k["denial_rate_low"] <= k["denial_rate"] <= k["denial_rate_high"]
    assert k["amount_denied"] >= 0 and body["trend"] and body["reasons"]
    assert body["backtest"]["assessed_lines"] > 0
    assert body["scope"]["files"] == 1 and body["scope"]["payers"]
    for row in body["hotspots"] + body["by_reason"]:
        assert row["what_if"] > 0 and row["rate_low"] > row["baseline_rate"] and row["lines"] >= 5
        assert row["owner_label"] and row["action_label"]


@pytest.mark.slow
def test_intelligence_is_arabic_without_english_words(client, token, loaded):
    body = client.get("/v1/outcomes/intelligence?lang=ar&min_lines=5", headers=token("viewer")).json()
    labels = [r[k] for r in body["reasons"] + body["hotspots"] + body["by_reason"] for k in r if k.endswith("_label") and k != "label"]
    assert labels and all(not any("a" <= c.lower() <= "z" for c in text) for text in labels)
    assert body["words"]["currency"] == WORDS["ar"]["currency"]


def test_intelligence_before_any_upload_is_empty(client, token):
    assert client.get("/v1/outcomes/intelligence", headers=token("viewer")).json() == {"empty": True}
    assert client.get("/v1/outcomes/recovery/cases", headers=token("viewer")).json()["cases"] == []


@pytest.mark.slow
def test_tenants_never_see_each_others_outcomes(client, token, loaded):
    other = client.get("/v1/outcomes/intelligence", headers=token("viewer", tenant="other")).json()
    assert other == {"empty": True}


@pytest.mark.slow
def test_filter_by_payer_and_month(client, token, loaded):
    scope = client.get("/v1/outcomes/intelligence?min_lines=5", headers=token("viewer")).json()["scope"]
    payer = scope["payers"][0]["value"]
    filtered = client.get("/v1/outcomes/intelligence", params={"payer": payer, "min_lines": 5}, headers=token("viewer")).json()
    assert filtered["kpis"]["lines"] <= scope["lines"]
    assert filtered["scope"] == scope  # the filters always describe the unfiltered data
    assert client.get("/v1/outcomes/intelligence?from_month=2020-13x", headers=token("viewer")).status_code == 422


@pytest.mark.slow
def test_recovery_cases_and_summary(client, token, loaded):
    body = client.get("/v1/outcomes/recovery/cases?page_size=10", headers=token("viewer")).json()
    assert body["total"] > 0 and len(body["cases"]) <= 10
    case = body["cases"][0]
    assert case["status"] == "open" and case["checklist"] and case["owner_label"] and case["amount_denied"] > 0
    amounts = [c["amount_denied"] for c in body["cases"]]
    assert amounts == sorted(amounts, reverse=True)
    summary = client.get("/v1/outcomes/recovery/summary", headers=token("viewer")).json()
    assert summary["cases"] == client.get("/v1/outcomes/recovery/cases?status=all", headers=token("viewer")).json()["total"]
    assert summary["counts"]["open"] == summary["cases"]


@pytest.mark.slow
def test_case_status_tracking_and_recovery_rate(client, token, loaded):
    case = client.get("/v1/outcomes/recovery/cases", headers=token("viewer")).json()["cases"][0]
    put = lambda **b: client.put("/v1/outcomes/recovery/status", json={"case_id": case["case_id"], **b}, headers=token("operator"))  # noqa: E731
    assert put(status="in_progress", note="called the payer").status_code == 200
    assert put(status="recovered", recovered_amount=50).json()["recovered_amount"] == 50
    assert put(status="appealed", recovered_amount=50).status_code == 422
    saved = client.get("/v1/outcomes/recovery/cases?status=recovered", headers=token("viewer")).json()
    assert [c["case_id"] for c in saved["cases"]] == [case["case_id"]]
    assert case["case_id"] not in [c["case_id"] for c in client.get("/v1/outcomes/recovery/cases", headers=token("viewer")).json()["cases"]]
    summary = client.get("/v1/outcomes/recovery/summary", headers=token("viewer")).json()
    assert summary["recovered_amount"] == 50 and summary["counts"]["recovered"] == 1 and summary["recovery_rate"] > 0


@pytest.mark.slow
def test_status_needs_operator_and_an_existing_case(client, token, loaded):
    body = {"case_id": "nope|X", "status": "closed"}
    assert client.put("/v1/outcomes/recovery/status", json=body, headers=token("operator")).status_code == 404
    assert client.put("/v1/outcomes/recovery/status", json=body, headers=token("viewer")).status_code == 403


@pytest.mark.slow
@pytest.mark.parametrize("lang", ["en", "ar"])
def test_letter_falls_back_to_the_template_without_a_model(client, token, loaded, lang):
    case = client.get(f"/v1/outcomes/recovery/cases?lang={lang}", headers=token("viewer")).json()["cases"][0]
    r = client.post("/v1/outcomes/recovery/letter", json={"case_id": case["case_id"], "lang": lang}, headers=token("operator"))
    letter = r.json()
    assert r.status_code == 200 and letter["source"] == "template" and letter["fallback_reason"] == "llm_disabled"
    assert "[" in letter["body"] and len(letter["enclosures"]) == len(case["checklist"])
    if lang == "ar":
        assert sum("a" <= c.lower() <= "z" for c in letter["subject"]) == 0


@pytest.mark.slow
def test_drill_down_filters_and_the_lines_behind_the_view(client, token, loaded):
    body = client.get("/v1/outcomes/intelligence?min_lines=5", headers=token("viewer")).json()
    reason = body["reasons"][0]["reason_group"]
    narrowed = client.get("/v1/outcomes/intelligence", params={"reason": reason, "min_lines": 5}, headers=token("viewer")).json()
    assert [r["reason_group"] for r in narrowed["reasons"]] == [reason]
    assert narrowed["kpis"]["lines"] == body["kpis"]["lines"]  # the rate of this reason over every line, never 100%
    assert narrowed["kpis"]["denied_lines"] == body["reasons"][0]["lines"]
    rows = body["breakdowns"]["department"]["rows"]
    assert rows and all(r["lines"] >= 20 and r["label"] for r in rows)
    page = client.get("/v1/outcomes/lines", params={"reason": reason, "page_size": 5}, headers=token("viewer")).json()
    assert page["total"] == narrowed["reasons"][0]["lines"] and len(page["lines"]) <= 5
    first = page["lines"][0]
    assert first["reason_group"] == reason and first["reason_group_label"] and first["outcome_label"]
    assert "payer_remark" not in first and not any(k.endswith("_ar") for k in first)
    amounts = [ln["amount_denied"] for ln in page["lines"]]
    assert amounts == sorted(amounts, reverse=True)
    assert client.get("/v1/outcomes/lines", headers=token("viewer", tenant="other")).json()["total"] == 0
