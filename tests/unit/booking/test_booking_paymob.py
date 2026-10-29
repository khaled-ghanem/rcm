"""Paymob: the payment intention request and the HMAC of both callbacks (no network)."""

import hashlib
import hmac
import json

import httpx

from rcm.booking.paymob import HMAC_FIELDS, Paymob, signature, transaction

SECRET = "hmac-secret-for-tests"

# a processed (POST) notification's obj, shaped like Paymob's documented sample
OBJ = {"id": 192036465, "pending": False, "amount_cents": 100000, "success": True, "is_auth": False,
       "is_capture": False, "is_standalone_payment": True, "is_voided": False, "is_refunded": False,
       "is_3d_secure": True, "integration_id": 4097558, "has_parent_transaction": False,
       "order": {"id": 217503754, "merchant_order_id": "a" * 32}, "created_at": "2024-06-13T11:33:44.592345",
       "currency": "EGP", "error_occured": False, "owner": 302852,
       "source_data": {"type": "card", "pan": "2346", "sub_type": "MasterCard"}}


def test_the_notification_is_signed_over_paymobs_twenty_fields_in_their_order():
    joined = ("1000002024-06-13T11:33:44.592345EGPfalsefalse1920364654097558truefalsefalsefalsetruefalse217503754302852"
              "false2346MasterCardcardtrue")  # the string Paymob's documentation builds from the same values
    assert len(HMAC_FIELDS) == 20
    assert signature(OBJ, SECRET, nested=True) == hmac.new(SECRET.encode(), joined.encode(), hashlib.sha512).hexdigest()


def test_the_redirect_carries_the_same_fields_flat_and_both_verify():
    flat = {"id": "192036465", "pending": "false", "amount_cents": "100000", "success": "true", "is_auth": "false",
            "is_capture": "false", "is_standalone_payment": "true", "is_voided": "false", "is_refunded": "false",
            "is_3d_secure": "true", "integration_id": "4097558", "has_parent_transaction": "false", "order": "217503754",
            "created_at": "2024-06-13T11:33:44.592345", "currency": "EGP", "error_occured": "false", "owner": "302852",
            "source_data.type": "card", "source_data.pan": "2346", "source_data.sub_type": "MasterCard"}
    assert signature(flat, SECRET, nested=False) == signature(OBJ, SECRET, nested=True)
    pm = Paymob("sk", "pk", 1, SECRET)
    assert pm.verify(OBJ, signature(OBJ, SECRET, nested=True).upper(), nested=True)
    assert not pm.verify({**OBJ, "amount_cents": 1}, signature(OBJ, SECRET, nested=True), nested=True)  # tampered
    assert not pm.verify(OBJ, "", nested=True)
    txn = transaction(flat, nested=False)
    assert (txn.success, txn.pending, txn.amount_cents, txn.order_id, txn.reference) == (True, False, 100000, "217503754", None)
    assert transaction(OBJ, nested=True).reference == "a" * 32


def test_the_intention_asks_for_the_fee_with_the_booking_as_its_reference():
    seen = {}

    def route(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = str(request.url), request.headers["Authorization"], json.loads(request.content)
        return httpx.Response(201, json={"client_secret": "egy_csk_test_x", "intention_order_id": 377, "id": "pi_test_1"})

    pm = Paymob("egy_sk_test_k", "egy_pk_test_p", 123, SECRET, http=httpx.Client(transport=httpx.MockTransport(route)))
    made = pm.create_intention(amount_cents=500000, currency="EGP", reference="b" * 32, item="Teriaq meeting",
                               name="Sara Ahmed Ali", email="sara@x.example", notification_url="https://s/notify",
                               redirection_url="https://s/book/return/b", expiration_seconds=900)
    assert (made.client_secret, made.order_id) == ("egy_csk_test_x", "377")
    assert seen["url"] == "https://accept.paymob.com/v1/intention/" and seen["auth"] == "Token egy_sk_test_k"
    body = seen["body"]
    assert body["payment_methods"] == [123] and body["amount"] == 500000 and body["items"][0]["amount"] == 500000
    assert body["billing_data"]["first_name"] == "Sara" and body["billing_data"]["last_name"] == "Ahmed Ali"
    assert body["special_reference"] == "b" * 32 and body["expiration"] == 900
    assert pm.checkout_url("egy_csk_test_x") == "https://eg.checkout.paymob.com/?publicKey=egy_pk_test_p&clientSecret=egy_csk_test_x"
