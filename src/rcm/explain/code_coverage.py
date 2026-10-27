"""For every official NPHIES adjudication-reason code: how this system can (or cannot yet) deal with it.

Kinds
- covered:    a rule in the engine checks it from the uploaded file today.
- model:      no deterministic rule is possible; the learned reason model estimates it from line features.
- reference:  a rule is possible from columns already in the file plus a static reference table (age/gender
              limits, specialty rules, formulary, registry) that someone has to supply once.
- needs_data: a rule is possible only if the upload (or a payer feed) carries data it does not carry today.
- history:    depends on the member's earlier claims; a line-level model cannot see it.
- payer_side: decided by the payer from facts the provider does not hold (fraud review, recoveries, disclosure);
              not preventable by a pre-submission check.
"""

from __future__ import annotations

from rcm.explain.nphies import known_codes

KINDS = ("covered", "model", "reference", "needs_data", "history", "payer_side")

# code -> (kind, what is needed / which rule handles it)
COVERAGE: dict[str, tuple[str, str]] = {
    "AD-1-1": ("reference", "diagnosis list per provider type"),
    "AD-1-2": ("reference", "doctor specialty column + diagnosis list per specialty"),
    "AD-1-3": ("reference", "encounter type column + diagnosis list per encounter type"),
    "AD-1-4": ("reference", "accepted diagnoses per service (payer/clinical policy)"),
    "AD-1-5": ("reference", "services allowed per provider type"),
    "AD-1-6": ("reference", "doctor specialty column + services allowed per specialty"),
    "AD-1-7": ("reference", "encounter type column + services allowed per encounter type"),
    "AD-1-8": ("needs_data", "doctor registration number and its validity dates"),
    "AD-1-9": ("needs_data", "member number and the payer's member record"),
    "AD-2-1": ("needs_data", "date of birth (the file has age only)"),
    "AD-2-2": ("needs_data", "date of death from the member record"),
    "AD-2-3": ("needs_data", "policy start date"),
    "AD-2-4": ("covered", "AD-DUP-SERVICE-IN-REQUEST and AD-REPEAT-SAME-DAY (same file; real PatientID makes it exact)"),
    "AD-2-5": ("needs_data", "submission date and the payer's filing window"),
    "AD-2-6": ("needs_data", "authorization number with its validity dates"),
    "AD-3-1": ("reference", "admission flag + list of services exempt from authorization"),
    "AD-3-2": ("reference", "bundling table (which codes must be billed together)"),
    "AD-3-3": ("reference", "room-and-board bundle list"),
    "AD-3-4": ("needs_data", "DRG grouper inputs (inpatient only)"),
    "AD-3-5": ("reference", "age column (in file) + diagnosis age limits table"),
    "AD-3-6": ("reference", "gender column + diagnosis gender table"),
    "AD-3-7": ("reference", "age column (in file) + service age limits table"),
    "AD-3-8": ("reference", "gender column + service gender table"),
    "BE-1-1": ("needs_data", "co-pay collected amount per line"),
    "BE-1-10": ("payer_side", "fraud review is the payer's investigation"),
    "BE-1-2": ("payer_side", "payer audit finds the service was not performed"),
    "BE-1-3": ("needs_data", "the contract terms per payer"),
    "BE-1-4": ("needs_data", "authorization number + payer list of services that need it"),
    "BE-1-5": ("needs_data", "authorization number with approved service, quantity and amount"),
    "BE-1-6": ("needs_data", "contract price list (amount vs quantity x price)"),
    "BE-1-7": ("needs_data", "billing regime per payer contract"),
    "BE-1-8": ("needs_data", "appeal dates and the payer's appeal rules"),
    "BE-1-9": ("payer_side", "payer recovers a payment already made"),
    "CV-1-1": ("needs_data", "payer network list per provider"),
    "CV-1-10": ("needs_data", "work-injury flag on the claim"),
    "CV-1-2": ("needs_data", "provider eligibility list per service"),
    "CV-1-3": ("model", "learned from rejected diagnoses per payer; exact check needs the plan exclusion list"),
    "CV-1-4": ("model", "learned from rejected services per payer; exact check needs the plan exclusion list"),
    "CV-1-5": ("needs_data", "urgency indicator and the payer's urgency criteria"),
    "CV-1-6": ("payer_side", "payer decides from the member's medical history"),
    "CV-1-7": ("payer_side", "payer decides from the member's disclosed history"),
    "CV-1-8": ("history", "annual limit per plan + the member's earlier usage"),
    "CV-1-9": ("history", "the member's earlier visit within 14 days (real PatientID across files)"),
    "CV-2-1": ("needs_data", "member number and an eligibility check"),
    "CV-3-1": ("history", "benefit maximum per plan + the member's earlier usage"),
    "CV-3-2": ("history", "the member's earlier use of the same service (real PatientID across files)"),
    "CV-3-3": ("history", "the member's lifetime usage"),
    "CV-3-4": ("history", "the member's usage under the policy"),
    "CV-3-5": ("needs_data", "SAR threshold per policy + the member's earlier spend"),
    "CV-4-1": ("reference", "dose per medication; needs dose and strength columns"),
    "CV-4-10": ("reference", "Saudi FDA registered devices/medications list"),
    "CV-4-2": ("reference", "duration limits per medication; needs duration"),
    "CV-4-3": ("needs_data", "prescription quantity vs authorization quantity"),
    "CV-4-4": ("needs_data", "prescription date"),
    "CV-4-5": ("reference", "payer formulary list"),
    "CV-4-6": ("reference", "milk-product coverage criteria"),
    "CV-4-7": ("reference", "device-to-service compatibility table"),
    "CV-4-8": ("history", "the member's previous refill date"),
    "CV-4-9": ("reference", "bundling table (which service includes which)"),
    "MN-1-1": ("model", "learned; a supervised text model on diagnosis and complaint is planned (decision 3-C)"),
    "MN-1-2": ("needs_data", "the member's hospice/palliative enrolment from the payer: on real data (742 lines) the diagnosis "
              "Z51.5 was never present, so the rule MN-PALLIATIVE-CARE cannot see it from the line"),
    "SE-1-1": ("needs_data", "vital-signs fields"),
    "SE-1-10": ("needs_data", "patient occupation field"),
    "SE-1-2": ("needs_data", "history-of-present-illness text"),
    "SE-1-3": ("model", "the model reads diagnosis/complaint presence; rule SE-NO-CLINICAL-DOCUMENTATION is disabled "
              "(precision 0.34, and 0.23 on the lines the model does not already alert)"),
    "SE-1-4": ("needs_data", "physical examination text"),
    "SE-1-5": ("needs_data", "past medical history text"),
    "SE-1-6": ("needs_data", "investigation results"),
    "SE-1-7": ("covered", "AD-MISSING-FIELD and AD-ICD-FORMAT-INVALID (partial: diagnosis present and well formed)"),
    "SE-1-8": ("needs_data", "treatment plan text"),
    "SE-1-9": ("covered", "BE-INVALID-QUANTITY (partial: zero or negative quantity)"),
}


def kind_of(code: str) -> str:
    return COVERAGE[code][0]


def uncovered_codes() -> frozenset[str]:
    """Official codes with no entry here. Must stay empty so that every code has a documented answer."""
    return known_codes() - set(COVERAGE)
