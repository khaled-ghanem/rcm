"""The two-stage intake's test bench: every designed case sorted, and every sample paper read, as a specialist would."""

from datetime import date

import pytest
from sqlalchemy import func, select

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
