"""Approvals and payments from NPHIES messages, stored next to the claims on file (rcm.adapters.nphies)."""

import copy
import json
from datetime import date
from pathlib import Path

from sqlalchemy import select

from rcm.adapters import nphies
from rcm.claims import ingest
from rcm.db.world_models import ClaimPayment, PriorAuthorization

SECRET = "s" * 32
DATA = Path(__file__).parents[2] / "data" / "nphies"


def official(name: str) -> dict:
    return json.loads((DATA / name).read_text())


def messages(*bundles: dict) -> bytes:
    return json.dumps(list(bundles)).encode()


def claims(text: str, tenant: str, sessions) -> None:
    ingest.ingest_claims(sessions, tenant, "u1", ingest.read_table(text.encode(), "claims.csv"), SECRET)


def response_with(outcome: str, quantity: float | None = None) -> dict:
    """The official prior-auth response with its item's outcome (and approved quantity) changed."""
    bundle = copy.deepcopy(official("priorauth-response.json"))
    response = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "ClaimResponse")
    item = response["item"][0]
    item["extension"][0]["valueCodeableConcept"]["coding"][0]["code"] = outcome
    for adj in item["adjudication"]:
        if quantity is not None and adj["category"]["coding"][0]["code"] == "approved-quantity":
            adj["value"] = quantity
    return bundle


def approvals(sessions, tenant: str) -> list[tuple]:
    with sessions() as db:
        return [(p.pa_ref, p.service_code, p.member_key, p.payer, p.requested_qty, p.approved_qty, p.status,
                 p.decided_on, p.valid_until, p.origin)
                for p in db.scalars(select(PriorAuthorization).where(PriorAuthorization.tenant_id == tenant))]


def test_an_approval_takes_the_patient_and_payer_of_the_claim_that_cites_it(real_sessions):
    claims("claim_ref,payer,member_id,service_date,service_code,quantity,amount,pa_refs\n"
           "C-9,Tawuniya,M-77,2023-12-04,30571-00-00,1,400,Auth_455433\n", "h1", real_sessions)
    content = messages(official("priorauth-request.json"), official("priorauth-response.json"))
    out = nphies.import_messages(real_sessions, "h1", "u1", content, secret=SECRET)
    assert (out["approvals"], out["already_stored"], out["not_answers"]) == (1, 0, {})
    assert approvals(real_sessions, "h1") == [
        ("Auth_455433", "30571-00-00", ingest.member_key("M-77", "h1", SECRET), "TAWUNIYA", 1.0, 1.0, "approved",
         date(2023, 12, 5), date(2023, 12, 20), "uploaded")]
    again = nphies.import_messages(real_sessions, "h1", "u1", content, secret=SECRET)
    assert (again["approvals"], again["already_stored"]) == (0, 1)


def test_an_approval_no_claim_cites_yet_is_keyed_by_the_hashed_member_number(real_sessions):
    content = messages(official("priorauth-request.json"), official("poll-response.json"))
    out = nphies.import_messages(real_sessions, "h1", "u1", content, secret=SECRET)
    assert out["approvals"] == 1
    [row] = approvals(real_sessions, "h1")
    assert row[2] == ingest.member_key("0000000002", "h1", SECRET) and "0000000002" not in row[2]
    assert row[3] == "SAUDI NATIONAL INSURANCE"
    # without the tenant's key nothing about the member can be stored: the approval is counted, not guessed
    out = nphies.import_messages(real_sessions, "h2", "u1", content)
    assert out["approvals"] == 0 and out["not_answers"] == {"approval_without_member_or_payer": 1}


def test_an_approval_needs_its_request_and_a_rejected_one_is_never_stored(real_sessions):
    out = nphies.import_messages(real_sessions, "h1", "u1", messages(official("priorauth-response.json")), secret=SECRET)
    assert out["approvals"] == 0 and out["not_answers"] == {"approval_without_its_request": 1}
    rejected = messages(official("priorauth-request.json"), response_with("rejected"))
    out = nphies.import_messages(real_sessions, "h1", "u1", rejected, secret=SECRET)
    assert out["approvals"] == 0 and out["not_answers"] == {"rejected_approval_item": 1}
    zero = messages(official("priorauth-request.json"), response_with("approved", 0))
    assert nphies.import_messages(real_sessions, "h1", "u1", zero, secret=SECRET)["approvals"] == 0
    assert approvals(real_sessions, "h1") == []
    partial = messages(official("priorauth-request.json"), response_with("partial"))
    assert nphies.import_messages(real_sessions, "h1", "u1", partial, secret=SECRET)["approvals"] == 1
    assert approvals(real_sessions, "h1")[0][6] == "partial"


def test_a_payment_is_stored_once_for_a_claim_on_file_and_kept_apart_from_its_answers(real_sessions):
    content = messages(official("payment-reconciliation.json"))
    out = nphies.import_messages(real_sessions, "h1", "u1", content, secret=SECRET)
    assert (out["payments"], out["claims_not_on_file"], out["examples_not_on_file"]) == (0, 1, ["req_29309905401"])
    claims("claim_ref,payer,member_id,service_date,service_code,quantity,amount\n"
           "req_29309905401,Bupa,M-1,2023-12-01,A,1,241.5\n", "h1", real_sessions)
    out = nphies.import_messages(real_sessions, "h1", "u1", content, secret=SECRET)
    assert (out["payments"], out["paid_amount"], out["answers"], out["claims_not_on_file"]) == (1, 239.55, 0, 0)
    with real_sessions() as db:
        [p] = db.scalars(select(ClaimPayment)).all()
        assert (p.tenant_id, p.claim_ref, p.kind, p.amount, p.paid_on, p.origin) == (
            "h1", "req_29309905401", "payment", 239.55, date(2023, 12, 6), "uploaded")
        assert p.components["nphies_fee"] == -1.95 and p.payment_ref == "URN-987590432322"
    again = nphies.import_messages(real_sessions, "h1", "u1", content, secret=SECRET)
    assert (again["payments"], again["already_stored"]) == (0, 1)
    # another hospital's claim with the same reference never receives this one's payment
    assert nphies.import_messages(real_sessions, "h2", "u1", content, secret=SECRET)["payments"] == 0
