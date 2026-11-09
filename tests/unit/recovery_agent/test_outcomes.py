"""Learned chances: a Wilson lower bound, and nothing until enough answers came back."""

from rcm.recovery_agent import outcomes


def test_the_chance_learned_is_cautious_and_needs_enough_answers():
    assert outcomes._wilson_low(0, 0) == 0.0
    assert 0.6 < outcomes._wilson_low(18, 20) < 0.9  # 90% paid of 20: below 0.9, never above the raw share
    assert outcomes._wilson_low(2, 2) < 0.4  # two lucky answers are not a sure thing
    assert outcomes.MIN_ANSWERED == 10
