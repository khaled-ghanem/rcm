"""What the agent hands over (a package per claim and round) and what comes back from the payer.

A package holds one action per denied item. Only `appeal` sends something to the payer, on a route, with assertions;
an assertion is one of `mechanisms.ASSERTIONS` and carries the evidence ids that prove it. The other actions keep the
work inside the hospital: close a correct denial, ask the treating clinician to document, ask the admin to upload what
is missing (a contract, a price list), or ask the payer for the reason of a denial that gave none.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from rcm.world.mechanisms import ROUTES

ACTION_APPEAL = "appeal"
ACTION_NOT_RECOVERABLE = "not_recoverable"  # the denial is correct: close it, do not spend effort
ACTION_CLINICIAN = "clinician_task"  # nothing can be sent until the treating clinician documents or clarifies
ACTION_KNOWLEDGE = "obtain_knowledge"  # the case is winnable only with knowledge not on file (a contract, a price list)
ACTION_ASK_REASON = "request_reason"  # the payer gave no usable reason; ask for it (CHI Executive Regulation art. 98)
ACTION_ACCEPT = "accept"  # stop: the payer's final answer stands or the amount is not worth another round
ACTION_REVIEW = "human_review"  # a reason no playbook covers: a person decides
# the claim itself carries a wrong or missing field (a code, the diagnosis order or type, a field NPHIES refused): the
# coder corrects it and the claim goes again; no letter. Which way it goes (fix and resend, cancel and a new claim, or a
# Communication when the payer paid part of the claim) is in the finding's route and corrections.
ACTION_CORRECT = "correct"
ACTIONS = (ACTION_APPEAL, ACTION_NOT_RECOVERABLE, ACTION_CLINICIAN, ACTION_KNOWLEDGE, ACTION_ASK_REASON, ACTION_ACCEPT,
           ACTION_REVIEW, ACTION_CORRECT)
SENDING_ACTIONS = (ACTION_APPEAL, ACTION_ASK_REASON, ACTION_CORRECT)  # a correction sends a corrected claim, no letter
# a task that makes the claims physician decide a package that is otherwise administrative: an emergency visit proves
# no approval was needed for the emergency care, but whether a usually planned service (a dental procedure) was part
# of it is a clinical judgement
TASK_EMERGENCY_CARE = "emergency_care"

ROUTE_SETTLEMENT = "chi_settlement"  # CHI Conciliation and Settlement Center (art. 90-15), after a failed dispute
APPEAL_ROUTES = tuple(r for r in ROUTES if r not in ("clinician_task", "not_recoverable")) + (ROUTE_SETTLEMENT,)

OUTCOME_PAID = "paid"
OUTCOME_UPHELD = "upheld"
OUTCOME_INFO = "info_request"
OUTCOME_REASON = "reason_given"


@dataclass
class Assertion:
    key: str
    item_seq: int | None
    evidence: list[str] = field(default_factory=list)


@dataclass
class ItemAction:
    item_seq: int
    action: str
    route: str | None = None
    assertions: list[Assertion] = field(default_factory=list)
    reason_code: str | None = None  # the code the agent worked from (given by the payer, or read from the remark)
    note: str = ""  # one line for the reviewer: what was found and why this action
    confidence: float = 0.0  # the agent's chance of winning (0 for actions that send nothing)
    at_stake: float = 0.0
    expected_value: float = 0.0
    note_ar: str = ""  # the same line in Arabic
    correction: str | None = None  # a correction's kind (fix_resend, coding, ...): how it goes back through NPHIES


@dataclass
class Package:
    case_id: str
    claim_ref: str
    round: int
    actions: list[ItemAction]
    attachments: list[str] = field(default_factory=list)  # document refs sent with the package
    corrections: dict = field(default_factory=dict)  # changed claim fields, e.g. {"pa_refs": ["PA-000123"]}
    letter_en: str = ""
    letter_ar: str = ""
    citations: list[str] = field(default_factory=list)  # every evidence id the letters cite
    tasks: list[dict] = field(default_factory=list)  # internal work: {"kind", "owner", "text", "text_ar", "item_seq"}
    priority: float = 0.0  # expected recovery in SAR, for the work queue
    deadline: date | None = None
    trace: list[dict] = field(default_factory=list)  # tool calls, for the audit trail
    usage: dict = field(default_factory=dict)  # {"tool_calls": n, "llm_calls": n, "input_tokens": n, "output_tokens": n}
    evidence: list[dict] = field(default_factory=list)  # [{id, kind, summary, data}] the statements and letters rest on
    sheet: list[dict] = field(default_factory=list)  # what to do in NPHIES (or outside it) per route: sheet.action_sheet

    def sending(self) -> list[ItemAction]:
        return [a for a in self.actions if a.action in SENDING_ACTIONS]

    def action_for(self, item_seq: int) -> ItemAction | None:
        return next((a for a in self.actions if a.item_seq == item_seq), None)


@dataclass
class ItemResponse:
    item_seq: int
    outcome: str  # paid | upheld | info_request | reason_given
    paid_amount: float = 0.0  # paid in this round
    reason_codes: list[str] = field(default_factory=list)
    remark: str = ""
    info_request: str | None = None


@dataclass
class PayerResponse:
    case_id: str
    round: int
    decided_on: date
    items: list[ItemResponse]

    def item(self, item_seq: int) -> ItemResponse | None:
        return next((i for i in self.items if i.item_seq == item_seq), None)


@dataclass
class Exchange:
    """One round: what the hospital sent and what the payer answered."""

    package: Package
    response: PayerResponse
    sent_on: date
