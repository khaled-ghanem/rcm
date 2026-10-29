"""Baselines the agent must beat.

* `NoActionAgent` sends nothing: what is lost when denials are left alone.
* `AppealAllAgent` is the old way: every denied item gets the same generic appeal letter on a resubmission, with no
  evidence. It wins only where a payer reverses out of goodwill, and wastes effort on every correct denial.
"""

from __future__ import annotations

from sqlalchemy.orm import Session, sessionmaker

from rcm.recovery_agent.intake import denied_items
from rcm.recovery_agent.tools import Toolbox
from rcm.recovery_agent.types import (
    ACTION_ACCEPT,
    ACTION_APPEAL,
    ACTION_NOT_RECOVERABLE,
    OUTCOME_PAID,
    Exchange,
    ItemAction,
    Package,
)
from rcm.world.mechanisms import ROUTE_JUSTIFIED


class NoActionAgent:
    name = "no-action"

    def __init__(self, sessions: sessionmaker[Session], tenant_id: str) -> None:
        self.tools = Toolbox(sessions, tenant_id)

    def prepare(self, case_id: str, claim_ref: str, round_: int, history: list[Exchange]) -> Package:
        case = self.tools.get_case(claim_ref)
        actions = [ItemAction(d.item.seq, ACTION_NOT_RECOVERABLE, at_stake=d.at_stake) for d in denied_items(case)]
        return Package(case_id, claim_ref, round_, actions)


class AppealAllAgent:
    """One generic appeal per denied item, once; no evidence, no follow-up."""

    name = "appeal-all-template"

    def __init__(self, sessions: sessionmaker[Session], tenant_id: str) -> None:
        self.tools = Toolbox(sessions, tenant_id)

    def prepare(self, case_id: str, claim_ref: str, round_: int, history: list[Exchange]) -> Package:
        case = self.tools.get_case(claim_ref)
        denied = denied_items(case)
        if history:
            last = history[-1].response
            actions = [ItemAction(d.item.seq, ACTION_ACCEPT, at_stake=d.at_stake) for d in denied
                       if (r := last.item(d.item.seq)) is None or r.outcome != OUTCOME_PAID]
            return Package(case_id, claim_ref, round_, actions)
        actions = [ItemAction(d.item.seq, ACTION_APPEAL, ROUTE_JUSTIFIED, reason_code=d.code, at_stake=d.at_stake)
                   for d in denied]
        letter_en = (f"Claim {claim_ref}: we request reconsideration of the denied items; the services were medically "
                     "necessary and provided as requested.")
        letter_ar = f"المطالبة {claim_ref}: نطلب إعادة النظر في البنود المرفوضة؛ فقد كانت الخدمات ضرورية طبياً وقُدمت كما طُلبت."
        return Package(case_id, claim_ref, round_, actions, letter_en=letter_en, letter_ar=letter_ar)
