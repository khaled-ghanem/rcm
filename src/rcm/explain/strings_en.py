"""All user-facing explanation strings. Add a translation by providing a module with the same names."""

from rcm.features.spec import TEXT_COMPONENTS, TOP_ICD_SLOTS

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
OFFICIAL_REASON_SENTENCE = "The payer may reject this with reason {code}: {name}."
INTERNAL_HEADLINE = "A hospital internal account, not an insurance claim."
INTERNAL_BULLET = "This payer is a hospital internal account (expenses, charity or direct accounts). The model was not trained on these accounts and gives no estimate."
INTERNAL_RATE_BULLET = "Historically {pct}% of this payer's lines were approved."
INTERNAL_LOW_STEP = "Approval for this payer has been lower than usual: check the line before sending."
CODE_SENTENCES = {
    "MN-1-1": "The payer may say this service is not clinically justified under its clinical practice guideline without an additional supporting diagnosis.",
    "MN-1-2": "The payer may question this service because of a palliative or hospice care status.",
    "AD-2-4": "The payer may treat this as a duplicate of the same service on the same date.",
    "CV-3-2": "The payer may say this service is appropriate but too frequent.",
    "CV-1-8": "The payer may say the annual limit or sub-limit has been exceeded.",
    "CV-4-8": "The payer may say this refill is too soon after the previous one.",
    "CV-1-9": "The payer may treat this consultation as within the 14-day follow-up period of an earlier visit.",
}
NEXT_STEPS = {
    "MN": "Document the clinical indication for this service.",
    "SE": "Attach or document the supporting information the payer usually asks for.",
    "CV": "Check the policy limits and coverage for this service.",
    "BE": "Check the price and quantity against the contract.",
    "AD": "Check whether this line is repeated in the request.",
}
NOT_ASSESSED_HEADLINE = "Not assessed: the model has not seen this payer or service."
NOT_ASSESSED_BULLET = "A score would be a guess, so none is shown."
NOT_ASSESSED_STEP = "Pick the payer and service from the list, or map the name to a known one, then score again."
BORDERLINE_HEADLINE = "Borderline: close to the review threshold."
BORDERLINE_BULLET = "This line sits close to the review threshold, so a small change (for example the amount) can move it either way."
BORDERLINE_STEP = "Review this line if time allows."
GENERIC_NEXT_STEP = "Review this line before sending."
LOW_CONFIDENCE_CAVEAT = "Clinical details were missing, so this estimate is less reliable."
HISTORY_CAVEAT = "Some rejections depend on the patient's earlier visits or spend (a repeat visit within 14 days, a refill too soon, an annual limit, too frequent). This estimate cannot see that history, so check it before sending."
SHADOW_MESSAGE = "Shadow mode: advice is hidden."
FOOTER = "Advisory only. The payer makes the decision."
PROBABILITY_BULLET = "Estimated chance of a cut: {pct}%."
FACTOR_BULLET = "{label} {direction}."
DIRECTION_TEXT = {"up": "raises the risk", "down": "lowers the risk"}

CATEGORY_NEXT_STEPS = {
    "investigations": "Document the clinical reason (symptoms or condition) for this test.",
    "pharmacy": "Check that the quantity and duration match the documented need and the policy limits.",
    "other procedures": "Make sure the reason is documented and any required pre-approval is attached.",
}
FACTOR_DETAIL_BULLET = "{label} ({detail}) {direction}."
YES = "yes"
NO = "no"
MISSING = "missing"
CURRENCY = "SAR"
PRESENT = "present"

FEATURE_LABELS: dict[str, str] = {
    "payer": "Insurance company", "payer_type": "Type of payer", "department": "Department",
    "service_category": "Service category", "service_key": "The requested service",
    "grade_class": "Policy class", "grade_key": "Policy class and co-pay terms", "request_suffix": "Request type",
    "request_qty": "Requested quantity", "request_amount": "Requested amount", "unit_price": "Price per unit",
    "copay_pct": "Co-payment percentage", "cap_sar": "Policy cap", "request_hour": "Hour of request",
    "request_weekday": "Day of the week", "visit_to_request_hours": "Time from visit to request",
    "is_pharmacy": "Pharmacy item", "is_staff_policy": "Staff policy", "copay_known": "Co-payment known",
    "cap_known": "Policy cap known", "icd_category": "Diagnosis group", "icd_block": "Diagnosis chapter",
    "age": "Patient age", "n_icd": "Number of diagnoses documented", "chief_len": "Length of documented complaint",
    "icd_present": "Diagnosis documented", "text_present": "Complaint documented", "age_present": "Age documented",
    "n_lines_in_request": "Number of lines in the request",
    "n_distinct_services_in_request": "Number of distinct services in the request",
    "request_total_amount": "Total amount of the request", "share_of_request_amount": "Share of the request amount",
    "line_position": "Position of the line in the request", "dup_position": "Repeated service in the request",
    "dup_service_in_request": "Service appears more than once in the request",
    "price_ratio_service": "Price compared with the usual price",
    "price_ratio_payer_service": "Price compared with the usual price for this payer",
    "te_service": "Historical cut rate for this service",
    "te_payer_service": "Historical cut rate for this service with this payer",
    "te_icd_service": "Historical cut rate for this service with this diagnosis",
    "te_payer": "Historical cut rate for this payer", "n_service": "How often this service was seen",
    "n_payer_service": "How often this service was seen with this payer",
    "n_icd_service": "How often this service was seen with this diagnosis",
}

FEATURE_LABELS.update({
    "te_icd_any_min": "Lowest historical cut rate among the documented diagnoses for this service",
    "te_icd_any_mean": "Average historical cut rate of the documented diagnoses for this service",
    **{f"text_svd_{i:02d}": "The wording of the documented complaint" for i in range(1, TEXT_COMPONENTS + 1)},
    **{f"icd_top_{i:02d}": "A frequent diagnosis group is documented" for i in range(1, TOP_ICD_SLOTS + 1)},
})

# ---- data notes (names the model has not seen, implausible values) ----------------------------
DATA_NOTE_TEXT = {
    "mapped_payer": "The payer name \"{value}\" was matched to the known payer \"{target}\".",
    "mapped_department": "The department name \"{value}\" was matched to the known department \"{target}\".",
    "mapped_service": "The service \"{value}\" was matched to the known service \"{target}\".",
    "unseen_payer": "The payer name \"{value}\" was not seen in the training data, so the score is less reliable.",
    "unseen_department": "The department name \"{value}\" was not seen in the training data, so the score is less reliable.",
    "unseen_service": "The service \"{value}\" was not seen in the training data, so the score is less reliable.",
    "implausible_unit_price": "The unit price is far above what is usual for this service. Please check for a data-entry error.",
    "implausible_qty": "The quantity is far above what is usual for this service. Please check for a data-entry error.",
    "implausible_amount": "The requested amount is above the maximum expected for one service line. Please check for a data-entry error.",
}
DID_YOU_MEAN = "Did you mean: {options}?"
OPTION_SEPARATOR = "; "

# The result workbook: sheet names, the columns this tool adds, and the words in them. Same keys in every language.
WORKBOOK = {
    "sheets": {"results": "RCM results", "summary": "Summary", "unmapped": "Unmapped names"},
    "summary_columns": {"light": "light", "lines": "lines"},
    "unmapped_columns": {"Field": "Field", "Name in the file": "Name in the file", "Lines": "Lines", "Did you mean": "Did you mean"},
    "columns": {
        "RCM_Light": "RCM_Light", "RCM_Borderline": "RCM_Borderline", "RCM_P_Cut": "RCM_P_Cut", "RCM_P_Reject": "RCM_P_Reject",
        "RCM_Model": "RCM_Model", "RCM_Confidence": "RCM_Confidence", "RCM_Reason_Family": "RCM_Reason_Family",
        "RCM_Reason_Code": "RCM_Reason_Code", "RCM_Rules": "RCM_Rules", "RCM_Advice": "RCM_Advice", "RCM_Data_Notes": "RCM_Data_Notes",
    },
    "light": {"GREEN": "GREEN", "YELLOW": "YELLOW", "RED": "RED", "NOT ASSESSED": "NOT ASSESSED"},
    "yes": "yes",
    "model": {"full": "full", "no_clinical": "no_clinical"},
    "confidence": {"high": "high", "medium": "medium", "low": "low"},
    "light_summary": {"green": "green", "yellow": "yellow", "red": "red", "grey": "grey"},
}

# The correction worklist (rcm/batch/worklist.py): the title of an issue the model raised, by its cause.
WORKLIST_TITLES = {
    "no_diagnosis": "No diagnosis on the request",
    "no_complaint": "No complaint documented on the request",
    "price": "The price is far from the usual price for this service",
    "amount": "The amount is high for this service",
    "duplicate": "The same service is repeated in the request",
    "outlier": "A value is far above what this service usually has",
    "family_MN": "The payer may question the medical necessity",
    "family_SE": "The payer may ask for supporting documents",
    "family_CV": "The payer may question the coverage",
    "family_BE": "The payer may question the billing",
    "family_AD": "The payer may give an administrative reason",
    "review": "A cut is likely: review the request before sending",
}
WORKLIST_FIX = {
    "outlier": "Check the quantity and the price for a data-entry error.",
    "review": "Review the request against the payer's usual answers before sending.",
}
