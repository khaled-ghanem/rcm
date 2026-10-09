"""All user-facing explanation strings. Add a translation by providing a module with the same names."""

HEADLINES = {
    "green": "No problem expected.",
    "yellow": "This line may be questioned by the payer.",
    "red": "A rule says this line is very likely to be rejected.",
    "grey": "No estimate is available for this line.",
}
FAMILY_SENTENCES = {
    "MN": "The payer may question the clinical need for this service.",
    "SE": "Supporting documentation may be missing.",
    "CV": "Coverage or limits may not allow this service.",
    "BE": "Billing or price details may not match the contract.",
    "AD": "This looks like a duplicate or an administrative issue.",
}
NEXT_STEPS = {
    "MN": "Document the clinical indication for this service.",
    "SE": "Attach or document the supporting information the payer usually asks for.",
    "CV": "Check the policy limits and coverage for this service.",
    "BE": "Check the price and quantity against the contract.",
    "AD": "Check whether this line is repeated in the request.",
}
GENERIC_NEXT_STEP = "Review this line before sending."
LOW_CONFIDENCE_CAVEAT = "Clinical details were missing, so this estimate is less reliable."
SHADOW_MESSAGE = "Shadow mode: advice is hidden."
FOOTER = "Advisory only. The payer makes the decision."
PROBABILITY_BULLET = "Estimated chance of a cut: {pct}%."
FACTOR_BULLET = "{label} {direction}."
DIRECTION_TEXT = {"up": "raises the risk", "down": "lowers the risk"}
