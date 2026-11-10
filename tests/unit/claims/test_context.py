from datetime import timedelta

import pytest

from rcm.claims.context import HistoryStats, build_context

pytestmark = pytest.mark.slow  # the module fixture builds the context of every claim in a world

# What the context must show for each mechanism of the answer key. Facts that come from the contract (prices,
# exclusions, required documents) are only knowable when the contract is on file.
ALWAYS = {
    "pa_unlinked": lambda c: c.pa_unlinked and bool(c.pa_available) and not c.pa_linked,
    "pa_expired": lambda c: c.pa_expired,
    "pa_absent": lambda c: not c.pa_linked and not c.pa_unlinked,
    "pa_quantity_exceeded": lambda c: c.pa_qty_short,
    "emergency_exempt": lambda c: c.emergency and c.pa_needed is False and not c.required_docs,
    "member_not_covered": lambda c: c.member_covered is False,
    "coverage_wrongly_denied": lambda c: c.member_covered is True,
    "late_submission": lambda c: c.days_left_to_file < 0,
    "timely_filing_misjudged": lambda c: c.days_left_to_file >= 0,
    "true_duplicate": lambda c: c.duplicate_same_day,
    "false_duplicate": lambda c: not c.duplicate_same_day,
    "followup_same_condition": lambda c: c.followup_within_window,
    "necessity_documented": lambda c: c.justified_in_record,
}
WITH_CONTRACT = {
    "price_above_contract": lambda c: c.price_ratio is not None and c.price_ratio > 1.005,
    "service_excluded": lambda c: c.excluded is True,
    "document_not_attached": lambda c: c.required_docs_missing > 0,
    "document_absent": lambda c: c.required_docs_missing > 0,
}


@pytest.fixture(scope="module")
def contexts(claims_world, claims_sessions):
    from rcm.recovery_agent.evaluation.harness import EVAL_TENANT
    from rcm.recovery_agent.tools import Toolbox

    tools = Toolbox(claims_sessions, EVAL_TENANT)
    history = HistoryStats(tools)
    out = {}
    for claim in claims_world.claims:
        for c in build_context(tools, tools.get_case(claim.claim_ref), history=history):
            out[(claim.claim_ref, c.seq)] = c
    return out


def test_every_mechanism_shows_in_the_context(contexts, issues):
    checked = {m: 0 for m in ALWAYS | WITH_CONTRACT}
    for key, (mechanism, knowledge) in issues.items():
        fact = ALWAYS.get(mechanism) or (WITH_CONTRACT.get(mechanism) if knowledge["contract_on_file"] else None)
        if fact is None:
            continue
        assert fact(contexts[key]), (mechanism, key, contexts[key])
        checked[mechanism] += 1
    assert sum(n > 0 for n in checked.values()) >= 14, checked


def test_unknown_contract_stays_unknown(contexts, issues):
    """No contract on file means "price unknown", never "price fine"."""
    blind = [contexts[k] for k, (_m, kn) in issues.items() if not kn["contract_on_file"]]
    assert blind and all(c.price_ratio is None and not c.price_known and c.excluded is None for c in blind)


def test_as_of_moves_the_filing_clock(tools, claims_world):
    case = tools.get_case(claims_world.claims[0].claim_ref)
    at_submission = build_context(tools, case)
    later = build_context(tools, case, as_of=case.submitted_on + timedelta(days=10))
    assert [c.days_left_to_file - 10 for c in at_submission] == [c.days_left_to_file for c in later]
    assert at_submission[0].days_since_service == (case.submitted_on - case.service_date).days


def test_history_rates_leave_the_claim_out(tools, claims_world):
    """A claim's own answer must not count in the history it is checked against (no leakage of the label)."""
    history = HistoryStats(tools)
    claim = next(c for c in claims_world.claims
                 if any(d.outcome != "approved" and any(x.startswith("MN") for x in d.reason_codes) for d in c.decisions))
    seq = next(d.item_seq for d in claim.decisions if any(x.startswith("MN") for x in d.reason_codes))
    code = claim.item(seq).service_code
    n, mn, _nc = history.counts[(claim.payer, code)]
    total, total_mn = history.payer_mn[claim.payer]
    own_mn = sum(1 for p, c, m, _ in history._own[claim.claim_ref] if p == claim.payer and c == code and m)
    rate, _ = history.rates(claim.payer, code, exclude=claim.claim_ref)
    own_n = sum(1 for p, c, _m, _x in history._own[claim.claim_ref] if p == claim.payer and c == code)
    own_total = sum(1 for p, _c, _m, _x in history._own[claim.claim_ref] if p == claim.payer)
    own_total_mn = sum(m for p, _c, m, _x in history._own[claim.claim_ref] if p == claim.payer)
    prior = (total_mn - own_total_mn) / (total - own_total)
    expected = (mn - own_mn + 20 * prior) / (n - own_n + 20)
    assert own_mn >= 1 and rate == pytest.approx(expected, abs=1e-4)
