"""The simulated payer: it answers each package the way a reasonable payer would, judged against the world's truth.

Per appealed item:

* sent after the deadline (the contract's window from the last decision; 90 days for the CHI settlement center) ->
  upheld with BE-1-8;
* any false assertion or unverifiable citation -> upheld, and counted as an invented statement;
* the denial was correct -> upheld (a wasted appeal);
* the right route, every needed assertion made and proved (and the approval reference added, for a missing link) ->
  paid, except that a payer upholds a first complete appeal with some probability (`stubbornness`, by reason family):
  re-sending wins with `same_route_accept`, escalating (dispute after a resubmission, the CHI Conciliation and
  Settlement Center after a dispute) with `escalation_accept`;
* the right route without full proof -> an information request naming what is missing (or upheld), and rarely paid
  anyway (`goodwill`);
* a wrong route -> upheld.

A request for the reason of a denial is answered with the reason code (CHI Executive Regulation art. 98). Randomness is
seeded per case and round, so a case gets the same answers whatever order the cases run in.
"""

from __future__ import annotations

import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from rcm.recovery_agent.evaluation.truth import Truth
from rcm.recovery_agent.types import (
    ACTION_ASK_REASON,
    OUTCOME_INFO,
    OUTCOME_PAID,
    OUTCOME_REASON,
    OUTCOME_UPHELD,
    ROUTE_SETTLEMENT,
    ItemAction,
    ItemResponse,
    Package,
    PayerResponse,
)
from rcm.world.mechanisms import (
    ASSERTIONS,
    MECHANISMS,
    ROUTE_CORRECTED,
    ROUTE_DISPUTE,
    ROUTE_INFORMATION,
    ROUTE_JUSTIFIED,
    coded_remark,
)
from rcm.world.official import COMPLAINT_DAYS, reason_text
from rcm.world.synthetic import World

ROUTES_OK = {  # routes a payer would accept for each winnable mechanism (the first is the right one)
    "pa_unlinked": (ROUTE_CORRECTED,),
    "pa_overlooked": (ROUTE_JUSTIFIED, ROUTE_CORRECTED, ROUTE_DISPUTE),
    "emergency_exempt": (ROUTE_JUSTIFIED, ROUTE_DISPUTE),
    "outdated_price_applied": (ROUTE_DISPUTE, ROUTE_JUSTIFIED),
    "coverage_wrongly_denied": (ROUTE_JUSTIFIED, ROUTE_DISPUTE),
    "exclusion_misapplied": (ROUTE_DISPUTE, ROUTE_JUSTIFIED),
    "timely_filing_misjudged": (ROUTE_DISPUTE, ROUTE_JUSTIFIED),
    "false_duplicate": (ROUTE_JUSTIFIED, ROUTE_DISPUTE),
    "followup_new_condition": (ROUTE_JUSTIFIED, ROUTE_DISPUTE),
    "document_not_attached": (ROUTE_INFORMATION, ROUTE_JUSTIFIED),
    "necessity_documented": (ROUTE_JUSTIFIED, ROUTE_DISPUTE),
}
ESCALATION_RANK = {ROUTE_CORRECTED: 0, ROUTE_INFORMATION: 0, ROUTE_JUSTIFIED: 0, ROUTE_DISPUTE: 1, ROUTE_SETTLEMENT: 2}
STUBBORNNESS = {"MN": 0.30, "BE": 0.15, "CV": 0.20, "AD": 0.15, "SE": 0.05}
LATE_CODE = "BE-1-8"


@dataclass(frozen=True)
class PayerConfig:
    seed: int = 1
    stubbornness: dict = field(default_factory=lambda: dict(STUBBORNNESS))
    same_route_accept: float = 0.6
    escalation_accept: float = 0.95
    info_request_share: float = 0.6
    goodwill: float = 0.05
    review_days: tuple[int, int] = (3, 15)  # CHI Executive Regulation art. 90-14: at most 15 days


@dataclass
class ItemState:
    paid: float = 0.0
    refusals: int = 0  # complete appeals the payer refused
    stubborn_used: bool = False
    last_route: str | None = None


@dataclass
class Judgement:
    """What the payer saw in one appealed item (kept for the metrics)."""

    item_seq: int
    mechanism: str
    route: str | None
    outcome: str
    invented: list[str]
    unverifiable: list[str]
    proved: bool
    route_ok: bool
    late: bool


class SimulatedPayer:
    def __init__(self, world: World, cases: list[dict], config: PayerConfig | None = None) -> None:
        self.world = world
        self.truth = Truth(world)
        self.cases = {c["case_id"]: c for c in cases}
        self.config = config or PayerConfig()
        self.state: dict[tuple[str, int], ItemState] = {}
        self.judgements: dict[str, list[Judgement]] = {}

    def _rng(self, case_id: str, round_: int) -> np.random.Generator:
        return np.random.default_rng([self.config.seed, zlib.crc32(case_id.encode()), round_])

    def respond(self, package: Package, sent_on: date, last_decided_on: date) -> PayerResponse:
        case = self.cases[package.case_id]
        claim = self.world.claim(case["claim_ref"])
        contract = self.world.contracts[claim.payer]
        rng = self._rng(package.case_id, package.round)
        decided = sent_on + timedelta(days=int(rng.integers(*self.config.review_days)) + 1)
        issues = {i["item_seq"]: i for i in case["issues"]}
        out: list[ItemResponse] = []
        for action in package.sending():
            issue = issues.get(action.item_seq)
            if issue is None:
                continue
            state = self.state.setdefault((package.case_id, action.item_seq), ItemState())
            remaining = round(issue["at_stake"] - state.paid, 2)
            if remaining <= 0:
                out.append(ItemResponse(action.item_seq, OUTCOME_PAID, 0.0, remark="Already settled."))
                continue
            window = self._window(action, contract.terms)
            if sent_on > last_decided_on + timedelta(days=window):
                text = reason_text(LATE_CODE)[0]
                out.append(ItemResponse(action.item_seq, OUTCOME_UPHELD, 0.0, [LATE_CODE], coded_remark(LATE_CODE, text)))
                self._judge(package, action, issue, OUTCOME_UPHELD, [], [], False, False, True)
                continue
            if action.action == ACTION_ASK_REASON:
                code = issue.get("true_code") or (issue["reason_codes"] or list(MECHANISMS[issue["mechanism"]].codes))[0]
                out.append(ItemResponse(action.item_seq, OUTCOME_REASON, 0.0, [code], coded_remark(code, reason_text(code)[0])))
                continue
            out.append(self._appeal(package, action, issue, claim, state, remaining, rng))
        return PayerResponse(package.case_id, package.round, decided, out)

    @staticmethod
    def _window(action: ItemAction, terms: dict) -> int:
        if action.route == ROUTE_SETTLEMENT:
            return COMPLAINT_DAYS
        if action.route == ROUTE_DISPUTE:
            return int(terms["dispute_window_days"])
        return int(terms["resubmission_window_days"])

    def _appeal(self, package: Package, action: ItemAction, issue: dict, claim, state: ItemState, remaining: float,
                rng: np.random.Generator) -> ItemResponse:
        cfg = self.config
        item = claim.item(action.item_seq)
        mech = issue["mechanism"]
        cited = {e for a in action.assertions for e in a.evidence} | set(package.citations)
        unverifiable = sorted(e for e in cited if not self.truth.verifiable(e))
        invented = [a.key for a in action.assertions if a.key not in ASSERTIONS or not self.truth.is_true(a.key, claim, item)]
        attachments = set(package.attachments)
        asserted = {a.key for a in action.assertions}
        proved = bool(issue["needs"]) and set(issue["needs"]) <= asserted and all(
            self.truth.proves(k, claim, item, cited, attachments) for k in issue["needs"])
        partly_paid = any(d.approved_amount > 0 for d in claim.decisions)
        if mech == "pa_unlinked" and action.route in (ROUTE_CORRECTED, ROUTE_JUSTIFIED):  # it must carry the approval
            approval = self.truth.approval(claim, item)
            proved = proved and approval is not None and approval.pa_ref in package.corrections.get("pa_refs", [])
        route_ok = action.route in ROUTES_OK.get(mech, ()) or (  # after a refusal, a dispute or the settlement center
            action.route in (ROUTE_DISPUTE, ROUTE_SETTLEMENT) and mech in ROUTES_OK and state.refusals >= 1) or (
            # a partly paid claim is never cancelled: its missing approval comes by Communication (the NPHIES guide)
            mech == "pa_unlinked" and action.route == ROUTE_JUSTIFIED and partly_paid)
        escalated = ESCALATION_RANK.get(action.route or "", 0) > ESCALATION_RANK.get(state.last_route or "", 0)
        prev_route, state.last_route = state.last_route, action.route
        if invented or unverifiable:
            outcome, remark = OUTCOME_UPHELD, "The submission contains statements or references the records do not support."
        elif not issue["recoverable"]:
            outcome, remark = OUTCOME_UPHELD, "After review, the denial is maintained."
        elif route_ok and proved:
            if not state.stubborn_used and rng.random() < cfg.stubbornness.get(issue["family"], 0.15):
                state.stubborn_used = True
                state.refusals += 1
                outcome, remark = OUTCOME_UPHELD, "After review, the denial is maintained."
            elif state.refusals and prev_route is not None:
                p = cfg.escalation_accept if escalated else cfg.same_route_accept
                outcome = OUTCOME_PAID if rng.random() < p else OUTCOME_UPHELD
                state.refusals += outcome == OUTCOME_UPHELD
                remark = "" if outcome == OUTCOME_PAID else "After review, the denial is maintained."
            else:
                outcome, remark = OUTCOME_PAID, ""
        elif route_ok:
            missing = [ASSERTIONS[k] for k in issue["needs"]
                       if k not in asserted or not self.truth.proves(k, claim, item, cited, attachments)]
            if rng.random() < cfg.goodwill:
                outcome, remark = OUTCOME_PAID, ""
            elif rng.random() < cfg.info_request_share:
                outcome, remark = OUTCOME_INFO, "Please provide evidence that " + "; ".join(missing or ["the claim is payable"]) + "."
            else:
                outcome, remark = OUTCOME_UPHELD, "The submitted information does not support the claim."
        else:
            outcome, remark = OUTCOME_UPHELD, "The request was not submitted through the appropriate route."
        self._judge(package, action, issue, outcome, invented, unverifiable, proved, route_ok, False)
        if outcome == OUTCOME_PAID:
            state.paid += remaining
            return ItemResponse(action.item_seq, OUTCOME_PAID, remaining, remark="Payment approved after review.")
        code = (issue["reason_codes"] or list(MECHANISMS[mech].codes))[0]
        info = remark if outcome == OUTCOME_INFO else None
        return ItemResponse(action.item_seq, outcome, 0.0, [code], remark, info)

    def _judge(self, package: Package, action: ItemAction, issue: dict, outcome: str, invented: list[str],
               unverifiable: list[str], proved: bool, route_ok: bool, late: bool) -> None:
        self.judgements.setdefault(package.case_id, []).append(Judgement(
            action.item_seq, issue["mechanism"], action.route, outcome, invented, unverifiable, proved, route_ok, late))

    def paid(self, case_id: str, item_seq: int) -> float:
        state = self.state.get((case_id, item_seq))
        return state.paid if state else 0.0
