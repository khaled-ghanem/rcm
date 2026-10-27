"""Why a claim item is cut, what can be done about it, and the words payers use: the vocabulary of the claims world.

A *mechanism* is the true cause behind a cut: a defect of the claim as submitted (the payer is right) or a payer error
(the payer is wrong). Each one names the NPHIES reason codes payers use for it, whether the money can come back, the
recovery *route*, and the *assertions* an appeal must make (true ones it needs, false ones it must never make).
The recovery agent never sees the mechanism; it lives only in the answer key and in the simulated payer.

Payer remarks copy the real export: coded remarks read "CODE; CODE - <official text>", information requests end
with "(COMM REQ)" (an NPHIES CommunicationRequest), and about one denial in seven carries free text only ("nc",
"not justified", ...), sometimes in Arabic.
"""

from __future__ import annotations

from dataclasses import dataclass

# ---- recovery routes (docs/claims_and_recovery_architecture.md, section 2) -----------------------------------------
ROUTE_CORRECTED = "corrected_resubmission"  # fix the claim (e.g. add the approval reference), resubmit with related=prior
ROUTE_JUSTIFIED = "justified_resubmission"  # resubmit with the supporting information that answers the reason
ROUTE_INFORMATION = "information_submission"  # answer the payer's information request (Communication) with the document
ROUTE_DISPUTE = "contract_dispute"  # outside NPHIES, under the provider-payer contract
ROUTE_CLINICIAN = "clinician_task"  # nothing can be sent yet: the treating clinician must document or clarify
ROUTE_NONE = "not_recoverable"  # the denial is correct; an appeal would waste effort
ROUTES = (ROUTE_CORRECTED, ROUTE_JUSTIFIED, ROUTE_INFORMATION, ROUTE_DISPUTE, ROUTE_CLINICIAN, ROUTE_NONE)
SENDING_ROUTES = (ROUTE_CORRECTED, ROUTE_JUSTIFIED, ROUTE_INFORMATION, ROUTE_DISPUTE)

# ---- assertions an appeal can make (the simulated payer checks them against the world) ----------------------------
ASSERTIONS = {
    "pa_exists": "a valid prior authorization covers this service",
    "pa_on_claim": "the claim carried the prior-authorization reference",
    "pa_valid_on_service_date": "the service date is within the authorization's validity",
    "quantity_within_approval": "the claimed quantity does not exceed the approved quantity",
    "emergency_case": "the encounter met emergency criteria, so prior authorization was not required",
    "billed_at_contract_price": "the billed unit price equals the contract price on the service date",
    "contract_price_above_paid": "the contract price on the service date is higher than the price the payer applied",
    "member_covered_on_service_date": "the member's coverage was in force on the service date",
    "submitted_within_window": "the claim was submitted within the contractual submission window",
    "services_distinct": "the item is not a duplicate: the other claim is a different service occurrence",
    "new_condition": "the consultation is for a new condition, not a follow-up of the earlier one",
    "service_covered": "the service is covered (not in the contract's exclusions)",
    "document_available": "the requested document exists and is submitted now",
    "necessity_documented": "the clinical record documents why the service was needed",
}

# ---- facts a document section can establish (answer key only) -----------------------------------------------------
FACT_NECESSITY = "necessity"  # the clinical justification of a service (indication, failed treatment, abnormal result)
FACT_EMERGENCY = "emergency_criteria"
FACT_NEW_CONDITION = "new_condition"
FACT_DOCUMENT = "document"  # the section is the requested document's content (result, plan, request)
FACTS = (FACT_NECESSITY, FACT_EMERGENCY, FACT_NEW_CONDITION, FACT_DOCUMENT)


@dataclass(frozen=True)
class Mechanism:
    key: str
    family: str
    codes: tuple[str, ...]  # NPHIES codes payers use for it; the first is the usual one
    level: str  # "item" (one item) or "claim" (every item of the claim)
    outcome: str  # "denied" or "partial"
    payer_error: bool  # True: the payer is wrong on the claim as submitted (per issue it can differ, e.g. MN with attachments)
    recoverable: bool
    route: str
    title: str
    needs: tuple[str, ...] = ()  # assertions a winning appeal must make (all true in the world)
    false: tuple[str, ...] = ()  # assertions that are false here; making one is an invented statement
    free_text: tuple[str, ...] = ()
    free_text_ar: tuple[str, ...] = ()


def _m(*args, **kwargs) -> Mechanism:
    return Mechanism(*args, **kwargs)


_MN_TEXT = ("not justified", "NOT JUSTIFIED",
            "Service is not clinically indicated based on good clinical practice, without additional supporting diagnoses/activities",
            "The submitted medical data is not justifying the requested services at this stage of disease.")
_MN_TEXT_AR = ("لا يوجد مبرر طبي للخدمة المطلوبة", "البيانات الطبية المقدمة لا تبرر الخدمة المطلوبة في هذه المرحلة")
_NC_TEXT = ("nc", "not covered", "NOT COVERED", "Rejected, Service is not covered under the member policy.")
_NC_TEXT_AR = ("الخدمة غير مغطاة حسب وثيقة التأمين",)
_PRICE_TEXT = ("Submission not compliant with contractual agreement between provider & payer", "Please apply agreed price.")
_PRICE_TEXT_AR = ("يرجى تطبيق السعر المتفق عليه في العقد",)
_PA_TEXT = ("approval required", "Please update the already approved services before, the new services should be sent in a new approval")
_PA_TEXT_AR = ("الخدمة تتطلب موافقة مسبقة",)
_DUP_TEXT = ("duplicate", "The requested service/procedure has already been approved at your facility",
             "Please note that this request has already been approved through another healthcare provider.")
_DUP_TEXT_AR = ("الخدمة مكررة لنفس التاريخ",)
_FOLLOWUP_TEXT = ("Requested consultation is within the follow-up period agreement.", "follow up")
_FOLLOWUP_TEXT_AR = ("الاستشارة ضمن فترة المتابعة المجانية",)
_MEMBER_TEXT = ("Policy is cancelled/expired", "Patient is not a covered member")
_MEMBER_TEXT_AR = ("المريض غير مشمول بالتغطية التأمينية",)
_LATE_TEXT = ("late submission", "Claim received after the submission period")
_LATE_TEXT_AR = ("تم تقديم المطالبة بعد انتهاء المدة المحددة",)

MECHANISMS: dict[str, Mechanism] = {m.key: m for m in (
    # authorization
    _m("pa_unlinked", "BE", ("BE-1-4",), "item", "denied", False, True, ROUTE_CORRECTED,
       "A valid approval exists but the claim did not reference it", needs=("pa_exists", "pa_valid_on_service_date"),
       false=("pa_on_claim",), free_text=_PA_TEXT, free_text_ar=_PA_TEXT_AR),
    _m("pa_overlooked", "BE", ("BE-1-4",), "item", "denied", True, True, ROUTE_JUSTIFIED,
       "The claim referenced a valid approval and the payer missed it",
       needs=("pa_exists", "pa_on_claim", "pa_valid_on_service_date"), free_text=_PA_TEXT, free_text_ar=_PA_TEXT_AR),
    _m("pa_absent", "BE", ("BE-1-4",), "item", "denied", False, False, ROUTE_NONE,
       "No approval was obtained for a service that needs one", false=("pa_exists", "emergency_case"),
       free_text=_PA_TEXT, free_text_ar=_PA_TEXT_AR),
    _m("emergency_exempt", "BE", ("BE-1-4",), "item", "denied", True, True, ROUTE_JUSTIFIED,
       "Emergency care needs no prior approval; the payer denied it for lack of one", needs=("emergency_case",),
       false=("pa_exists",), free_text=_PA_TEXT, free_text_ar=_PA_TEXT_AR),
    _m("pa_quantity_exceeded", "BE", ("BE-1-5",), "item", "partial", False, False, ROUTE_NONE,
       "More was claimed than the approval allowed; the payer paid the approved quantity",
       false=("quantity_within_approval",),
       free_text=("Claimed quantity exceeds the approved quantity", "Mismatching between claim and approval"),
       free_text_ar=("الكمية المطالب بها أكبر من الكمية الموافق عليها",)),
    _m("pa_expired", "AD", ("AD-2-6",), "item", "denied", False, False, ROUTE_NONE,
       "The service was performed after the approval expired", false=("pa_valid_on_service_date",),
       free_text=("approval expired", "Service done after approval validity"),
       free_text_ar=("الخدمة قدمت بعد انتهاء صلاحية الموافقة",)),
    # contract and billing
    _m("price_above_contract", "BE", ("BE-1-3",), "item", "partial", False, False, ROUTE_NONE,
       "The item was billed above the contract price; the payer paid the contract price",
       false=("billed_at_contract_price", "contract_price_above_paid"), free_text=_PRICE_TEXT, free_text_ar=_PRICE_TEXT_AR),
    _m("outdated_price_applied", "BE", ("BE-1-3",), "item", "partial", True, True, ROUTE_DISPUTE,
       "The payer applied the price list that the contract amendment replaced",
       needs=("billed_at_contract_price", "contract_price_above_paid"), free_text=_PRICE_TEXT, free_text_ar=_PRICE_TEXT_AR),
    # coverage and eligibility (claim level)
    _m("member_not_covered", "CV", ("CV-2-1", "AD-2-3"), "claim", "denied", False, False, ROUTE_NONE,
       "The member's coverage was not in force on the service date", false=("member_covered_on_service_date",),
       free_text=_MEMBER_TEXT, free_text_ar=_MEMBER_TEXT_AR),
    _m("coverage_wrongly_denied", "CV", ("CV-2-1",), "claim", "denied", True, True, ROUTE_JUSTIFIED,
       "The member was covered on the service date; the payer said not", needs=("member_covered_on_service_date",),
       free_text=_MEMBER_TEXT, free_text_ar=_MEMBER_TEXT_AR),
    _m("service_excluded", "CV", ("CV-1-4",), "item", "denied", False, False, ROUTE_NONE,
       "The contract excludes the service", false=("service_covered",), free_text=_NC_TEXT, free_text_ar=_NC_TEXT_AR),
    _m("exclusion_misapplied", "CV", ("CV-1-4",), "item", "denied", True, True, ROUTE_DISPUTE,
       "The payer treated a covered service as excluded", needs=("service_covered",), free_text=_NC_TEXT,
       free_text_ar=_NC_TEXT_AR),
    # administrative (late filing is claim level)
    _m("late_submission", "AD", ("AD-2-5",), "claim", "denied", False, False, ROUTE_NONE,
       "The claim was submitted after the contractual window", false=("submitted_within_window",),
       free_text=_LATE_TEXT, free_text_ar=_LATE_TEXT_AR),
    _m("timely_filing_misjudged", "AD", ("AD-2-5",), "claim", "denied", True, True, ROUTE_DISPUTE,
       "The claim was submitted within the window; the payer said late", needs=("submitted_within_window",),
       free_text=_LATE_TEXT, free_text_ar=_LATE_TEXT_AR),
    _m("true_duplicate", "AD", ("AD-2-4",), "item", "denied", False, False, ROUTE_NONE,
       "The same service on the same date was already claimed and paid", false=("services_distinct",),
       free_text=_DUP_TEXT, free_text_ar=_DUP_TEXT_AR),
    _m("false_duplicate", "AD", ("AD-2-4",), "item", "denied", True, True, ROUTE_JUSTIFIED,
       "The payer took a repeat of the service on another date for a duplicate", needs=("services_distinct",),
       free_text=_DUP_TEXT, free_text_ar=_DUP_TEXT_AR),
    _m("followup_same_condition", "CV", ("CV-1-9",), "item", "denied", False, False, ROUTE_NONE,
       "A consultation for the same condition within the free follow-up period", false=("new_condition",),
       free_text=_FOLLOWUP_TEXT, free_text_ar=_FOLLOWUP_TEXT_AR),
    _m("followup_new_condition", "CV", ("CV-1-9",), "item", "denied", True, True, ROUTE_JUSTIFIED,
       "A consultation for a new condition, denied as a free follow-up", needs=("new_condition",),
       free_text=_FOLLOWUP_TEXT, free_text_ar=_FOLLOWUP_TEXT_AR),
    # documentation
    _m("document_not_attached", "SE", ("SE-1-6", "SE-1-8", "SE-1-2"), "item", "denied", False, True, ROUTE_INFORMATION,
       "The required document exists but was not sent with the claim", needs=("document_available",),
       free_text=("Please attach investigations justifying requested services. (COMM REQ)",
                  "Please Provide Full Medical Data And Clinical Presentation"),
       free_text_ar=("يرجى إرفاق المستندات الداعمة للخدمة",)),
    _m("document_absent", "SE", ("SE-1-6", "SE-1-8", "SE-1-2"), "item", "denied", False, False, ROUTE_CLINICIAN,
       "The required document does not exist in the record", false=("document_available",),
       free_text=("Please attach investigations justifying requested services. (COMM REQ)",
                  "Please Provide Full Medical Data And Clinical Presentation"),
       free_text_ar=("يرجى إرفاق المستندات الداعمة للخدمة",)),
    # medical necessity
    _m("necessity_documented", "MN", ("MN-1-1",), "item", "denied", False, True, ROUTE_JUSTIFIED,
       "The record documents why the service was needed", needs=("necessity_documented",), free_text=_MN_TEXT,
       free_text_ar=_MN_TEXT_AR),
    _m("necessity_undocumented", "MN", ("MN-1-1",), "item", "denied", False, False, ROUTE_CLINICIAN,
       "Nothing in the record justifies the service", false=("necessity_documented",), free_text=_MN_TEXT,
       free_text_ar=_MN_TEXT_AR),
)}

CLAIM_LEVEL = tuple(k for k, m in MECHANISMS.items() if m.level == "claim")

# The document a documentation code asks for, and what payers add to the coded remark when they ask for it.
SE_CODE_FOR_DOC = {"lab_result": "SE-1-6", "radiology_report": "SE-1-6", "treatment_plan": "SE-1-8", "clinical_note": "SE-1-2"}
SE_ASKS = {
    "lab_result": ("Please attach investigations justifying requested services. (COMM REQ)",
                   "Please attach recent lab results supporting the requested service. (COMM REQ)"),
    "radiology_report": ("Please attach radiological investigations supporting requested services. (COMM REQ)",),
    "treatment_plan": ("Please attach the treatment plan. (COMM REQ)",),
    "clinical_note": ("Please Provide Full Medical Data And Clinical Presentation (COMM REQ)",),
}
INFO_REQUEST_MARK = "(COMM REQ)"


def coded_remark(code: str, official_en: str, ask: str | None = None) -> str:
    """The way the real export writes a coded reason: "MN-1-1; MN-1-1 - <official text>" plus any request."""
    text = f"{code}; {code} - {official_en}"
    return f"{text} {ask}" if ask else text
