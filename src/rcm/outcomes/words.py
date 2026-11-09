"""Every word the outcome sections show that comes from the system rather than from the file, in both languages.

One place, so the Arabic interface can be checked for stray English in a single test. Keys are the ones in
rcm.outcomes.reasons.
"""

from __future__ import annotations

from typing import Any

WORDS: dict[str, dict[str, Any]] = {  # per language: word tables, plus the currency name
    "en": {
        "reason_group": {
            "documentation": "Missing documentation", "medical_necessity": "Medical necessity",
            "coverage_billing_admin": "Coverage, billing and admin", "history_dependent": "Depends on earlier visits",
            "free_text_only": "Free-text reason only", "no_reason": "No reason given",
        },
        "owner": {
            "clinical_documentation": "Doctors and clinical documentation", "medical_director": "Medical director",
            "billing_reception": "Billing and reception", "utilization_review": "Utilization review", "rcm_team": "RCM team",
        },
        "fixability": {"high": "Mostly preventable", "medium": "Needs a clinical argument", "low": "Outside the hospital's control"},
        "action": {
            "complete_documentation": "Make the missing clinical documentation a required step before submission",
            "justify_necessity": "Add the clinical justification and guideline reference to these orders",
            "check_coverage_billing": "Check coverage, code and price at the front desk before the service",
            "check_history_before_ordering": "Show the doctor the member's earlier visits when ordering",
            "read_reason_and_classify": "Read the payers' texts and map them to standard reasons",
            "ask_payer_for_reason": "Ask the payer to state the reason for every denial",
        },
        "checklist": {
            "clinical_notes": "Clinical notes of the visit", "results_reports": "Test and imaging results or reports",
            "doctor_signature": "Doctor's signature and stamp", "resubmit_complete": "Resubmit the claim with the missing items attached",
            "clinical_justification": "Written clinical justification for the service",
            "guideline_reference": "Clinical guideline or protocol that supports it",
            "policy_coverage": "The policy's coverage terms for this service", "correct_code_price": "Correct service code and contracted price",
            "eligibility_proof": "Proof of member eligibility on the service date", "resubmit_corrected": "Resubmit the corrected claim",
            "previous_visits": "Dates and findings of the earlier visits", "reason_for_repeat": "Why the service had to be repeated",
            "read_payer_text": "Read the payer's text and decide what it asks for", "ask_payer_reason": "Ask the payer for the written reason",
        },
        "outcome": {"rejected": "Rejected", "approved_partial": "Partially approved", "mixed": "Rejected and partial"},
        "currency": "SAR",
    },
    "ar": {
        "reason_group": {
            "documentation": "نقص في التوثيق", "medical_necessity": "الضرورة الطبية",
            "coverage_billing_admin": "التغطية والفوترة والإدارة", "history_dependent": "يعتمد على الزيارات السابقة",
            "free_text_only": "سبب نصي فقط", "no_reason": "بدون سبب",
        },
        "owner": {
            "clinical_documentation": "الأطباء والتوثيق الطبي", "medical_director": "المدير الطبي",
            "billing_reception": "الفوترة والاستقبال", "utilization_review": "مراجعة الاستخدام", "rcm_team": "فريق إدارة الإيرادات",
        },
        "fixability": {"high": "يمكن تفاديه غالباً", "medium": "يحتاج مبرراً طبياً", "low": "خارج سيطرة المستشفى"},
        "action": {
            "complete_documentation": "اجعل استكمال التوثيق الطبي خطوة إلزامية قبل الإرسال",
            "justify_necessity": "أضف المبرر الطبي والمرجع الإرشادي لهذه الطلبات",
            "check_coverage_billing": "تحقق من التغطية والكود والسعر في الاستقبال قبل تقديم الخدمة",
            "check_history_before_ordering": "اعرض للطبيب زيارات المريض السابقة عند طلب الخدمة",
            "read_reason_and_classify": "اقرأ نصوص شركات التأمين وصنّفها إلى أسباب قياسية",
            "ask_payer_for_reason": "اطلب من شركة التأمين ذكر سبب كل رفض",
        },
        "checklist": {
            "clinical_notes": "الملاحظات الطبية للزيارة", "results_reports": "نتائج أو تقارير الفحوصات والأشعة",
            "doctor_signature": "توقيع الطبيب وختمه", "resubmit_complete": "أعد إرسال المطالبة مع المرفقات الناقصة",
            "clinical_justification": "مبرر طبي مكتوب للخدمة", "guideline_reference": "الدليل الإرشادي أو البروتوكول الذي يدعمها",
            "policy_coverage": "شروط التغطية في الوثيقة لهذه الخدمة", "correct_code_price": "كود الخدمة الصحيح والسعر المتعاقد عليه",
            "eligibility_proof": "إثبات استحقاق المريض في تاريخ الخدمة", "resubmit_corrected": "أعد إرسال المطالبة بعد التصحيح",
            "previous_visits": "تواريخ ونتائج الزيارات السابقة", "reason_for_repeat": "سبب الحاجة إلى تكرار الخدمة",
            "read_payer_text": "اقرأ نص شركة التأمين وحدد المطلوب", "ask_payer_reason": "اطلب من شركة التأمين السبب كتابةً",
        },
        "outcome": {"rejected": "مرفوض", "approved_partial": "موافقة جزئية", "mixed": "رفض وموافقة جزئية"},
        "currency": "ريال",
    },
}


def label(lang: str, category: str, key: str) -> str:
    table = WORDS.get(lang, WORDS["en"])[category]
    return table.get(key, WORDS["en"][category].get(key, key))
