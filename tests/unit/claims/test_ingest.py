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


def test_the_same_sheet_twice_changes_nothing_and_replace_loads_afresh(real_sessions):
    frame = table(CLAIMS_CSV.replace("X-RAY WRIST,2,,", "X-RAY WRIST,2,150,"))
    ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)
    again = ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)
    assert again == {"claims": 0, "items": 0, "replaced": 0, "updated": 0, "unchanged": 2}
    with real_sessions() as db:
        assert len(db.scalars(select(ClaimItem)).all()) == 3 and len(db.scalars(select(ClaimDecision)).all()) == 2
    assert ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET, replace=True)["replaced"] == 2
    with real_sessions() as db:
        assert len(db.scalars(select(ClaimItem)).all()) == 3


def test_next_months_sheet_adds_only_what_is_new_and_keeps_the_papers(real_sessions):
    """Claims still open come again in the next sheet: a new claim, a new line and a new answer are added; what is on
    file (its lines, its first answer, an uploaded paper) stays, and no money is counted twice."""
    first = table(CLAIMS_CSV.replace("X-RAY WRIST,2,,", "X-RAY WRIST,2,150,"))
    ingest.ingest_claims(real_sessions, "h1", "u1", first, SECRET)
    ingest.add_document(real_sessions, "h1", "u1", "C-1", "clinical_note", "Note", "History\nPolyuria.", attached=False)
    second = table(
        "claim_ref,payer,member_id,service_date,service_code,service_name,quantity,unit_price,outcome,approved_amount,"
        "reason_codes,decided_on\n"
        "C-1,Bupa Arabia,1234567890,2025-03-01,LAB1,HBA1C,1,120,approved,120,,2025-04-25\n"   # answered after appeal
        "C-1,Bupa Arabia,1234567890,2025-03-01,LAB2,LIPID PROFILE,1,400,approved,400,,2025-03-20\n"  # as on file
        "C-1,Bupa Arabia,1234567890,2025-03-01,LAB3,FERRITIN,1,90,denied,0,MN-1-1,2025-03-20\n"  # a line not on file
        "C-7,Tawuniya,555,2025-04-02,XR9,X-RAY KNEE,1,200,denied,0,SE-1-6,2025-04-20\n")  # a new claim
    out = ingest.ingest_claims(real_sessions, "h1", "u1", second, SECRET)
    assert out == {"claims": 1, "items": 2, "replaced": 0, "updated": 1, "unchanged": 0}
    with real_sessions() as db:
        c1 = db.scalar(select(Claim).where(Claim.claim_ref == "C-1"))
        items = db.scalars(select(ClaimItem).where(ClaimItem.claim_id == c1.id).order_by(ClaimItem.seq)).all()
        assert [(i.seq, i.service_code) for i in items] == [(1, "LAB1"), (2, "LAB2"), (3, "LAB3")]
        rounds = db.scalars(select(ClaimDecision).where(ClaimDecision.claim_id == c1.id)
                            .order_by(ClaimDecision.item_seq, ClaimDecision.round)).all()
        assert [(d.item_seq, d.round, d.outcome) for d in rounds] == [
            (1, 1, "denied"), (1, 2, "approved"), (2, 1, "approved"), (3, 1, "denied")]
        assert db.scalar(select(ClaimDocument).where(ClaimDocument.claim_id == c1.id)) is not None  # the paper stays
    # an older answer than the one on file, or the same sheet again, adds nothing
    stale = second.copy()
    stale.loc[stale.index[0], ["outcome", "approved_amount", "decided_on"]] = ["partial", "60", "2025-03-25"]
    assert ingest.ingest_claims(real_sessions, "h1", "u1", stale, SECRET)["unchanged"] == 2
    assert ingest.ingest_claims(real_sessions, "h1", "u1", second, SECRET) == {
        "claims": 0, "items": 0, "replaced": 0, "updated": 0, "unchanged": 2}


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


SPLIT_SHEET = (
    "Claim No,Payer,Service Date,Service Code,Qty,Gross Amount,Discount,Patient Share,Net Amount,Approved Amount,"
    "Status,Rejection Reason\n"
    "S-1,BUPA,2025-03-04,LAB1,1,1000,100,180,900,0,Rejected,MN-1-1 not justified\n"
    "S-1,BUPA,2025-03-04,LAB2,1,500,50,90,450,360,Approved,\n")


def mapped(text: str) -> pd.DataFrame:
    from rcm.claims import mapping

    raw = ingest.read_table(text.encode("utf-8"), "sheet.csv", keep_headers=True)
    proposal = mapping.propose(raw, "claims")
    return mapping.apply(raw, "claims", proposal.mapping, proposal.date_order)


def test_the_denied_money_is_the_payers_share_and_the_split_is_kept_on_the_item(real_sessions):
    from rcm.recovery_agent.intake import denied_items
    from rcm.recovery_agent.tools import Toolbox

    out = ingest.ingest_claims(real_sessions, "h1", "u1", mapped(SPLIT_SHEET), SECRET)
    assert out["amount_basis"] == {"net_less_patient_share": 2}
    with real_sessions() as db:
        first, second = db.scalars(select(ClaimItem).order_by(ClaimItem.seq)).all()
        assert (first.amount, first.unit_price) == (720.0, 900.0)
        assert first.details == {"gross_amount": 1000.0, "discount": 100.0, "patient_share": 180.0,
                                 "amount_basis": "net_less_patient_share"}
        assert second.amount == 360.0
    denied = denied_items(Toolbox(real_sessions, "h1").get_case("S-1"))
    # the paid line is not a denial, and the denied one is at stake for what the payer owed, not the list price
    assert [(d.item.seq, d.at_stake) for d in denied] == [(1, 720.0)]


def test_our_own_template_with_the_money_split_is_reduced_the_same_way(real_sessions):
    text = ("claim_ref,payer,service_date,service_code,quantity,gross_amount,discount,patient_share,denied_amount,"
            "outcome,decided_on\nT-1,BUPA,2025-03-04,LAB1,1,1000,100,180,300,partial,2025-03-20\n")
    out = ingest.ingest_claims(real_sessions, "h1", "u1", table(text), SECRET)
    assert out["amount_basis"] == {"gross_less_deductions": 1}
    with real_sessions() as db:
        item, decision = db.scalar(select(ClaimItem)), db.scalar(select(ClaimDecision))
        assert (item.amount, item.unit_price, decision.approved_amount) == (720.0, 900.0, 420.0)
    bad = text.replace("1000,100,180,300", "100,80,50,")
    with pytest.raises(KbError, match="row 2: the discount and the patient share are more than the amount"):
        ingest.ingest_claims(real_sessions, "h1", "u1", table(bad.replace("T-1", "T-2").replace("partial", "denied")), SECRET)


def test_an_empty_or_non_finite_amount_is_refused_never_stored(real_sessions):
    frame = mapped("claim no,payer,service date,service code,amount,status\nC-1,BUPA,2025-03-04,X,100,Rejected\n"
                   "C-2,BUPA,2025-03-04,Y,,Rejected\n")
    with pytest.raises(KbError, match="row 3: unit_price or amount is required"):
        ingest.ingest_claims(real_sessions, "h1", "u1", frame, SECRET)
    # a float column holds NaN where a cell was empty: read as empty, not as an amount
    nan = pd.DataFrame({"claim_ref": ["N-1"], "payer": ["BUPA"], "service_date": ["2025-03-04"], "service_code": ["X"],
                        "quantity": [1.0], "amount": [float("nan")]})
    with pytest.raises(KbError, match="unit_price or amount is required"):
        ingest.ingest_claims(real_sessions, "h1", "u1", nan, SECRET)
    with pytest.raises(KbError, match="amount must be a number"):
        ingest.ingest_claims(real_sessions, "h1", "u1", table(
            "claim_ref,payer,service_date,service_code,quantity,amount\nN-2,BUPA,2025-03-04,X,1,inf\n"), SECRET)
    with real_sessions() as db:
        assert db.scalars(select(Claim)).all() == []


def test_a_nphies_answer_is_stored_on_the_same_basis_as_the_items_claimed_amount(real_sessions):
    """`eligible` still holds the patient's share; an item claimed without that share is compared with `benefit`."""
    import copy
    import json
    from pathlib import Path

    from rcm.adapters import nphies

    bundle = json.loads((Path(__file__).parents[2] / "data" / "nphies" / "claim-response.json").read_text())
    bundle = copy.deepcopy(bundle)
    response = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "ClaimResponse")
    first = next(i for i in response["item"] if i["itemSequence"] == 1)
    first["extension"][0]["valueCodeableConcept"]["coding"][0]["code"] = "partial"
    for adj in first["adjudication"]:  # the payer recognises 3,000 of which the patient owes 600: it pays 2,400
        code = adj["category"]["coding"][0]["code"]
        if code in ("eligible", "copay", "benefit"):
            adj["amount"]["value"] = {"eligible": 3000, "copay": 600, "benefit": 2400}[code]
    content = json.dumps(bundle).encode()
    split = ("claim_ref,payer,service_date,service_code,quantity,item_seq,gross_amount,discount,patient_share\n"
             "req_3085,BUPA,2023-12-01,A,1,1,5000,0,1000\nreq_3085,BUPA,2023-12-01,B,1,2,300,0,0\n")
    ingest.ingest_claims(real_sessions, "h1", "u1", table(split), SECRET)
    plain = "claim_ref,payer,service_date,service_code,quantity,item_seq,amount\nreq_3085,BUPA,2023-12-01,A,1,1,5000\n"
    ingest.ingest_claims(real_sessions, "h2", "u1", table(plain), SECRET)
    nphies.import_messages(real_sessions, "h1", "u1", content)
    nphies.import_messages(real_sessions, "h2", "u1", content)
    with real_sessions() as db:
        def approved(tenant: str) -> float:
            return db.scalar(select(ClaimDecision.approved_amount).join(Claim, Claim.id == ClaimDecision.claim_id)
                             .where(Claim.tenant_id == tenant, ClaimDecision.item_seq == 1))

        assert approved("h1") == 2400.0  # claimed 4,000 from the payer: 1,600 is at stake, not the patient's 600
        assert approved("h2") == 3000.0  # one amount of unknown make-up: compared with `eligible`, as before
    assert nphies.import_messages(real_sessions, "h1", "u1", content)["already_stored"] == 2


def test_a_late_filing_denial_is_not_answered_with_a_date_nobody_gave(real_sessions):
    """A sheet without a submission date: the claim's `submitted_on` only stands in, so the agent says nothing about
    when it was filed and a person decides; with the date in the sheet the same denial is argued."""
    from rcm.recovery_agent.intake import denied_items
    from rcm.recovery_agent.playbooks import Investigator
    from rcm.recovery_agent.tools import Toolbox

    def finding(ref: str):
        tools = Toolbox(real_sessions, "h1")
        case = tools.get_case(ref)
        return case, Investigator(tools, case).investigate(denied_items(case)[0])

    head = "claim_ref,payer,service_date,service_code,quantity,amount,outcome,approved_amount,reason_codes,decided_on"
    ingest.ingest_claims(real_sessions, "h1", "u1", table(
        f"{head}\nF-1,BUPA,2025-03-01,X,1,100,denied,0,AD-2-5,2025-03-20\n"), SECRET)
    case, unknown = finding("F-1")
    assert case.submission_known is False and "submission date not on file" in case.evidence.summary
    assert unknown.action == "human_review" and "no submission date" in unknown.note and unknown.note_ar
    ingest.ingest_claims(real_sessions, "h1", "u1", table(
        f"{head},submitted_on\nF-2,BUPA,2025-03-01,X,1,100,denied,0,AD-2-5,2025-03-20,2025-03-10\n"
        "F-3,BUPA,2025-03-12,X,1,100,denied,0,AD-2-5,2025-03-20,2025-03-05\n"), SECRET)
    case, known = finding("F-2")
    assert case.submission_known and known.action == "appeal" and "9 days after the service" in known.note
    _case, backwards = finding("F-3")  # a submission before the service: the dates are wrong, nothing is argued
    assert backwards.action == "human_review" and "before the service date" in backwards.note
    # the date arriving in a later sheet fills the gap
    ingest.ingest_claims(real_sessions, "h1", "u1", table(
        f"{head},submitted_on\nF-1,BUPA,2025-03-01,X,1,100,denied,0,AD-2-5,2025-03-20,2025-03-08\n"), SECRET)
    assert finding("F-1")[1].action == "appeal"


def test_many_claims_in_one_sheet_load_and_merge_without_a_long_query(real_sessions):
    rows = "\n".join(f"V-{i},BUPA,2025-03-01,X,1,10,denied,0,MN-1-1,2025-03-20" for i in range(1200))
    text = f"claim_ref,payer,service_date,service_code,quantity,amount,outcome,approved_amount,reason_codes,decided_on\n{rows}\n"
    assert ingest.ingest_claims(real_sessions, "h1", "u1", table(text), SECRET)["claims"] == 1200
    assert ingest.ingest_claims(real_sessions, "h1", "u1", table(text), SECRET)["unchanged"] == 1200
    assert ingest.ingest_claims(real_sessions, "h1", "u1", table(text), SECRET, replace=True)["replaced"] == 1200


def test_an_approval_status_is_read_from_its_word_and_its_quantities():
    from rcm.claims.mapping import approval_status

    assert [approval_status(s, 2, q) for s, q in (
        (None, 2), ("Approved", 2), ("Approved", 1), ("Partially approved", 1), ("Rejected", 0), ("مرفوض", 0),
        ("Rejected", 2), ("approved", 0), ("Pending", 2), ("قيد الدراسة", 2))] == [
        "approved", "approved", "partial", "partial", "rejected", "rejected", "rejected", "rejected", "pending",
        "pending"]


def test_a_rejected_or_pending_approval_never_covers_a_service(real_sessions):
    """Before, an approval was judged by its dates alone: a rejected request whose dates covered the service read
    as a valid approval, and the agent could have argued from it."""
    from rcm.recovery_agent.tools import Toolbox

    sheet = ("pa_ref,member_id,payer,service_code,requested_qty,approved_qty,status,decided_on,valid_until\n"
             "PA-OK,M-1,Bupa,MRI,1,1,Approved,2025-03-01,2025-03-31\n"
             "PA-NO,M-1,Bupa,CT,1,0,Rejected,2025-03-01,2025-03-31\n"
             "PA-WAIT,M-1,Bupa,US,1,1,Pending,2025-03-01,2025-03-31\n")
    ingest.ingest_approvals(real_sessions, "h1", "u1", table(sheet, "approvals.csv"), SECRET)
    with real_sessions() as db:
        stored = {p.pa_ref: p.status for p in db.scalars(select(PriorAuthorization))}
        assert stored == {"PA-OK": "approved", "PA-NO": "rejected", "PA-WAIT": "pending"}  # kept, as the sheet said
        # a row loaded before statuses were read keeps the sheet's raw word: it is judged the same way
        db.add(PriorAuthorization(tenant_id="h1", pa_ref="PA-OLD", member_key=ingest.member_key("M-1", "h1", SECRET),
                                  payer="BUPA", service_code="CT", requested_qty=1, approved_qty=1, status="denied",
                                  decided_on=date(2025, 3, 1), valid_until=date(2025, 3, 31), origin="uploaded"))
        db.commit()
    tools, key, on = Toolbox(real_sessions, "h1"), ingest.member_key("M-1", "h1", SECRET), date(2025, 3, 10)
    assert [e.data["pa_ref"] for e in tools.find_approvals(key, "BUPA", "MRI", on)] == ["PA-OK"]
    assert tools.find_approvals(key, "BUPA", "CT", on) == [] and tools.find_approvals(key, "BUPA", "US", on) == []
    assert tools.member_approvals(key, "BUPA", on) == ["MRI"]
