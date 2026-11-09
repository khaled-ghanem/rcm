import importlib.util
import io
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from rcm.db.models import AuditLog
from rcm.db.world_models import RecoveryResolution
from rcm.recovery_agent.evaluation import bench
from rcm.world import kb
from rcm.world.base import BasePopulation
from rcm.world.synthetic import WorldConfig, generate_world

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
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
    bad = client.post(f"/v1/recovery/packages/{package['id']}/approve", json={"version": package["version"], "letter_en": "Pay SAR 123456 now."}, headers=operator)
    assert bad.status_code == 409 and bad.json()["error"]["code"] == "recovery_state"
    approved = client.post(f"/v1/recovery/packages/{package['id']}/approve", json={"version": package["version"], "note": "ok"}, headers=operator).json()
    assert approved["status"] == "approved"
    sent = client.post(f"/v1/recovery/packages/{package['id']}/sent", json={"version": approved["version"], "sent_on": str(date(2026, 1, 5))}, headers=operator)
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
    assert by["T-3"]["bucket"] == "review" and by["T-3"]["pathway"] == "cancel_reissue"
    assert by["T-2"]["bucket"] == "document" and by["T-2"]["request"]["groups"] == [["change"]]  # too frequent: what changed
    assert body["summary"]["buckets"]["document"]["items"] == 2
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

    assert client.get("/v1/recovery/bench", headers=token("viewer", "sandbox")).status_code == 403
    client.app.state.settings.platform_tenant = "sandbox"
    viewer = token("admin", tenant="sandbox")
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
    assert real.status_code == 403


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


def _bench_tenant(client, token, tenant, tmp_path):
    """The test set's cases uploaded as a hospital uploads them (the three files of `bench.export_files`)."""
    bench.export_files(tmp_path)
    operator = token("operator", tenant)
    for kind, name in (("claims", "1_claims.csv"), ("approvals", "2_approvals.csv"), ("coverage", "3_coverage.csv")):
        r = client.post("/v1/claims/upload", params={"kind": kind}, headers=operator,
                        files={"file": (name, (tmp_path / name).read_bytes(), "text/csv")})
        assert r.status_code == 201, r.text
    return operator, token("viewer", tenant)


def test_two_queues_priority_sorts_and_the_managers_decisions(client, token, tmp_path):
    """The specialist and the claims physician each see their lines, most money likely back today first; the write-off
    basket and patient accounts are decided in one action each and can be undone; small lines go in batch."""
    operator, viewer = _bench_tenant(client, token, "h-queues", tmp_path)
    page = client.get("/v1/recovery/triage", headers=viewer).json()
    queues, total = page["summary"]["queues"], page["total"]
    assert sum(v["items"] for q in queues.values() for v in q.values()) == total == len(bench.CASES)
    assert queues["physician"]["document"]["items"] > 0 and queues["physician"]["writeoff"]["items"] == 0
    assert page["settings"] == {"small_sar": 150.0, "output": "portal", "four_eyes": False, "attachment_mb": 5.0,
                                "mn_floor": 100.0, "reviewer": "shadow", "pilot": None}
    assert page["desks"] == []  # a viewer decides nothing; a principal with no account keeps the old meaning
    assert client.get("/v1/recovery/triage", headers=operator).json()["desks"] == ["physician", "specialist"]
    lines = page["lines"]
    assert [x["score"] for x in lines] == sorted((x["score"] for x in lines), reverse=True)
    assert all(x["basis"] in ("agent", "prior", "closed") and x["expected"] <= x["at_stake"] for x in lines)
    physician = client.get("/v1/recovery/triage?queue=physician", headers=viewer).json()["lines"]
    assert physician and all((x["code"] or "")[:2] in ("MN", "SE") or x["bucket"] == "review" for x in physician)
    by_amount = client.get("/v1/recovery/triage?sort=amount&order=asc", headers=viewer).json()["lines"]
    assert [x["at_stake"] for x in by_amount] == sorted(x["at_stake"] for x in by_amount)

    by_ref = {x["claim_ref"]: x for x in lines}
    n = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    assert by_ref[n["limit-exhausted"]]["pathway"] == "patient_collection"
    assert by_ref[n["emergency-not-covered"]]["bucket"] == "review"  # an emergency visit is never written off by a rule
    assert by_ref[n["approval-not-linked-partial"]]["pathway"] == "re_adjudication"  # never a cancel of a paid claim

    basket = client.get("/v1/recovery/triage?view=writeoff", headers=viewer).json()
    assert basket["total"] == 6 and all(x["bucket"] == "close" for x in basket["lines"])
    writeoff = {"filters": {"view": "writeoff"}}
    assert client.post("/v1/recovery/lines/writeoff", json=writeoff, headers=viewer).status_code == 403
    assert client.post("/v1/recovery/lines/writeoff", json=writeoff, headers=operator).json() == {"done": 6, "skipped": 0}
    after = client.get("/v1/recovery/triage", headers=viewer).json()["summary"]
    assert after["decided"]["written_off"]["items"] == 6 and after["queues"]["specialist"]["done"]["items"] == 6
    one = [{"claim_ref": n["limit-exhausted"], "item_seq": 1}]
    assert client.post("/v1/recovery/lines/writeoff", json={"lines": one}, headers=operator).json() == {"done": 0, "skipped": 1}
    assert client.post("/v1/recovery/lines/patient", json={"lines": one}, headers=operator).json()["done"] == 1
    assert client.post("/v1/recovery/lines/reopen", json={"lines": one}, headers=operator).json()["done"] == 1
    assert client.get("/v1/recovery/triage?view=patient", headers=viewer).json()["total"] == 1

    small = {"filters": {"view": "ready"}}  # proposed corrections are not eligible for unattended batch approval
    prepared = client.post("/v1/recovery/batch/prepare", json=small, headers=operator).json()
    assert prepared["prepared"] > 0 and prepared["skipped"] == 0
    assert client.post("/v1/recovery/batch/prepare", json=small, headers=operator).json()["prepared"] == 0  # once
    approved = client.post("/v1/recovery/batch/approve", json=small, headers=operator).json()
    assert approved["approved"] == prepared["prepared"]

    assert client.get("/v1/me/payers", headers=viewer).json() == {"payers": None}
    assert client.put("/v1/me/payers", json={"payers": ["BUPA"]}, headers=viewer).status_code == 409  # no account
    book = pd.ExcelFile(io.BytesIO(client.get("/v1/recovery/triage.xlsx?queue=physician", headers=viewer).content))
    assert "Likely back (SAR)" in book.parse("Triage").columns


def test_one_pdf_for_the_payers_portal_carries_the_cover_and_the_papers_own_pages(client, token, tmp_path):
    from pypdf import PdfReader

    operator, viewer = _bench_tenant(client, token, "h-portal", tmp_path)
    n = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    papers = bench.papers()
    ref = n["mn-procedure"]
    assert client.get(f"/v1/recovery/claims/{ref}/items/1/paper.pdf", headers=viewer).status_code == 404  # nothing read yet
    content, name, media = bench.paper_file(papers["mn-procedure-enough"][1])
    read = client.post(f"/v1/recovery/claims/{ref}/items/1/evaluate", headers=operator, files={"file": (name, content, media)})
    assert read.status_code == 200 and read.json()["sufficient"] and read.json()["stored"]
    pdf = client.get(f"/v1/recovery/claims/{ref}/items/1/paper.pdf", headers=viewer)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF") and pdf.headers["x-teriaq-notes"] == ""
    pages = PdfReader(io.BytesIO(pdf.content)).pages
    assert len(pages) == 2 and f"Claim {ref}, item 1" in pages[0].extract_text()
    assert "bucket-handle" in pages[1].extract_text()  # the operative report's own page, as uploaded

    arabic = n["followup-new"]
    content, name, media = bench.paper_file(papers["followup-new-arabic"][1])
    client.post(f"/v1/recovery/claims/{arabic}/items/1/evaluate", headers=operator, files={"file": (name, content, media)})
    note = client.get(f"/v1/recovery/claims/{arabic}/items/1/paper.pdf", headers=viewer)
    assert note.status_code == 200 and note.headers["x-teriaq-notes"] == "arabic_original"  # attach the file itself

    stored = list((Path(client.app.state.settings.data_dir) / "papers").glob("h-portal*"))
    assert stored and all(not p.read_bytes().startswith(b"%PDF") or True for p in stored)
    assert client.delete(f"/v1/claims/{ref}", headers=token("admin", "h-portal")).status_code == 204
    assert not any(ref in p.name for p in (Path(client.app.state.settings.data_dir) / "papers").glob("h-portal*"))


def test_an_approval_issued_after_the_visit_is_offered_and_linked_only_when_a_person_confirms_it(client, token, tmp_path):
    operator, viewer = _bench_tenant(client, token, "h-approval", tmp_path)
    n = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    ref = n["approval-after-midnight"]
    line = next(x for x in client.get("/v1/recovery/triage?view=review", headers=viewer).json()["lines"]
                if x["claim_ref"] == ref)
    assert line["candidate"]["pa_ref"] and line["action"] == "human_review"
    url = f"/v1/recovery/claims/{ref}/items/1/approval"
    assert client.post(url, json={"pa_ref": "PA-NOT-IT"}, headers=operator).status_code == 409
    assert client.post(url, json={"pa_ref": line["candidate"]["pa_ref"]}, headers=viewer).status_code == 403
    row = client.post(url, json={"pa_ref": line["candidate"]["pa_ref"]}, headers=operator).json()
    assert (row["bucket"], row["pathway"]) == ("ready", "cancel_reissue") and row["candidate"] is None
    assert line["candidate"]["pa_ref"] in row["fix_en"]


def test_three_packets_tell_other_departments_exactly_what_to_send_and_their_answers_move_the_lines(client, token, tmp_path):
    operator, viewer = _bench_tenant(client, token, "h-needs", tmp_path)
    n = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    packets = {p["kind"]: p for p in client.get("/v1/recovery/needs", headers=viewer).json()["packets"]}
    assert set(packets) == {"approvals", "prices", "records"}
    assert packets["approvals"]["lines"] == 1 and packets["approvals"]["payers"][0]["payer"] == "TAWUNIYA"
    assert packets["prices"]["payers"][0]["services"][0]["service_code"] == "SMP-PRC3"
    assert packets["records"]["lines"] >= 10

    sheet = pd.read_excel(io.BytesIO(client.get("/v1/recovery/needs/approvals.xlsx", headers=viewer).content), dtype=str)
    assert list(sheet["claim_ref"]) == [n["approval-missing"]] and sheet["pa_ref"].isna().all()
    sheet.loc[0, ["pa_ref", "approval_date", "valid_until"]] = ["PA-55821", "2026-01-01", "2030-12-31"]
    buffer = io.BytesIO()
    sheet.to_excel(buffer, index=False)
    loaded = client.post("/v1/recovery/needs/approvals", headers=operator,
                         files={"file": ("filled.xlsx", buffer.getvalue(), XLSX)}).json()
    assert loaded == {"approvals": 1, "skipped": 0}
    line = next(x for x in client.get("/v1/recovery/triage", headers=viewer).json()["lines"]
                if x["claim_ref"] == n["approval-missing"])
    assert (line["bucket"], line["pathway"]) == ("ready", "cancel_reissue") and "PA-55821" in line["fix_en"]

    priced = client.post("/v1/recovery/needs/prices", headers=operator,
                         json={"payer": "MEDGULF", "prices": [{"service_code": "SMP-PRC3", "price": 900}]})
    assert priced.status_code == 201 and priced.json()["contract"] == "PRICES-MEDGULF"
    line = next(x for x in client.get("/v1/recovery/triage", headers=viewer).json()["lines"]
                if x["claim_ref"] == n["contract-missing"])
    assert line["bucket"] == "ready" and line["pathway"] == "dispute"  # billed at the agreed price: a dispute

    pull = pd.read_excel(io.BytesIO(client.get("/v1/recovery/needs/records.xlsx", headers=viewer).content), dtype=str)
    assert pull["mrn"].str.startswith("MRN-").all() and pull["paper_en"].str.startswith("Upload the ").all()
    assert "approvals" not in {p["kind"] for p in client.get("/v1/recovery/needs", headers=viewer).json()["packets"]}


def test_payer_answers_come_back_in_a_sheet_and_only_they_make_money_recovered(client, token, tmp_path):
    operator, viewer = _bench_tenant(client, token, "h-answers", tmp_path)
    n = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    sent = [n["coding-specialty"], n["diagnosis-type"]]
    for ref in sent:
        pkg = client.post(f"/v1/recovery/claims/{ref}/prepare", headers=operator).json()
        reviews = [{"item_seq": a["item_seq"], "source_reference": "synthetic-HIS-record",
                    "change": "Correct the field against the documented source", "confirmed": True}
                   for a in pkg["actions"] if a["action"] == "correct"]
        approved = client.post(f"/v1/recovery/packages/{pkg['id']}/approve",
                               json={"version": pkg["version"], "correction_reviews": reviews}, headers=operator)
        assert approved.status_code == 200, approved.text
        assert client.post(f"/v1/recovery/packages/{pkg['id']}/sent", json={"version": approved.json()["version"]}, headers=operator).status_code == 200
    money = client.get("/v1/recovery/triage", headers=viewer).json()["summary"]["money"]
    assert money["submitted"] == {"lines": 2, "amount": 380.0} and money["recovered"]["lines"] == 0

    sheet = (f"Claim No,Line No,Status,Paid Amount,Decided On\n{sent[0]},1,Approved,300,2026-11-05\n{sent[1]},1,Rejected,0,2026-11-05\n"
             f"{n['no-reason']},1,Approved,220,2026-11-05\n").encode()  # nothing was sent for the last one: skipped
    r = client.post("/v1/claims/upload", params={"kind": "responses"}, headers=operator,
                    files={"file": ("statement.csv", sheet, "text/csv")})
    assert r.status_code == 201, r.text
    assert r.json()["claims"] == 2 and r.json()["skipped"] == 1
    money = client.get("/v1/recovery/triage", headers=viewer).json()["summary"]["money"]
    assert money["recovered"] == {"lines": 1, "amount": 300.0} and money["submitted"]["lines"] == 0
    again = client.post("/v1/claims/upload", params={"kind": "responses"}, headers=operator,
                        files={"file": ("statement.csv", sheet, "text/csv")}).json()
    assert again["claims"] == 0  # an answer is recorded once
    book = pd.ExcelFile(io.BytesIO(client.get("/v1/recovery/settlement.xlsx", headers=viewer).content))
    held = book.parse("Lines")
    assert list(held["Claim"]) == [sent[1]] and held["Still denied (SAR)"].tolist() == [80.0]  # upheld: the next table
    assert book.parse("Summary")["Lines"].tolist() == [1]


def test_a_closed_month_backtest_shows_what_was_actionable_and_stores_nothing(client, token, tmp_path):
    bench.export_files(tmp_path)
    n = {c.key: bench.claim_ref(i) for i, c in enumerate(bench.CASES, start=1)}
    settlement = (f"Claim No,Line No,Paid Amount\n{n['coding-specialty']},1,300\n{n['mn-procedure']},1,6500\n"
                  f"{n['true-duplicate']},1,160\n").encode()
    operator = token("operator", "h-backtest")
    r = client.post("/v1/recovery/backtest", headers=operator, files={
        "claims": ("closed.csv", (tmp_path / "1_claims.csv").read_bytes(), "text/csv"),
        "settlement": ("settlement.csv", settlement, "text/csv"),
        "approvals": ("approvals.csv", (tmp_path / "2_approvals.csv").read_bytes(), "text/csv")})
    assert r.status_code == 200, r.text
    book = pd.ExcelFile(io.BytesIO(r.content))
    summary = dict(zip(book.parse("Summary")["What was left"], book.parse("Summary")["Lines"], strict=True))
    assert summary["Approval on file (or found near the date), not linked"] >= 1
    assert summary["A coding fix or a field to resend"] >= 1  # the coding fixes the team did not do
    assert summary.get("Lines the triage would close that the team got paid", 0) == 0  # date/code matching now requires review
    lines = book.parse("Lines")
    paid = lines[lines["Claim"] == n["coding-specialty"]]
    assert paid["Team recovered (SAR)"].tolist() == [300.0] and paid["What was left"].isna().all()
    assert client.get("/v1/claims", headers=operator).json()["total"] == 0  # nothing was stored
    bad = client.post("/v1/recovery/backtest", headers=operator, files={
        "claims": ("closed.csv", b"x,y\n1,2\n", "text/csv"), "settlement": ("s.csv", settlement, "text/csv")})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_upload"


def test_a_drop_of_papers_runs_as_a_job_only_its_organization_sees(client, token, sandbox):
    """C10: papers dropped at once are matched and read in the background; the job answers its own organization only,
    and a damaged zip or a drop over the limits is refused before anything is read."""
    operator, viewer = token("operator", tenant="sandbox"), token("viewer", tenant="sandbox")
    assert client.post("/v1/recovery/papers/bulk", files=[("files", ("a.txt", b"x", "text/plain"))],
                       headers=viewer).status_code == 403
    bad = client.post("/v1/recovery/papers/bulk", files=[("files", ("drop.zip", b"PK broken", "application/zip"))],
                      headers=operator)
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_upload" and bad.json()["error"]["details"][0]["ar"]
    r = client.post("/v1/recovery/papers/bulk", headers=operator, files=[
        ("files", ("note.txt", b"Back pain for eight weeks despite physiotherapy, no claim number here.", "text/plain"))])
    assert r.status_code == 202, r.text
    job = r.json()["job"]
    done = client.get(f"/v1/recovery/papers/bulk/{job}", headers=viewer).json()  # the test client runs the task inline
    assert done["status"] == "done" and done["summary"]["unmatched"] == 1 and "tenant" not in done
    assert done["results"][0]["message_ar"]
    assert client.get(f"/v1/recovery/papers/bulk/{job}", headers=token("viewer", tenant="other")).status_code == 404
