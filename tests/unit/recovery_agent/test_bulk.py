"""A folder of papers dropped at once (C10): each paper goes to the line that waits for it only on a sure match; the rest
come back for a person, and nothing is attached by a guess."""

import io
import zipfile
from datetime import date

import pytest

from rcm.claims.ingest import ingest_approvals, ingest_claims, ingest_coverage, read_table
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.recovery_agent import bulk
from rcm.recovery_agent.evaluation import bench
from rcm.recovery_agent.triage import TriageService

DAY = date(2026, 10, 12)


def line(ref, seq=1, doc="opd_note", mrn=None, on=DAY, alternatives=()):
    return bulk.Waiting(ref, seq, doc, alternatives, "MRI LUMBAR SPINE", on, mrn)


def test_the_claim_number_in_the_name_or_the_text_finds_the_line():
    waiting = [line("CLM-20391"), line("CLM-55870")]
    m = bulk.match("CLM-20391_clinic_note.pdf", "Back pain for 8 weeks.", waiting)
    assert m.status == bulk.READ and m.line.claim_ref == "CLM-20391" and m.by == "claim"
    m = bulk.match("scan_0042.pdf", "Claim no. CLM-55870\nO/E tenderness at L4.", waiting)
    assert m.status == bulk.READ and m.line.claim_ref == "CLM-55870"
    # "CLM-2039" is not "CLM-20391": a number is matched whole
    assert bulk.match("CLM-2039.pdf", "", [line("CLM-20391")]).status == bulk.UNMATCHED


def test_the_papers_type_picks_between_two_lines_of_one_claim_or_a_person_does():
    waiting = [line("CLM-1001", 1, "operative_report", alternatives=("opd_note",)), line("CLM-1001", 2, "lab_result")]
    m = bulk.match("CLM-1001 lab results.pdf", "CBC: Hb 9.1 g/dL (low).", waiting)
    assert m.status == bulk.READ and m.line.item_seq == 2 and m.by == "claim+type"
    m = bulk.match("CLM-1001.pdf", "Signed by Dr. A.", waiting)
    assert m.status == bulk.AMBIGUOUS and [c.item_seq for c in m.candidates] == [1, 2]


def test_a_file_number_needs_the_visit_date_to_be_sure():
    waiting = [line("CLM-1", mrn="MRN884213"), line("CLM-2", mrn="MRN884213", on=date(2026, 9, 1)),
               line("CLM-3", mrn="MRN000777")]
    m = bulk.match("note.pdf", "MRN: MRN884213\nVisit date: 12/10/2026\nBack pain.", waiting)
    assert m.status == bulk.READ and m.line.claim_ref == "CLM-1" and m.by == "mrn+date"
    m = bulk.match("note.pdf", "MRN: MRN884213\nBack pain.", waiting)  # no date: two visits of that patient
    assert m.status == bulk.AMBIGUOUS and {c.claim_ref for c in m.candidates} == {"CLM-1", "CLM-2"}
    m = bulk.match("note.pdf", "Back pain for 8 weeks.", waiting)
    assert m.status == bulk.UNMATCHED and "افتح السطر" in m.message_ar
    assert "mrn" not in line("CLM-1", mrn="X").brief()


def test_a_short_claim_number_counts_only_in_the_file_name():
    waiting = [line("4471")]
    assert bulk.match("note.pdf", "Pulse 4471 something", waiting).status == bulk.UNMATCHED
    assert bulk.match("4471.pdf", "Back pain.", waiting).status == bulk.READ


def _zip(files):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, content in files:
            z.writestr(name, content)
    return buffer.getvalue()


def test_zips_are_opened_safely_and_system_files_are_left_out():
    papers = bulk.unpack([("drop.zip", _zip([("folder/CLM-1.txt", b"note"), ("__MACOSX/._CLM-1.txt", b"x"),
                                              (".DS_Store", b"x")])), ("CLM-2.txt", b"note")])
    assert [n for n, _c in papers] == ["folder/CLM-1.txt", "CLM-2.txt"]
    with pytest.raises(bulk.BulkError) as err:
        bulk.unpack([("bad.zip", b"PK not a zip")])
    assert err.value.ar
    with pytest.raises(bulk.BulkError):
        bulk.unpack([(f"p{i}.txt", b"x") for i in range(bulk.MAX_PAPERS + 1)])


def test_the_bench_folder_dropped_at_once_reaches_its_lines(tmp_path):
    """The bench's upload folder (papers named <claim>_<key>) dropped as one zip into a real organization: every paper
    finds its claim; on a claim with one waiting line it is read there."""
    engine = make_engine(f"sqlite:///{tmp_path / 'drop.db'}")
    create_schema(engine)
    sessions = make_session_factory(engine)
    bench.export_files(tmp_path)
    tenant = "drop-test"
    for table, ingest in (("claims", ingest_claims), ("approvals", ingest_approvals), ("coverage", ingest_coverage)):
        name = bench.FILES[table]
        ingest(sessions, tenant, "test", read_table((tmp_path / name).read_bytes(), name), "secret")
    triage = TriageService(sessions, data_dir=tmp_path / "data")
    waiting = {(w.claim_ref, w.item_seq) for w in triage.waiting(tenant)}
    files = sorted((tmp_path / "papers").iterdir())
    out = triage.read_drop(tenant, None, "test", [("papers.zip", _zip([(f.name, f.read_bytes()) for f in files]))])
    results, summary = out["results"], out["summary"]
    assert summary["papers"] == len(files) and summary[bulk.UNMATCHED] == 0 and summary[bulk.AMBIGUOUS] == 0
    for r in results:
        claim = r["file"].split("_", 1)[0]
        if r["status"] == bulk.READ:
            assert r["claim_ref"] == claim and (r["claim_ref"], r["item_seq"]) in waiting
        else:  # a scan or a photo that cannot be read, or a line that no longer waits once its paper was read
            assert r["status"] in (bulk.UNREADABLE, bulk.NOT_NEEDED), r
    assert summary[bulk.READ] >= len(waiting) and summary["enough"] >= 1
    assert all(set(r) >= {"file", "status", "candidates"} and "text" not in r for r in results)
    print("bulk drop on the bench folder:", summary)
