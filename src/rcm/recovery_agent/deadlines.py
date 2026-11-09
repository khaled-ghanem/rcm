"""Operational response targets with an explicit start event and policy provenance.

A missed target is a review signal, never an instruction to close a claim. The
15-day fallback is provisional: published CHI guidance uses different windows.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from rcm.world.official import RESPONSE_DAYS


def today() -> date:
    return datetime.now(ZoneInfo("Asia/Riyadh")).date()


@dataclass(frozen=True)
class Window:
    days: int = RESPONSE_DAYS
    source: str = "operational_default"
    reference: str = "CHI 90(13); verify applicable policy against AR.10.2"
    documented: bool = False
    synthetic: bool = False


class DeadlineWindows:
    def __init__(self, settings: dict[str, Window], contracts: list[tuple], clauses: dict[int, Window]):
        self.settings, self.contracts, self.clauses = settings, contracts, clauses

    def policy(self, payer: str, on: date) -> Window:
        if payer in self.settings:
            return self.settings[payer]
        contract = next((cid for cid, p, start, end in self.contracts
                         if p == payer and start <= on and (end is None or end >= on)), None)
        return self.clauses.get(contract, Window()) if contract is not None else Window()

    def __call__(self, payer: str, on: date) -> int:
        return self.policy(payer, on).days


def describe(window: Window, decision: dict) -> dict:
    received = decision.get("received_on")
    start = received or decision["decided_on"]
    due = start + timedelta(days=window.days)
    return {"date": due, "start": start, "start_event": "received" if received else "decision_proxy",
            "days": window.days, "calendar": "calendar_days", "source": window.source,
            "reference": window.reference, "synthetic": window.synthetic,
            "estimated": not (received and window.documented and not window.synthetic),
            "overdue": due < today(), "age_days": max(0, (today() - start).days)}


def for_item(windows, payer: str, service_date: date, decision: dict) -> dict:
    policy = windows.policy(payer, service_date) if isinstance(windows, DeadlineWindows) else Window(
        days=windows(payer, service_date), source="configured", reference="Configured response target")
    return describe(policy, decision)
