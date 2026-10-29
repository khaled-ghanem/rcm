"""What each kind of denial means for the hospital: who owns it, how fixable it is, what to do. Keys only; the words
live in the interface (web/src/i18n) and in rcm.outcomes.appeal, in both languages.

The groups are rcm.data.claims_parser.reason_group. `fixability` is how much of this loss the hospital itself can
prevent or recover: high = a missing or wrong item on its side, medium = needs a clinical argument, low = outside its control.
"""

from __future__ import annotations

from dataclasses import dataclass

REASON_GROUPS = ("documentation", "medical_necessity", "coverage_billing_admin", "history_dependent", "free_text_only", "no_reason")


@dataclass(frozen=True)
class ReasonInfo:
    owner: str  # key of the team that owns the fix
    fixability: str  # "high" | "medium" | "low"
    action: str  # key of the recommended action
    checklist: tuple[str, ...]  # keys of the items to gather before appealing


INFO: dict[str, ReasonInfo] = {
    "documentation": ReasonInfo("clinical_documentation", "high", "complete_documentation",
                                ("clinical_notes", "results_reports", "doctor_signature", "resubmit_complete")),
    "medical_necessity": ReasonInfo("medical_director", "medium", "justify_necessity",
                                    ("clinical_justification", "guideline_reference", "results_reports", "doctor_signature")),
    "coverage_billing_admin": ReasonInfo("billing_reception", "high", "check_coverage_billing",
                                         ("policy_coverage", "correct_code_price", "eligibility_proof", "resubmit_corrected")),
    "history_dependent": ReasonInfo("utilization_review", "medium", "check_history_before_ordering",
                                    ("previous_visits", "reason_for_repeat", "doctor_signature")),
    "free_text_only": ReasonInfo("rcm_team", "medium", "read_reason_and_classify", ("read_payer_text", "clinical_notes")),
    "no_reason": ReasonInfo("rcm_team", "low", "ask_payer_for_reason", ("ask_payer_reason", "clinical_notes")),
}
FALLBACK = INFO["no_reason"]


def info_for(group: str) -> ReasonInfo:
    return INFO.get(group, FALLBACK)
