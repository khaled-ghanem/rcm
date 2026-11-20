"""NPHIES messages in, read against the published Financial Services IG examples (tests/data/nphies/README.md)."""

import copy
import json
from datetime import date
from pathlib import Path

import pytest

from rcm.adapters.nphies import read_messages
from rcm.explain.nphies import known_codes
from rcm.world.kb import KbError

DATA = Path(__file__).parents[2] / "data" / "nphies"


def raw(name: str) -> bytes:
    return (DATA / name).read_bytes()


def official(name: str) -> dict:
    return json.loads(raw(name))


def denied_variant(outcome: str = "rejected", eligible: float | None = None) -> dict:
    """The official claim response with item 2 denied: its outcome, an adjudication reason from the official list and a
    note the item points at (the guide has no denied example; this is the element its profile binds the list to)."""
    bundle = copy.deepcopy(official("claim-response.json"))
    response = next(e["resource"] for e in bundle["entry"] if e["resource"]["resourceType"] == "ClaimResponse")
    item = next(i for i in response["item"] if i["itemSequence"] == 2)
    item["extension"][0]["valueCodeableConcept"]["coding"][0]["code"] = outcome
    for adj in item["adjudication"]:
        code = adj["category"]["coding"][0]["code"]
        if code == "eligible":
            adj["amount"]["value"] = 0 if eligible is None else eligible
            adj["reason"] = {"coding": [{"system": "http://nphies.sa/terminology/CodeSystem/adjudication-reason",
                                         "code": "MN-1-1"}]}
    item["noteNumber"] = [1]
    response["processNote"] = [{"number": 1, "text": "Not medically justified as documented."}]
    return bundle


def test_the_official_claim_response_gives_one_answer_per_item():
    m = read_messages(raw("claim-response.json"))
    assert [(a.claim_ref, a.item_seq, a.outcome, a.approved_amount, a.approved_qty) for a in m.answers] == [
        ("req_3085", 1, "approved", 5000.0, 1.0), ("req_3085", 2, "approved", 300.0, 1.0)]
    assert all(a.decided_on == date(2023, 12, 6) and a.reason_codes == [] and a.response_id == "48100" for a in m.answers)
    assert m.requests == []


def test_a_prior_authorization_is_read_with_the_service_its_request_names_even_inside_a_poll_response():
    request = read_messages(raw("priorauth-request.json")).approval_requests["req_1124856069"]
    assert request.services == {1: ("30571-00-00", 1.0)}  # the service is only in the hospital's own request
    assert (request.member_id, request.insurer) == ("0000000002", "Saudi National Insurance")
    for name in ("priorauth-response.json", "poll-response.json"):
        m = read_messages(raw(name))
        assert m.answers == [] and m.skipped == {}, name  # an approval is not a claim answer
        assert [(a.request_ref, a.item_seq, a.pa_ref, a.outcome, a.approved_qty, a.decided_on, a.valid_until)
                for a in m.approvals] == [("req_1124856069", 1, "Auth_455433", "approved", 1.0, date(2023, 12, 5),
                                           date(2023, 12, 20))], name


def test_a_payment_line_is_money_for_one_claim_net_of_the_nphies_fee():
    m = read_messages(raw("payment-reconciliation.json"))
    assert m.answers == [] and m.approvals == [] and m.skipped == {}
    [p] = m.payments
    assert (p.reconciliation_ref, p.line, p.claim_ref, p.kind, p.amount, p.paid_on) == (
        "90581", "1", "req_29309905401", "payment", 239.55, date(2023, 12, 6))
    assert p.components == {"payment": 241.5, "early_fee": 0.0, "nphies_fee": -1.95}
    assert (p.response_ref, p.payment_ref) == ("res_10411448401", "URN-987590432322")


def test_the_official_information_request_is_read_with_its_claim_and_text():
    m = read_messages(raw("communication-request.json"))
    assert len(m.requests) == 1
    r = m.requests[0]
    assert r.claim_ref == "req_1188070" and r.request_id == "req_1124856069"
    assert r.text.startswith("Please provide an updated lab report")


def test_a_denied_item_carries_its_reason_code_and_the_payers_note():
    m = read_messages(json.dumps(denied_variant()).encode())
    second = next(a for a in m.answers if a.item_seq == 2)
    assert (second.outcome, second.approved_amount, second.reason_codes) == ("denied", 0.0, ["MN-1-1"])
    assert second.remark == "Not medically justified as documented."
    first = next(a for a in m.answers if a.item_seq == 1)
    assert first.outcome == "approved" and first.remark is None  # the note belongs to item 2 only
    partial = next(a for a in read_messages(json.dumps(denied_variant("partial", 200)).encode()).answers if a.item_seq == 2)
    assert (partial.outcome, partial.approved_amount) == ("partial", 200.0)


def test_arrays_ndjson_and_pended_items():
    pended = denied_variant("pended")
    ndjson = (json.dumps(official("claim-response.json")) + "\n" + json.dumps(official("communication-request.json"))).encode()
    m = read_messages(ndjson)
    assert len(m.answers) == 2 and len(m.requests) == 1
    m = read_messages(json.dumps([pended]).encode())
    assert [a.item_seq for a in m.answers] == [1] and m.skipped == {"pended_item": 1}  # not an answer yet
    with pytest.raises(KbError):
        read_messages(b"claim_ref,payer\nC-1,BUPA\n")
    with pytest.raises(KbError):
        read_messages(b"")


def test_our_reason_list_is_the_official_one():
    codes = {c["code"] for c in official("CodeSystem-adjudication-reason.json")["concept"]}
    assert len(codes) == 71 and codes == set(known_codes())
