import importlib.util
import io
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from rcm.db.models import AuditLog
from rcm.db.world_models import RecoveryResolution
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


TRIAGE_CLAIMS = (
    "claim_ref,payer,member_id,encounter_type,service_date,submitted_on,service_code,service_name,quantity,unit_price,"
    "outcome,approved_amount,reason_codes,decided_on\n"
    "T-1,BUPA,M-1,outpatient,2025-03-01,2025-03-03,RAD1,MRI LUMBAR SPINE WITHOUT CONTRAST,1,900,denied,0,MN-1-1,2025-03-15\n"
    "T-2,BUPA,M-2,outpatient,2025-03-01,2025-03-03,LAB1,HBA1C,1,120,denied,0,CV-3-2,2025-03-15\n"
    "T-3,BUPA,M-3,outpatient,2025-03-01,2025-03-03,CON1,CONSULTATION,1,200,denied,0,AD-1-2,2025-03-15\n")
WEAK_NOTE = "c/o low back pain for 2 weeks. O/E tenderness at L4-L5. BP 118/76 mmHg, pulse 70/min."
STRONG_NOTE = ("Low back pain for 8 weeks despite physiotherapy, with numbness in the left leg. MRI LUMBAR SPINE is needed to "
               "assess nerve root compression. O/E: straight leg raise positive. BP 120/80 mmHg, pulse 72/min.")


def test_two_stage_intake_for_a_real_organization(client, token):
    viewer, operator = token("viewer", "h1"), token("operator", "h1")
    r = client.post("/v1/claims/upload", params={"kind": "claims"}, headers=operator,
                    files={"file": ("claims.csv", TRIAGE_CLAIMS.encode(), "text/csv")})
    assert r.status_code == 201, r.text

    body = client.get("/v1/recovery/triage", headers=viewer).json()
    assert body["synthetic"] is False and body["total"] == 3
    by = {x["claim_ref"]: x for x in body["lines"]}
    assert by["T-1"]["bucket"] == "document" and by["T-1"]["request"]["doc_type"] == "opd_note"
    assert by["T-1"]["request"]["label_ar"].startswith("ارفع ") and by["T-1"]["pathway"] == "re_adjudication"
    assert by["T-2"]["bucket"] == "review" and by["T-3"]["bucket"] == "ready" and by["T-3"]["pathway"] == "cancel_reissue"
    assert body["summary"]["buckets"]["document"]["items"] == 1
    assert client.get("/v1/recovery/triage?bucket=review", headers=viewer).json()["total"] == 1

    url = "/v1/recovery/claims/T-1/items/1/evaluate"
    assert client.post(url, data={"text": WEAK_NOTE}, headers=viewer).status_code == 403
    weak = client.post(url, data={"text": WEAK_NOTE}, headers=operator).json()
    assert weak["stored"] is True and weak["sufficient"] is False and weak["justification"] is None
    assert [m["key"] for m in weak["missing"]] == ["indication"] and "addendum" in weak["cdi_query"]["en"]
    assert client.get("/v1/recovery/triage?bucket=document", headers=viewer).json()["lines"][0]["resolution"]["cdi_query"]

    strong = client.post(url, files={"file": ("note.txt", STRONG_NOTE.encode(), "text/plain")}, headers=operator).json()
    assert strong["sufficient"] is True and strong["unsupported"] == [] and strong["doc_ref"] == "DOC-T-1-U2"
    assert strong["communication"]["reasonCode"][0]["coding"][0]["code"] == "re-adjudication"
    assert "MRI LUMBAR SPINE is needed to assess nerve root compression." in strong["justification"]["en"]
    line = next(x for x in client.get("/v1/recovery/triage", headers=viewer).json()["lines"] if x["claim_ref"] == "T-1")
    assert line["bucket"] == "ready" and line["action"] == "appeal" and line["resolution"]["sufficient"]

    package = client.post("/v1/recovery/claims/T-1/prepare", headers=operator).json()  # the agent cites the paper now
    assert package["actions"][0]["action"] == "appeal"
    full = client.get(f"/v1/recovery/packages/{package['id']}", headers=viewer).json()["body"]
    assert "DOC-T-1-U2" in full["attachments"] and "nerve root compression" in full["letter_en"]
    assert full["sheet"][0]["kind"] == "re_adjudication"

    book = client.get("/v1/recovery/triage.xlsx?lang=ar", headers=viewer)
    assert book.status_code == 200 and book.headers["content-type"].startswith("application/vnd.openxmlformats")
    sheets = pd.ExcelFile(io.BytesIO(book.content))
    assert sheets.sheet_names == ["الفرز", "التبريرات", "استفسارات الأطباء"] and len(sheets.parse("التبريرات")) == 1

    with client.app.state.sessions() as db:
        audit = db.query(AuditLog).filter(AuditLog.action == "recovery_paper_read").all()
    assert len(audit) == 2 and all(set(a.detail) == {"item", "doc_type", "sufficient"} for a in audit)


def test_two_stage_errors(client, token):
    operator = token("operator", "h1")
    client.post("/v1/claims/upload", params={"kind": "claims"}, headers=operator,
                files={"file": ("claims.csv", TRIAGE_CLAIMS.encode(), "text/csv")})
    url = "/v1/recovery/claims/T-1/items/1/evaluate"
    scan = client.post(url, files={"file": ("scan.jpg", b"\xff\xd8\xff\xe0", "image/jpeg")}, headers=operator)
    assert scan.status_code == 422 and scan.json()["error"]["code"] == "unreadable_document"
    assert scan.json()["error"]["details"][0]["ar"]
    assert client.post(url, headers=operator).json()["error"]["code"] == "invalid_request"
    ready = client.post("/v1/recovery/claims/T-3/items/1/evaluate", data={"text": STRONG_NOTE}, headers=operator)
    assert ready.status_code == 409 and ready.json()["error"]["code"] == "no_paper_needed"
    assert client.post("/v1/recovery/claims/T-1/items/9/evaluate", data={"text": "x y z"}, headers=operator).status_code == 404
    other = client.post(url, data={"text": STRONG_NOTE}, headers=token("operator", "h2"))  # tenant-scoped
    assert other.status_code == 404
    assert client.get("/v1/recovery/triage", headers=token("viewer", "h2")).json()["total"] == 0


def test_two_stage_in_the_sandbox_reads_without_keeping(client, token, sandbox):
    viewer, operator = token("viewer", tenant="sandbox"), token("operator", tenant="sandbox")
    body = client.get("/v1/recovery/triage?bucket=document&limit=500", headers=viewer).json()
    assert body["synthetic"] is True and body["lines"]
    line = next((x for x in body["lines"] if x["on_file"]), body["lines"][0])
    form = {"doc_ref": line["on_file"][0]["doc_ref"]} if line["on_file"] else {"text": WEAK_NOTE}
    r = client.post(f"/v1/recovery/claims/{line['claim_ref']}/items/{line['item_seq']}/evaluate", data=form,
                    headers=operator)
    assert r.status_code == 200 and r.json()["stored"] is False
    with client.app.state.sessions() as db:
        assert db.query(RecoveryResolution).count() == 0


def test_the_demo_test_bench_runs_and_serves_its_papers(client, token, sandbox):
    from rcm.recovery_agent.evaluation import bench

    viewer = token("viewer", tenant="sandbox")
    listed = client.get("/v1/recovery/bench", headers=viewer).json()
    assert listed["written"] is False and listed["summary"] is None and len(listed["cases"]) == len(bench.CASES)
    bench.write_bench(client.app.state.sessions, "sandbox")
    ran = client.get("/v1/recovery/bench?run=true", headers=viewer).json()
    s = ran["summary"]
    assert ran["written"] and s["lines_ok"] == s["lines"] and s["papers_ok"] == s["papers"], ran["cases"]
    paper = client.get("/v1/recovery/bench/papers/mn-scan-clinic-enough", headers=viewer)
    assert paper.status_code == 200 and paper.content.startswith(b"%PDF")
    assert "mn-scan-clinic-enough.pdf" in paper.headers["content-disposition"]
    assert client.get("/v1/recovery/bench/papers/nope", headers=viewer).status_code == 404
    real = client.get("/v1/recovery/bench", headers=token("viewer", "h1"))
    assert real.status_code == 409 and real.json()["error"]["code"] == "not_synthetic"


def test_another_organization_reaches_none_of_the_packages_claims_or_lines(client, token, sandbox):
    """Every id is looked up within the caller's own organization: guessing another's id answers 404, never its data."""
    operator, outsider = token("operator", tenant="sandbox"), token("admin", tenant="h2")
    case = sandbox.cases[0]
    package = client.post(f"/v1/recovery/claims/{case['claim_ref']}/prepare", headers=operator).json()
    for method, path, body in (
        ("get", f"/v1/recovery/packages/{package['id']}", None),
        ("post", f"/v1/recovery/packages/{package['id']}/approve", {"note": "x"}),
        ("post", f"/v1/recovery/packages/{package['id']}/reject", {"note": "x"}),
        ("post", f"/v1/recovery/packages/{package['id']}/sent", {"sent_on": "2026-01-05"}),
        ("get", f"/v1/claims/{case['claim_ref']}", None),
        ("post", f"/v1/claims/{case['claim_ref']}/check", None),
        ("post", f"/v1/recovery/claims/{case['claim_ref']}/prepare", None),
        ("delete", f"/v1/claims/{case['claim_ref']}", None),
    ):
        res = client.request(method.upper(), path, json=body, headers=outsider)
        assert res.status_code == 404, (path, res.status_code, res.text)
    triage = client.get("/v1/recovery/triage", headers=outsider).json()
    assert triage["total"] == 0 and triage["summary"]["items"] == 0
    assert client.get(f"/v1/recovery/packages/{package['id']}", headers=operator).json()["status"] == "draft"  # untouched
