"""Paymob (Egypt) for paying the booking fee by card: the Intention API and Paymob's hosted checkout page.

The server creates a payment intention for the fee, with the booking as its special_reference, and sends the visitor
to Paymob's page (Unified Checkout). Paymob then tells the server twice: a POST notification to notification_url
(the source of truth) and the visitor's browser coming back to redirection_url with the result in the query. Both
carry an HMAC (SHA-512 with the account's HMAC secret) over 20 fields in a fixed order; nothing unsigned is believed.
Docs: developers.paymob.com (intention-apis/create-intention, webhook-callbacks-and-hmac/hmac-transaction-callback).
"""

from __future__ import annotations

import hashlib
import hmac as hmac_lib
from dataclasses import dataclass
from urllib.parse import urlencode

import httpx

# the transaction fields signed by Paymob, in Paymob's order (the notification nests obj.id, order.id, source_data.*)
HMAC_FIELDS = ("amount_cents", "created_at", "currency", "error_occured", "has_parent_transaction", "id",
               "integration_id", "is_3d_secure", "is_auth", "is_capture", "is_refunded", "is_standalone_payment",
               "is_voided", "order", "owner", "pending", "source_data.pan", "source_data.sub_type", "source_data.type",
               "success")
PLACEHOLDER = "NA"  # Paymob asks for billing fields the booking form does not collect


class PaymobError(RuntimeError):
    """Paymob refused or did not answer; the message names the call and the status only (no personal data)."""


@dataclass(frozen=True)
class Intention:
    client_secret: str
    order_id: str  # Paymob's order id (intention_order_id): it comes back in the callbacks as order / order.id


@dataclass(frozen=True)
class Transaction:
    """What a signed callback says about the payment."""

    id: str
    order_id: str
    reference: str | None  # our special_reference (the booking id), when Paymob sends it back
    success: bool
    pending: bool
    amount_cents: int
    currency: str
    voided_or_refunded: bool


def _text(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _field(source: dict, name: str, nested: bool):
    """A signed field from the notification's `obj` (nested) or the redirect's query (flat)."""
    if name == "order":
        if nested:
            return (source.get("order") or {}).get("id")
        return source.get("order", source.get("order_id"))
    if nested and name.startswith("source_data."):
        return (source.get("source_data") or {}).get(name.split(".", 1)[1])
    return source.get(name)


def signature(source: dict, secret: str, nested: bool) -> str:
    joined = "".join(_text(_field(source, name, nested)) for name in HMAC_FIELDS)
    return hmac_lib.new(secret.encode(), joined.encode(), hashlib.sha512).hexdigest()


def _flag(value) -> bool:
    return value is True or str(value).lower() == "true"


def transaction(source: dict, nested: bool) -> Transaction:
    order = source.get("order")
    order_id = (order or {}).get("id") if nested else source.get("order", source.get("order_id"))
    reference = (order or {}).get("merchant_order_id") if nested else source.get("merchant_order_id")
    return Transaction(id=_text(source.get("id")), order_id=_text(order_id), reference=reference or None,
                       success=_flag(source.get("success")), pending=_flag(source.get("pending")),
                       amount_cents=int(float(source.get("amount_cents") or 0)), currency=_text(source.get("currency")),
                       voided_or_refunded=_flag(source.get("is_voided")) or _flag(source.get("is_refunded")))


class Paymob:
    def __init__(self, secret_key: str, public_key: str, integration_id: int, hmac_secret: str,
                 api: str = "https://accept.paymob.com", checkout: str = "https://eg.checkout.paymob.com/",
                 http: httpx.Client | None = None, timeout: float = 20.0) -> None:
        self.secret_key, self.public_key, self.integration_id = secret_key, public_key, integration_id
        self.hmac_secret, self.api, self.checkout = hmac_secret, api.rstrip("/"), checkout
        self.http = http or httpx.Client(timeout=timeout)

    def create_intention(self, *, amount_cents: int, currency: str, reference: str, item: str, name: str, email: str,
                         notification_url: str, redirection_url: str, expiration_seconds: int) -> Intention:
        first, _, last = name.strip().partition(" ")
        body = {
            "amount": amount_cents, "currency": currency, "payment_methods": [self.integration_id],
            "items": [{"name": item[:50], "amount": amount_cents, "quantity": 1}],
            "billing_data": {"first_name": first or PLACEHOLDER, "last_name": last.strip() or PLACEHOLDER,
                             "email": email, "phone_number": PLACEHOLDER},
            "special_reference": reference, "expiration": expiration_seconds,
            "notification_url": notification_url, "redirection_url": redirection_url,
        }
        try:
            res = self.http.post(f"{self.api}/v1/intention/", json=body,
                                 headers={"Authorization": f"Token {self.secret_key}"})
        except httpx.HTTPError as exc:
            raise PaymobError(f"intention: {type(exc).__name__}") from exc
        if res.status_code != 201:
            raise PaymobError(f"intention: {res.status_code}")
        data = res.json()
        return Intention(client_secret=data["client_secret"], order_id=_text(data.get("intention_order_id")))

    def checkout_url(self, client_secret: str) -> str:
        return f"{self.checkout}?{urlencode({'publicKey': self.public_key, 'clientSecret': client_secret})}"

    def verify(self, source: dict, received: str, nested: bool) -> bool:
        """The HMAC Paymob sent matches the fields (the notification's obj when nested, else the redirect's query)."""
        if not received or not self.hmac_secret:
            return False
        return hmac_lib.compare_digest(signature(source, self.hmac_secret, nested), received.strip().lower())
