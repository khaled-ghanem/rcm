"""The amount a claim line asks the payer for, from whatever money columns a hospital's sheet carries.

A denial is measured against what was claimed from the payer, never against the list price: nobody owes the
contractual discount, and the patient's share (deductible or co-payment) is the patient's. A rejections sheet may
carry any of: the gross (list) amount, the discount, the patient's share, a net amount, the payer's share, the
approved amount and the rejected amount. `resolve` takes the claimed amount from the strongest figures the row has
and names which it used (`basis`), so a line whose base could not be narrowed says so instead of looking exact.

Order of trust:

1. `payer_figures`: approved + rejected, the payer's own arithmetic on the line;
2. `payer_share`: a column that is the payer's share;
3. a net amount. The patient's share is taken off it only when the row proves the net still includes it
   (net = gross - discount: `net_less_patient_share`). When the row proves it does not (net = gross - discount -
   patient share: `net`) or proves nothing (`net_unproven`), the net stands: subtracting on a guess would claim less
   than is owed;
4. `gross_less_deductions`: a gross amount less the discount and the patient's share (gross includes both);
5. `billed`: one amount of unknown make-up (the sheet's "amount"): nothing is subtracted;
6. `gross`: a gross amount with no discount or patient share beside it: nothing can be subtracted, and the denied
   money may include both.

Pure functions; the column mapper (rcm.claims.mapping) and the loader (rcm.claims.ingest) both call them.
"""

from __future__ import annotations

from dataclasses import dataclass

TOLERANCE = 0.011  # SAR: two amounts this close are the same amount (rounding to halalas)
PAYER_FIGURES, PAYER_SHARE, NET, NET_LESS_PATIENT, NET_UNPROVEN, GROSS_LESS, BILLED, GROSS = (
    "payer_figures", "payer_share", "net", "net_less_patient_share", "net_unproven", "gross_less_deductions",
    "billed", "gross")
BASES = (PAYER_FIGURES, PAYER_SHARE, NET, NET_LESS_PATIENT, NET_UNPROVEN, GROSS_LESS, BILLED, GROSS)
# bases whose amount may still hold the discount or the patient's share (shown as such, never as exact)
UNPROVEN = (NET_UNPROVEN, BILLED, GROSS)
# the sheet's money columns beyond `amount` and `unit_price`, and what is kept on the item when given
COLUMNS = ("gross_amount", "discount", "patient_share", "net_amount", "payer_share", "denied_amount")
KEPT = ("gross_amount", "discount", "patient_share", "amount_basis")


class MoneyError(ValueError):
    """The row's amounts contradict each other (the message says how)."""


@dataclass(frozen=True)
class Claimed:
    amount: float | None  # what the line asks the payer for; None when the row has no amount at all
    basis: str | None
    approved: float | None  # the approved amount: the sheet's own, or claimed less rejected when it gave only that
    before_patient_share: float | None  # the amount after the discount and before the patient's share, when known


def payer_only(basis: str | None, patient_share: float | None) -> bool:
    """True when the claimed amount is known to leave out the patient's share. Such an amount compares with what the
    payer pays (NPHIES `benefit`), not with the `eligible` amount, which still holds that share."""
    if basis in (PAYER_FIGURES, PAYER_SHARE):
        return True
    return basis in (NET, NET_LESS_PATIENT, GROSS_LESS) and (patient_share or 0.0) > TOLERANCE


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= TOLERANCE


def _claimed(amount: float | None, gross: float | None, discount: float | None, patient_share: float | None,
             net: float | None, payer_share: float | None) -> tuple[float | None, str | None, float | None]:
    """(claimed, basis, amount before the patient's share) from the billed side of the row alone."""
    cut, own = discount or 0.0, patient_share or 0.0
    if payer_share is not None:
        return payer_share, PAYER_SHARE, payer_share + own if patient_share is not None else None
    if net is not None:
        if own <= TOLERANCE:
            return net, NET, net
        listed = gross if gross is not None else amount  # the sheet's one "amount" may be its gross: the sums say
        if listed is not None and _same(net, listed - cut):
            return net - own, NET_LESS_PATIENT, net
        if listed is not None and _same(net, listed - cut - own):
            return net, NET, net + own
        return net, NET_UNPROVEN, None
    if gross is not None:
        if discount is None and patient_share is None:
            return gross, GROSS, None
        return gross - cut - own, GROSS_LESS, gross - cut
    if amount is not None:
        return amount, BILLED, None
    return None, None, None


def resolve(amount: float | None = None, gross: float | None = None, discount: float | None = None,
            patient_share: float | None = None, net: float | None = None, payer_share: float | None = None,
            approved: float | None = None, denied: float | None = None) -> Claimed:
    """What the line claims from the payer and on what basis. Raises `MoneyError` when the amounts cannot all be
    true (a negative value, deductions above the amount, approved plus rejected above everything billed)."""
    given = {"amount": amount, "gross amount": gross, "discount": discount, "patient share": patient_share,
             "net amount": net, "payer share": payer_share, "approved amount": approved, "rejected amount": denied}
    negative = next((name for name, value in given.items() if value is not None and value < -TOLERANCE), None)
    if negative is not None:
        raise MoneyError(f"the {negative} is negative")
    claimed, basis, before = _claimed(amount, gross, discount, patient_share, net, payer_share)
    if claimed is not None and claimed < -TOLERANCE:
        raise MoneyError("the discount and the patient share are more than the amount")
    # the largest figure billed on the row: what the payer approved and rejected cannot add up to more (a sheet that
    # repeats a claim's totals on each of its lines is caught here)
    ceiling = max((v for v in (amount, gross, net, payer_share) if v is not None), default=None)
    if denied is not None and approved is not None:
        if ceiling is not None and approved + denied > ceiling + TOLERANCE:
            raise MoneyError("the approved and rejected amounts add up to more than the billed amount")
        claimed, basis = approved + denied, PAYER_FIGURES
        before = claimed + (patient_share or 0.0) if patient_share is not None else None
    elif denied is not None:
        if claimed is None:  # a sheet of rejected amounts only: the line was claimed and refused for that much
            claimed, basis, approved = denied, PAYER_FIGURES, 0.0
        elif ceiling is not None and denied > ceiling + TOLERANCE:
            raise MoneyError("the rejected amount is more than the billed amount")
        else:  # a rejected amount above the payer's share (it may count the patient's share): nothing was approved
            approved = max(0.0, claimed - denied)
    if claimed is None:
        return Claimed(None, None, approved, None)
    return Claimed(round(max(0.0, claimed), 2), basis, None if approved is None else round(approved, 2),
                   None if before is None else round(max(0.0, before), 2))
