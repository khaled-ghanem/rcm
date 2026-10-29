import io
from datetime import date

import pandas as pd
import pytest
from sqlalchemy import select

from rcm.claims import ingest
from rcm.db.models import AuditLog
from rcm.db.world_models import Claim, ClaimDecision, ClaimDocument, ClaimItem, Member, PriorAuthorization
from rcm.recovery_agent.evaluation.harness import EVAL_TENANT
from rcm.world.kb import KbError, NotFound, SandboxConflict

SECRET = "s" * 32
CLAIMS_CSV = """Claim Ref,Payer,Member ID,Service Date,Submitted On,Encounter Type,Service Code,Service Name,Quantity,Unit Price,PA Refs,Diagnoses,Outcome,Approved Amount,Reason Codes,Remark,Decided On
C-1,Bupa Arabia,1234567890,2025-03-01,2025-03-05,outpatient,LAB1,HBA1C,1,120,PA-1,E11.9;I10,denied,0,MN-1-1,Not justified,2025-03-20
C-1,Bupa Arabia,1234567890,2025-03-01,2025-03-05,outpatient,LAB2,LIPID PROFILE,1,400,PA-1,E11.9;I10,approved,400,,,2025-03-20
C-2,Tawuniya,99887766,2025-03-02,,emergency,XR1,X-RAY WRIST,2,,,,,,,,
"""


def table(text: str, name: str = "claims.csv") -> pd.DataFrame:
    return ingest.read_table(text.encode("utf-8"), name)


def test_claims_load_with_answers_and_hashed_members(real_sessions):
    frame = table(CLAIMS_CSV.replace("X-RAY WRIST,2,,", "X-RAY WRIST,2,150,"))
    out = ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)
    assert out == {"claims": 2, "items": 3, "replaced": 0}
    with real_sessions() as db:
        c1 = db.scalar(select(Claim).where(Claim.claim_ref == "C-1"))
        assert c1.payer == "BUPA" and c1.diagnoses == ["E11.9", "I10"] and c1.pa_refs == ["PA-1"] and c1.origin == "uploaded"
        assert c1.member_key == ingest.member_key("1234567890", "h1", SECRET) and "1234567890" not in c1.member_key
        c2 = db.scalar(select(Claim).where(Claim.claim_ref == "C-2"))
        assert c2.submitted_on == c2.service_date == date(2025, 3, 2) and c2.encounter_type == "emergency"
        item = db.scalar(select(ClaimItem).where(ClaimItem.claim_id == c2.id))
        assert item.unit_price == 150 and item.amount == 300
        decisions = db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id == c1.id)).all()
        assert {(d.item_seq, d.outcome, tuple(d.reason_codes)) for d in decisions} == {(1, "denied", ("MN-1-1",)), (2, "approved", ())}
        assert db.scalar(select(AuditLog).where(AuditLog.action == "claims_uploaded")) is not None
    # the same hospital's other key never matches: hashes are per tenant
    assert ingest.member_key("1234567890", "h2", SECRET) != ingest.member_key("1234567890", "h1", SECRET)


def test_reload_needs_replace(real_sessions):
    frame = table(CLAIMS_CSV.replace("X-RAY WRIST,2,,", "X-RAY WRIST,2,150,"))
    ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)
    with pytest.raises(KbError, match="replace"):
        ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)
    assert ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET, replace=True)["replaced"] == 2
    with real_sessions() as db:
        assert len(db.scalars(select(ClaimItem)).all()) == 3


@pytest.mark.parametrize(("change", "message"), [
    (lambda t: t.replace("Claim Ref,", "Ref,"), "missing column"),
    (lambda t: t.replace("2025-03-01,2025-03-05", "01/03/2025,2025-03-05", 1), "ISO date"),
    (lambda t: t.replace("denied,0", "rejected,0", 1), "outcome must be"),
    (lambda t: t.replace("X-RAY WRIST,2,", "X-RAY WRIST,0,"), "quantity"),
    (lambda t: t, "unit_price or amount"),  # the emergency claim has neither
    (lambda t: t.replace("C-1,Bupa Arabia,1234567890,2025-03-01,2025-03-05,outpatient,LAB2", "C-1,,1234567890,2025-03-01,2025-03-05,outpatient,LAB2"), "payer is required"),
])
def test_bad_rows_are_refused_with_the_row(real_sessions, change, message):
    with pytest.raises(KbError, match=message):
        ingest.ingest_claims(real_sessions, "h1", "u1", table(change(CLAIMS_CSV)), SECRET)
    with real_sessions() as db:
        assert db.scalars(select(Claim)).all() == []  # nothing half-loaded


def test_duplicate_item_number(real_sessions):
    text = "claim_ref,payer,service_date,service_code,quantity,amount,item_seq\nC-9,BUPA,2025-01-01,A,1,10,1\nC-9,BUPA,2025-01-01,B,1,10,1\n"
    with pytest.raises(KbError, match="appears twice"):
        ingest.ingest_claims(real_sessions, "h1", "u1", table(text), SECRET)


def test_excel_and_unknown_formats(real_sessions):
    buffer = io.BytesIO()
    pd.DataFrame({"claim_ref": ["X-1"], "payer": ["MEDGULF"], "service_date": ["2025-02-01"], "service_code": ["S"],
                  "quantity": [1], "amount": [50]}).to_excel(buffer, index=False)
    frame = ingest.read_table(buffer.getvalue(), "claims.xlsx")
    assert ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)["items"] == 1
    with pytest.raises(KbError, match=r"\.xlsx and \.csv"):
        ingest.read_table(b"x", "claims.pdf")


def test_approvals_coverage_and_documents(real_sessions):
    ingest.ingest_claims(real_sessions, "h1", "u1", table(CLAIMS_CSV.replace("X-RAY WRIST,2,,", "X-RAY WRIST,2,150,")), SECRET)
    approvals = ("pa_ref,member_id,payer,service_code,approved_qty,decided_on,valid_until\n"
                 "PA-1,1234567890,BUPA,LAB1,1,2025-02-25,2025-03-25\nPA-1,1234567890,BUPA,LAB2,1,2025-02-25,2025-03-25\n")
    assert ingest.ingest_approvals(real_sessions, "h1", "u1", table(approvals), SECRET) == {"approvals": 2}
    assert ingest.ingest_approvals(real_sessions, "h1", "u1", table(approvals), SECRET) == {"approvals": 2}  # replaces
    coverage = "member_id,payer,policy_start,policy_end,policy_class\n1234567890,Bupa,2025-01-01,2025-12-31,A\n"
    assert ingest.ingest_coverage(real_sessions, "h1", "u1", table(coverage), SECRET) == {"members": 1}
    with pytest.raises(KbError, match="before policy_start"):
        ingest.ingest_coverage(real_sessions, "h1", "u1", table(coverage.replace("2025-12-31", "2024-12-31")), SECRET)
    doc = ingest.add_document(real_sessions, "h1", "u1", "C-1", "clinical_note", "Visit note",
                              "History\nPolyuria for 3 weeks.\n\nPlan\nHbA1c is required to confirm diabetes.", attached=True)
    assert doc == {"doc_ref": "DOC-C-1-U1", "sections": 2}
    with real_sessions() as db:
        assert len(db.scalars(select(PriorAuthorization)).all()) == 2
        member = db.scalar(select(Member))
        assert member.payer == "BUPA" and member.member_key == ingest.member_key("1234567890", "h1", SECRET)
        stored = db.scalar(select(ClaimDocument))
        assert [s["ref"] for s in stored.sections] == ["S1", "S2"] and stored.sections[1]["heading"] == "Plan"
        assert db.scalar(select(Claim).where(Claim.claim_ref == "C-1")).attachments == ["DOC-C-1-U1"]
    with pytest.raises(NotFound):
        ingest.add_document(real_sessions, "h1", "u1", "C-404", "clinical_note", "x", "text", attached=False)
    with pytest.raises(KbError, match="no text"):
        ingest.add_document(real_sessions, "h1", "u1", "C-1", "clinical_note", "x", "  \n\n ", attached=False)


def test_sandbox_refuses_real_claims(claims_sessions):
    with pytest.raises(SandboxConflict):
        ingest.ingest_claims(claims_sessions, EVAL_TENANT, "u1", table(CLAIMS_CSV.replace("X-RAY WRIST,2,,", "X-RAY WRIST,2,1,")), SECRET)


def test_prod_needs_a_data_key(real_sessions, monkeypatch):
    from rcm.config import settings as settings_module

    monkeypatch.setattr(settings_module.get_settings(), "env", "prod")
    monkeypatch.setattr(settings_module.get_settings(), "data_key", "")
    with pytest.raises(KbError, match="RCM_DATA_KEY"):
        ingest.ingest_coverage(real_sessions, "h1", "u1", table("member_id,payer,policy_start,policy_end\n1,BUPA,2025-01-01,2025-02-01\n"), SECRET)
