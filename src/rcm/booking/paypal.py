"""PayPal Checkout (Orders v2) for the booking fee: the server makes the order and takes the money, never the browser.

The page shows PayPal's buttons (the JS SDK with the public client id). The server creates the order for the fee
with the booking as its reference; the visitor approves it in PayPal's window; the money moves only when the visitor
confirms the booking and the server captures the order. A capture counts only for the right amount, currency and
booking (service.py checks them). Every call carries a PayPal-Request-Id, so a repeated call returns the first answer
instead of a second charge.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from decimal import Decimal

import httpx

BASES = {"sandbox": "https://api-m.sandbox.paypal.com", "live": "https://api-m.paypal.com"}
# PayPal refused this payer or this payment, not our request: the visitor may pay another way. COMPLIANCE_VIOLATION
# also comes from the countries of the two accounts (e.g. PayPal refuses payments inside Egypt between two Egyptian
# accounts), so the owner is told as well (service.py).
REFUSED = ("INSTRUMENT_DECLINED", "COMPLIANCE_VIOLATION", "PAYER_CANNOT_PAY", "PAYEE_BLOCKED_TRANSACTION")


class PaymentError(RuntimeError):
    """`code`: declined (the card or account refused: the visitor may pay another way), not_approved, unavailable,
    failed."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code} {detail}".strip())
        self.code, self.detail = code, detail


@dataclass(frozen=True)
class Capture:
    order_id: str
    capture_id: str
    status: str  # COMPLETED, or PENDING (paid, PayPal still settling it)
    amount: Decimal
    currency: str
    reference: str | None


def _issue(res: httpx.Response) -> str:
    try:
        details = res.json().get("details") or [{}]
    except ValueError:
        return ""
    return str(details[0].get("issue", ""))


class PayPal:
    def __init__(self, client_id: str, client_secret: str, env: str = "sandbox", http: httpx.Client | None = None,
                 timeout: float = 20.0) -> None:
        self.client_id, self.client_secret = client_id, client_secret
        self.base = BASES[env]
        self.http = http or httpx.Client(timeout=timeout)
        self._token: tuple[str, float] | None = None
        self._lock = threading.Lock()

    def _access_token(self) -> str:
        with self._lock:
            if self._token and self._token[1] > time.monotonic():
                return self._token[0]
            try:
                res = self.http.post(f"{self.base}/v1/oauth2/token", data={"grant_type": "client_credentials"},
                                     auth=(self.client_id, self.client_secret))
            except httpx.HTTPError as exc:
                raise PaymentError("unavailable", type(exc).__name__) from exc
            if res.status_code != 200:
                raise PaymentError("unavailable", f"token {res.status_code}")
            body = res.json()
            self._token = (body["access_token"], time.monotonic() + int(body.get("expires_in", 3600)) - 60)
            return self._token[0]

    def _call(self, method: str, path: str, request_id: str | None = None, **kwargs) -> httpx.Response:
        headers = {"Authorization": "Bearer " + self._access_token(), "Prefer": "return=representation"}
        if request_id:
            headers["PayPal-Request-Id"] = request_id
        try:
            return self.http.request(method, self.base + path, headers=headers, **kwargs)
        except httpx.HTTPError as exc:
            raise PaymentError("unavailable", type(exc).__name__) from exc

    def create_order(self, *, amount: Decimal, currency: str, reference: str, description: str, brand: str) -> str:
        body = {
            "intent": "CAPTURE",
            "purchase_units": [{"reference_id": reference, "description": description[:127],
                                "amount": {"currency_code": currency, "value": f"{amount:.2f}"}}],
            # application_context (not payment_source.paypal) so the same settings hold for the card button too:
            # nothing is shipped, and PayPal's window says "Continue" (the visitor confirms on our page)
            "application_context": {"brand_name": brand[:127], "shipping_preference": "NO_SHIPPING",
                                    "user_action": "CONTINUE"},
        }
        res = self._call("POST", "/v2/checkout/orders", request_id=f"order-{reference}", json=body)
        if res.status_code not in (200, 201):
            raise PaymentError("unavailable", f"create {res.status_code} {_issue(res)}")
        return res.json()["id"]

    def order_status(self, order_id: str) -> str:
        """CREATED, APPROVED (the buyer approved; not captured yet), COMPLETED, ... as PayPal has it now."""
        res = self._call("GET", f"/v2/checkout/orders/{order_id}")
        if res.status_code != 200:
            raise PaymentError("unavailable" if res.status_code >= 500 else "failed", f"order {res.status_code}")
        return str(res.json().get("status", ""))

    def capture(self, order_id: str) -> Capture:
        res = self._call("POST", f"/v2/checkout/orders/{order_id}/capture", request_id=f"capture-{order_id}", json={})
        if res.status_code == 422 and _issue(res) == "ORDER_ALREADY_CAPTURED":
            res = self._call("GET", f"/v2/checkout/orders/{order_id}")
        elif res.status_code == 422:
            issue = _issue(res)
            raise PaymentError("declined" if issue in REFUSED else
                               "not_approved" if issue == "ORDER_NOT_APPROVED" else "failed", issue)
        if res.status_code not in (200, 201):
            raise PaymentError("failed" if res.status_code < 500 else "unavailable", f"capture {res.status_code}")
        return self._read(res.json())

    @staticmethod
    def _read(order: dict) -> Capture:
        unit = (order.get("purchase_units") or [{}])[0]
        captures = unit.get("payments", {}).get("captures") or []
        if not captures:
            raise PaymentError("failed", f"no capture (order {order.get('status')})")
        cap = captures[0]
        return Capture(order_id=order.get("id", ""), capture_id=cap.get("id", ""), status=cap.get("status", ""),
                       amount=Decimal(str(cap.get("amount", {}).get("value", "0"))),
                       currency=cap.get("amount", {}).get("currency_code", ""), reference=unit.get("reference_id"))
