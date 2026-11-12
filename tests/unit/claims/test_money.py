"""What a line claims from the payer: never the list price when the sheet says what comes off it."""

import pytest

from rcm.claims import money


def test_gross_less_the_discount_and_the_patient_share_is_what_the_payer_is_asked_for():
    got = money.resolve(gross=1000, discount=100, patient_share=180)
    assert (got.amount, got.basis, got.before_patient_share) == (720.0, money.GROSS_LESS, 900.0)
    only_discount = money.resolve(gross=1000, discount=100)
    assert (only_discount.amount, only_discount.basis) == (900.0, money.GROSS_LESS)


def test_a_gross_amount_alone_stays_and_says_it_may_hold_the_discount_and_the_share():
    got = money.resolve(gross=1000)
    assert (got.amount, got.basis) == (1000.0, money.GROSS) and got.basis in money.UNPROVEN
    plain = money.resolve(amount=1000, discount=100, patient_share=180)  # an "amount" of unknown make-up
    assert (plain.amount, plain.basis) == (1000.0, money.BILLED) and plain.basis in money.UNPROVEN


def test_the_patient_share_comes_off_a_net_amount_only_when_the_row_proves_the_net_still_holds_it():
    holds = money.resolve(gross=1000, discount=100, patient_share=180, net=900)
    assert (holds.amount, holds.basis, holds.before_patient_share) == (720.0, money.NET_LESS_PATIENT, 900.0)
    already_off = money.resolve(gross=1000, discount=100, patient_share=180, net=720)
    assert (already_off.amount, already_off.basis, already_off.before_patient_share) == (720.0, money.NET, 900.0)
    # no gross to check against, or sums that prove neither: the net stands (subtracting would claim too little)
    for kwargs in ({"net": 900, "patient_share": 180}, {"gross": 1000, "net": 850, "patient_share": 180}):
        unproven = money.resolve(**kwargs)
        assert (unproven.amount, unproven.basis) == (kwargs["net"], money.NET_UNPROVEN), kwargs
    # the sheet's one "amount" column is its gross when the sums say so
    assert money.resolve(amount=1000, discount=100, patient_share=180, net=900).basis == money.NET_LESS_PATIENT
    assert money.resolve(net=900).basis == money.NET and money.resolve(net=900, patient_share=0).amount == 900.0


def test_a_payer_share_column_and_the_payers_own_figures_come_first():
    assert money.resolve(gross=1000, net=900, patient_share=180, payer_share=720).basis == money.PAYER_SHARE
    both = money.resolve(gross=1000, discount=100, patient_share=180, approved=400, denied=320)
    assert (both.amount, both.basis, both.approved) == (720.0, money.PAYER_FIGURES, 400.0)
    nothing_rejected = money.resolve(gross=1000, approved=720, denied=0)  # paid in full: the gap is not a denial
    assert (nothing_rejected.amount, nothing_rejected.approved) == (720.0, 720.0)


def test_a_rejected_amount_gives_the_approved_one_when_the_sheet_has_only_that():
    partial = money.resolve(gross=1000, discount=100, patient_share=180, denied=300)
    assert (partial.amount, partial.approved) == (720.0, 420.0)
    only = money.resolve(denied=300)  # a sheet of rejected amounts only
    assert (only.amount, only.basis, only.approved) == (300.0, money.PAYER_FIGURES, 0.0)
    # a rejected amount that counts the patient's share is above the payer's share: nothing was approved
    whole = money.resolve(gross=1000, discount=100, patient_share=180, denied=900)
    assert (whole.amount, whole.approved) == (720.0, 0.0)


@pytest.mark.parametrize(("kwargs", "message"), [
    ({"gross": 100, "discount": 80, "patient_share": 50}, "more than the amount"),
    ({"gross": 1000, "approved": 800, "denied": 300}, "add up to more than the billed amount"),
    ({"gross": 1000, "denied": 1500}, "rejected amount is more than the billed amount"),
    ({"gross": 1000, "discount": -5}, "discount is negative"),
])
def test_amounts_that_cannot_all_be_true_are_refused(kwargs, message):
    with pytest.raises(money.MoneyError, match=message):
        money.resolve(**kwargs)


def test_a_row_with_no_amount_claims_nothing_and_cents_are_rounded():
    assert money.resolve() == money.Claimed(None, None, None, None)
    assert money.resolve(gross=100.005, discount=0.004).amount == 100.0


def test_which_amounts_leave_out_the_patient_share():
    assert money.payer_only(money.PAYER_SHARE, None) and money.payer_only(money.PAYER_FIGURES, None)
    assert money.payer_only(money.GROSS_LESS, 180) and money.payer_only(money.NET_LESS_PATIENT, 180)
    assert not money.payer_only(money.GROSS_LESS, None)  # only the discount came off: the share is still inside
    assert not money.payer_only(money.NET_UNPROVEN, 180) and not money.payer_only(money.BILLED, 180)
    assert not money.payer_only(None, None)
