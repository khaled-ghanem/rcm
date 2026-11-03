"""The two-stage intake's test bench: every designed case sorted, and every sample paper read, as a specialist would."""

from datetime import date

import pytest
from sqlalchemy import func, select

from rcm.claims.ingest import ingest_approvals, ingest_claims, ingest_coverage, read_table
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.db.world_models import ORIGIN_UPLOADED, Claim
from rcm.recovery_agent import extract
from rcm.recovery_agent.evaluation import bench
from rcm.recovery_agent.triage import TriageService
from rcm.world.kb import SandboxConflict

TENANT = "bench-test"


@pytest.fixture(scope="module")
def written(agent_sessions):
    return bench.write_bench(agent_sessions, TENANT)


def test_every_case_and_every_paper_comes_out_as_a_specialist_expects(agent_sessions, written):
    assert written == {"cases": len(bench.CASES), "papers": sum(len(c.papers) for c in bench.CASES)}
    result = bench.run_bench(TriageService(agent_sessions), TENANT)
    failures = [(c["key"], c["expected"], c["got"]) for c in result["cases"] if not c["ok"]]
    failures += [(p["key"], p["expected"], p["got"], p.get("missing")) for c in result["cases"] for p in c["papers"]
                 if not p["ok"]]
    assert failures == []
    s = result["summary"]
    assert s["lines"] == len(bench.CASES) >= 25 and s["papers"] >= 20
    assert {c.bucket for c in bench.CASES} == {"ready", "document", "close", "review"}
    assert {p.expected for c in bench.CASES for p in c.papers} == {"enough", "not_enough", "unreadable"}
    assert f"**{s['lines']} of {s['lines']}**" in bench.render(result)


def test_writing_again_replaces_the_cases_and_a_real_tenant_is_refused(agent_sessions, written):
    bench.write_bench(agent_sessions, TENANT)
    with agent_sessions() as db:
        n = db.scalar(select(func.count(Claim.id)).where(Claim.tenant_id == TENANT))
        assert n == len(bench.CASES) + sum(c.twin for c in bench.CASES)
        assert bench.written(db, TENANT) and not bench.written(db, "nobody")
        db.add(Claim(tenant_id="real-hospital", claim_ref="R-1", member_key="m", payer="BUPA", encounter_type="outpatient",
                     department=None, service_date=date(2026, 1, 1), submitted_on=date(2026, 1, 2), diagnoses=[], pa_refs=[], attachments=[],
                     origin=ORIGIN_UPLOADED))
        db.commit()
    with pytest.raises(SandboxConflict):
        bench.write_bench(agent_sessions, "real-hospital")


def test_the_cases_as_upload_files_sort_the_same_in_a_real_tenant(tmp_path):
    engine = make_engine(f"sqlite:///{tmp_path / 'upload.db'}")  # its own database: reading a paper here keeps it
    create_schema(engine)
    agent_sessions = make_session_factory(engine)
    counts = bench.export_files(tmp_path)
    assert counts["claims"] == len(bench.CASES) + sum(c.twin for c in bench.CASES)
    assert counts["papers"] == len(list((tmp_path / "papers").iterdir())) == \
        sum(len(c.papers) + bool(c.on_file) for c in bench.CASES)
    tenant = "bench-upload"
    for table, ingest in (("claims", ingest_claims), ("approvals", ingest_approvals), ("coverage", ingest_coverage)):
        name = bench.FILES[table]
        ingest(agent_sessions, tenant, "test", read_table((tmp_path / name).read_bytes(), name), "secret")
    triage = TriageService(agent_sessions)
    got = {x["claim_ref"]: (x["bucket"], x["pathway"], (x["request"] or {}).get("doc_type"))
           for x in triage.items(tenant) if x["item_seq"] == 1}
    for n, case in enumerate(bench.CASES, start=1):
        if case.on_file:  # here the note is not on file: the line asks for it, and reading it makes the line ready
            assert got[bench.claim_ref(n)][:2] == ("document", case.pathway), case.key
            note = bench.note_paper(case)
            content = (tmp_path / "papers" / f"{bench.claim_ref(n)}_{note.filename}").read_bytes()
            reading = triage.evaluate(tenant, bench.claim_ref(n), 1, "test",
                                      sections=extract.sections_of(content, note.filename), title=note.filename)
            assert reading["sufficient"]
            after = {x["claim_ref"]: x["bucket"] for x in triage.items(tenant)}
            assert after[bench.claim_ref(n)] == "ready"
        else:
            assert got[bench.claim_ref(n)] == (case.bucket, case.pathway, case.doc_type), case.key
    assert "SAMPLE-29" in (tmp_path / "README.md").read_text(encoding="utf-8")
    # the payer asked for the ECG: once the paper is read, the line is ready and still answers the payer's request
    n, case = next((n, c) for n, c in enumerate(bench.CASES, start=1) if c.key == "payer-asks-ecg")
    paper = case.papers[0]
    content = (tmp_path / "papers" / f"{bench.claim_ref(n)}_{paper.filename}").read_bytes()
    assert triage.evaluate(tenant, bench.claim_ref(n), 1, "test", sections=extract.sections_of(content, paper.filename),
                           title=paper.filename)["sufficient"]
    after = next(x for x in triage.items(tenant) if x["claim_ref"] == bench.claim_ref(n))
    assert (after["bucket"], after["pathway"]) == ("ready", "information_submission")


def test_sample_papers_are_real_files_and_a_wrapped_pdf_keeps_its_sentences():
    papers = bench.papers()
    content, name, media = bench.paper_file(papers["mn-scan-clinic-enough"][1])
    assert content.startswith(b"%PDF") and name.endswith(".pdf") and media == "application/pdf"
    text = " ".join(t for _r, t in extract.sections_of(content, name))
    assert "MRI LUMBAR SPINE is needed to assess nerve root compression." in text  # wrapped over two printed lines
    docx, name, _ = bench.paper_file(papers["mn-scan-clinic-no-reason"][1])
    assert "O/E tenderness at L4-L5." in extract.sections_of(docx, name)[0][1]
    scan, name, _ = bench.paper_file(papers["mn-scan-clinic-scan"][1])
    with pytest.raises(extract.Unreadable):
        extract.sections_of(scan, name)
    assert extract._reflow("Back pain for eight weeks despite physiotherapy and analgesics, with\nnumbness.\nPlan\nMRI") \
        == "Back pain for eight weeks despite physiotherapy and analgesics, with numbness.\nPlan\nMRI"
