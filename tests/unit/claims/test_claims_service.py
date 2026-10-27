from datetime import date, timedelta

import pytest

from rcm.claims import ingest
from rcm.claims.model import HEADS, ClaimsModel
from rcm.claims.service import ClaimsService, NotFound
from rcm.recovery_agent.evaluation.harness import EVAL_TENANT
from rcm.world.kb import SandboxConflict

SECRET = "s" * 32
FLAT = ClaimsModel({h: 0.1 for h in HEADS}, "v-test")  # every head a 10% base rate


def test_stored_claim_with_an_unreferenced_approval(claims_world, claims_sessions, issues):
    service = ClaimsService(claims_sessions, None, SECRET, model=FLAT, show_risk=True)  # as once trained on real claims
    ref, seq = next(k for k, (m, _kn) in issues.items() if m == "pa_unlinked")
    claim = next(c for c in claims_world.claims if c.claim_ref == ref)
    report = service.check(EVAL_TENANT, ref)
    assert report["stored"] and report["as_of"] == claim.submitted_on  # answered: read as of its submission
    assert report["verdict"] == "fix"
    item = next(i for i in report["items"] if i["seq"] == seq)
    assert item["blocking"] and item["problems"][0]["code"] == "BE-1-4"
    assert claim.approval_ref in item["problems"][0]["text_en"] and item["facts"]["pa_available"] == [claim.approval_ref]
    assert item["outcome"]["outcome"] != "approved"
    assert item["risk"]["p_cut"] == pytest.approx(1 - 0.9 ** len(HEADS), abs=1e-3)
    assert report["fix_first"][0]["severity"] == "high"
    assert report["summary"]["expected_cut"] == pytest.approx(sum(i["amount"] for i in report["items"]) * item["risk"]["p_cut"], abs=0.05)
    assert {n["key"] for n in report["notes"]} >= {"synthetic_model"}
    assert set(report["model"]["heads"]) == set(HEADS)


def test_without_a_model_the_scrubber_still_answers(claims_sessions, issues):
    service = ClaimsService(claims_sessions, None, SECRET)
    ref, _seq = next(k for k, (m, _kn) in issues.items() if m == "true_duplicate")
    report = service.check(EVAL_TENANT, ref)
    assert report["model"] is None and report["summary"]["expected_cut"] is None
    assert any(p["code"] == "AD-2-4" for i in report["items"] for p in i["problems"])
    with pytest.raises(NotFound):
        service.check(EVAL_TENANT, "CLM-NOPE")
    with pytest.raises(NotFound):
        service.check("another-tenant", ref)  # tenant-scoped


def test_json_claim_finds_the_members_approval(real_sessions):
    approvals = ("pa_ref,member_id,payer,service_code,approved_qty,decided_on,valid_until\n"
                 "PA-7,M-1,BUPA,LAB1,1,2025-02-25,2025-03-25\n")
    ingest.ingest_approvals(real_sessions, "h1", "u1", ingest.read_table(approvals.encode(), "a.csv"), SECRET)
    coverage = "member_id,payer,policy_start,policy_end\nM-1,BUPA,2025-01-01,2025-12-31\n"
    ingest.ingest_coverage(real_sessions, "h1", "u1", ingest.read_table(coverage.encode(), "c.csv"), SECRET)
    service = ClaimsService(real_sessions, None, SECRET)
    payload = {"payer": "Bupa Arabia", "member_id": "M-1", "service_date": date(2025, 3, 1), "submitted_on": date(2025, 3, 3),
               "items": [{"service_code": "LAB1", "service_name": "HBA1C", "quantity": 1, "unit_price": 120}]}
    report = service.check_payload("h1", payload)
    assert not report["stored"] and report["claim_ref"] == "DRAFT" and report["payer"] == "BUPA"
    item = report["items"][0]
    assert item["facts"]["pa_unlinked"] and "PA-7" in item["problems"][0]["text_en"]
    assert item["facts"]["member_covered"] is True and item["facts"]["days_left_to_file"] == 28
    assert {n["key"] for n in report["notes"]} >= {"no_contract", "window_assumed", "no_history"}
    linked = service.check_payload("h1", payload | {"pa_refs": ["PA-7"]})
    assert linked["items"][0]["facts"]["pa_linked"] and not linked["items"][0]["problems"]
    stranger = service.check_payload("h1", payload | {"member_id": "M-2"})
    assert not stranger["items"][0]["facts"]["pa_unlinked"] and stranger["items"][0]["facts"]["member_covered"] is None


def test_json_claim_documents_are_read(real_sessions):
    service = ClaimsService(real_sessions, None, SECRET)
    payload = {"payer": "BUPA", "service_date": date(2025, 3, 1), "submitted_on": date(2025, 3, 2),
               "encounter_type": "outpatient",
               "items": [{"service_code": "X1", "service_name": "MRI LUMBER SPINE", "quantity": 1, "amount": 1500}],
               "documents": [{"doc_type": "clinical_note", "text": "Triage\nCTAS 2 after a fall from height; unstable.",
                              "attached": True}]}
    report = service.check_payload("h1", payload)
    assert report["items"][0]["facts"]["emergency"] is True and report["items"][0]["facts"]["pa_needed"] is False
    # the word "emergency" alone is not triage evidence (CHI art. 103 needs an emergency case, not a label)
    payload["documents"][0]["text"] = "Triage\nEmergency visit: fall from height."
    assert service.check_payload("h1", payload)["items"][0]["facts"]["emergency"] is False


def test_drafts_are_checked_as_of_today_and_listed(real_sessions):
    old = (date.today() - timedelta(days=60)).isoformat()
    text = f"claim_ref,payer,service_date,service_code,quantity,amount\nD-1,BUPA,{old},LAB1,1,100\n"
    ingest.ingest_claims(real_sessions, "h1", "u1", ingest.read_table(text.encode(), "c.csv"), SECRET)
    service = ClaimsService(real_sessions, None, SECRET)
    report = service.check("h1", "D-1")
    assert report["as_of"] == date.today()
    assert report["items"][0]["problems"][0]["code"] == "AD-2-5" and report["verdict"] == "fix"
    listed = service.list_claims("h1")
    assert listed["total"] == 1 and listed["claims"][0]["state"] == "draft" and listed["claims"][0]["submitted_on"] is None
    assert service.list_claims("h1", state="cut")["total"] == 0
    assert service.get_claim("h1", "D-1")["items"][0]["service_code"] == "LAB1"
    service.delete_claim("h1", "admin", "D-1")
    assert service.list_claims("h1")["total"] == 0
    with pytest.raises(NotFound):
        service.delete_claim("h1", "admin", "D-1")


def test_list_states_and_synthetic_claims_stay(claims_sessions, issues):
    service = ClaimsService(claims_sessions, None, SECRET)
    cut = service.list_claims(EVAL_TENANT, state="cut", limit=5)
    assert cut["total"] > 0 and all(c["state"] == "cut" for c in cut["claims"])
    answered = service.list_claims(EVAL_TENANT, state="answered")
    assert answered["total"] >= cut["total"]
    ref = cut["claims"][0]["claim_ref"]
    assert service.list_claims(EVAL_TENANT, q=ref)["claims"][0]["claim_ref"] == ref
    with pytest.raises(SandboxConflict):
        service.delete_claim(EVAL_TENANT, "admin", ref)


def test_history_cache_follows_new_answers(real_sessions):
    service = ClaimsService(real_sessions, None, SECRET)
    from rcm.recovery_agent.tools import Toolbox

    tools = Toolbox(real_sessions, "h1")
    first = service.history(tools)
    assert service.history(tools) is first
    text = ("claim_ref,payer,service_date,service_code,quantity,amount,outcome,approved_amount,reason_codes,decided_on\n"
            "A-1,BUPA,2025-01-01,LAB1,1,100,denied,0,MN-1-1,2025-01-20\n")
    ingest.ingest_claims(real_sessions, "h1", "u1", ingest.read_table(text.encode(), "c.csv"), SECRET)
    second = service.history(tools)
    assert second is not first and second.counts[("BUPA", "LAB1")] == [1, 1, 0]


def test_a_synthetic_risk_model_shows_no_number_only_the_rules(claims_sessions, issues):
    service = ClaimsService(claims_sessions, None, SECRET, model=FLAT)  # the default: the heads are synthetic
    ref, seq = next(k for k, (m, _kn) in issues.items() if m == "pa_unlinked")
    report = service.check(EVAL_TENANT, ref)
    assert all(i["risk"] is None for i in report["items"]) and report["summary"]["expected_cut"] is None
    assert report["model"]["numbers_shown"] is False and {n["key"] for n in report["notes"]} >= {"risk_hidden"}
    item = next(i for i in report["items"] if i["seq"] == seq)
    assert item["problems"][0]["code"] == "BE-1-4" and report["verdict"] == "fix"  # the rules still answer
