"""The claim scrubber: what to fix before a claim goes, item by item, from its context.

Each problem names the NPHIES reason it would draw, how serious it is (`high`: the payer will deny it; `medium`: it
raises the risk; `info`: money left on the table), and the fix in plain words (English and Arabic). The scrubber never
guesses: an unknown fact (no contract on file, no threshold) raises nothing.
"""

from __future__ import annotations

from dataclasses import dataclass

from rcm.claims.context import ItemContext
from rcm.codes import dental
from rcm.localize.glossary import document_name

HIGH, MEDIUM, INFO = "high", "medium", "info"
VALIDATION = "NPHIES-VALIDATION"  # rejected by NPHIES itself, before any payer reads the claim
CODING = "CODING"  # an internal coding check, not a payer reason
MN_ALERT_RATE = 0.2
SOON_DAYS = 5
# the dental charting checks (rcm.codes.dental): the fix in English and Arabic, filled with the finding's values
DENTAL_TEXT = {
    dental.BAD_TOOTH: (
        "{value} is not an FDI tooth number (permanent teeth 11 to 48, primary teeth 51 to 85): correct the tooth "
        "before sending.",
        "{value} ليس رقم سن في نظام FDI (الأسنان الدائمة من 11 إلى 48 واللبنية من 51 إلى 85): صحّح رقم السن قبل الإرسال."),
    dental.BAD_SURFACE: (
        "{value} is not a tooth surface (M mesial, O occlusal, D distal, B buccal, L lingual, I incisal): correct "
        "the surfaces before sending.",
        "{value} ليس رمز سطح سن (M أنسي، O إطباقي، D وحشي، B شدقي، L لساني، I قاطع): صحّح الأسطح قبل الإرسال."),
    dental.FRONT_OCCLUSAL: (
        "Tooth {tooth} is a front tooth: it has an incisal edge (I), not an occlusal surface (O). Check the tooth "
        "number or the surface.",
        "السن {tooth} سن أمامي: له حافة قاطعة (I) وليس له سطح إطباقي (O). راجع رقم السن أو السطح."),
    dental.BACK_INCISAL: (
        "Tooth {tooth} is a back tooth: it has an occlusal surface (O), not an incisal edge (I). Check the tooth "
        "number or the surface.",
        "السن {tooth} سن خلفي: له سطح إطباقي (O) وليس له حافة قاطعة (I). راجع رقم السن أو السطح."),
    dental.EXTRA_SURFACES: (
        "{billed:g} additional surface(s) are billed, but the record lists {recorded} surface(s) on tooth {tooth}: "
        "the first goes with the one-surface code, so at most {allowed} more can be billed.",
        "عدد الأسطح الإضافية المفوترة {billed:g}، لكن السجل يذكر {recorded} سطحًا للسن {tooth}: السطح الأول يُفوتر برمز "
        "السطح الواحد، فلا يُفوتر أكثر من {allowed} سطحًا إضافيًا."),
}


@dataclass
class Problem:
    seq: int
    code: str  # the NPHIES reason this would draw
    severity: str
    text: str
    text_ar: str


def scrub(items: list[ItemContext]) -> list[Problem]:
    return [p for c in items for p in _problems(c)]


def _problems(c: ItemContext) -> list[Problem]:
    out: list[Problem] = []

    def add(code: str, severity: str, en: str, ar: str) -> None:
        out.append(Problem(c.seq, code, severity, en, ar))

    if c.pa_unlinked:
        refs = ", ".join(c.pa_available) or "the approval number"
        refs_ar = "، ".join(c.pa_available) or "رقم الموافقة"
        add("BE-1-4", HIGH, f"An approval covers this service but the claim does not reference it: add {refs}.",
            f"توجد موافقة تغطي هذه الخدمة لكن المطالبة لا تشير إليها: أضف {refs_ar}.")
    elif c.pa_expired:
        add("AD-2-6", HIGH, "The approval for this service had expired on the service date.",
            "انتهت صلاحية الموافقة على هذه الخدمة قبل تاريخ تقديمها.")
    elif c.pa_needed and not c.pa_linked:
        add("BE-1-4", HIGH, "This service needs an approval and none is on file: obtain it or check the payer portal.",
            "تتطلب هذه الخدمة موافقة مسبقة ولا توجد موافقة مسجلة: احصل عليها أو تحقق من بوابة شركة التأمين.")
    if c.pa_qty_short:
        add("BE-1-5", MEDIUM, "More is billed than the approval allows: bill the approved quantity or extend the approval.",
            "الكمية المفوترة أكبر من الكمية الموافق عليها: فوتر الكمية الموافق عليها أو اطلب تمديد الموافقة.")
    if c.price_ratio is not None and c.price_ratio > 1.005:
        add("BE-1-3", HIGH, f"Billed {100 * (c.price_ratio - 1):.0f}% above the contract price: bill the contract price.",
            f"السعر المفوتر أعلى من سعر العقد بنسبة {100 * (c.price_ratio - 1):.0f}%: فوتر بسعر العقد.")
    elif c.price_ratio is not None and c.price_ratio < 0.995:
        add("BE-1-3", INFO, f"Billed {100 * (1 - c.price_ratio):.0f}% below the contract price: the difference is not claimed.",
            f"السعر المفوتر أقل من سعر العقد بنسبة {100 * (1 - c.price_ratio):.0f}%: الفرق لا يُطالب به.")
    if c.price_changed and c.price_ratio is not None and abs(c.price_ratio - 1) <= 0.005:
        add("BE-1-3", INFO, "This price changed under a contract amendment: check the payment against the new price.",
            "تغير هذا السعر بموجب تعديل العقد: راجع المبلغ المصروف مقابل السعر الجديد.")
    if c.days_left_to_file < 0:
        add("AD-2-5", HIGH, "The filing window has passed.", "انتهت مدة رفع المطالبة.")
    elif c.days_left_to_file <= SOON_DAYS:
        add("AD-2-5", MEDIUM, f"Submit within {c.days_left_to_file} day(s): the filing window is closing.",
            f"ارفع المطالبة خلال {c.days_left_to_file} يوم: مدة الرفع على وشك الانتهاء.")
    if c.member_covered is False:
        add("CV-2-1", HIGH, "The member's coverage was not in force on the service date.",
            "لم تكن تغطية المستفيد سارية في تاريخ الخدمة.")
    if c.excluded:
        add("CV-1-4", HIGH, "The contract excludes this service.", "العقد يستثني هذه الخدمة.")
    if c.duplicate_same_day:
        add("AD-2-4", HIGH, "The same service on the same day was already claimed and paid.",
            "سبق رفع الخدمة نفسها في اليوم نفسه وصرفها.")
    if c.followup_within_window:
        add("CV-1-9", MEDIUM, "A paid consultation was within the free follow-up period: claim it only for a new "
            "condition, and document it.", "سبقت استشارة مدفوعة ضمن فترة المتابعة المجانية: لا تُفوتر إلا لحالة جديدة مع توثيقها.")
    if c.required_docs_missing:
        missing = c.missing_docs or c.required_docs
        add("SE-1-6", MEDIUM, f"Attach the documents the contract requires: {', '.join(document_name(d) for d in missing)}.",
            f"أرفق المستندات التي يتطلبها العقد: {'، '.join(document_name(d, 'ar') for d in missing)}.")
    if c.sbs_status == "not_active":
        use = ", ".join(c.sbs_suggestions[:3])
        add(VALIDATION, HIGH, f"SBS code {c.sbs_code} is not active in SBS V3 (required for services from 1 January 2026): "
            "NPHIES rejects the claim. Use an active code" + (f", for example {use}." if use else "."),
            f"رمز SBS {c.sbs_code} غير فعال في الإصدار الثالث (المطلوب للخدمات من 1 يناير 2026): ترفض منصة نفيس المطالبة. "
            "استخدم رمزًا فعالًا" + (f"، مثل {use}." if use else "."))
    elif c.sbs_status == "bad_format":
        add(VALIDATION, HIGH, f"{c.sbs_code} is not an SBS code (the format is NNNNN-NN-NN).",
            f"{c.sbs_code} ليس رمز SBS (الصيغة NNNNN-NN-NN).")
    if c.sbs_best:
        add(CODING, MEDIUM, f"The service name reads as SBS {c.sbs_best}, not {c.sbs_code}: check the coding.",
            f"اسم الخدمة يطابق رمز SBS {c.sbs_best} وليس {c.sbs_code}: راجع الترميز.")
    for finding in c.dental:
        en, ar = DENTAL_TEXT[finding["kind"]]
        add(CODING, MEDIUM, en.format(**finding), ar.format(**finding))
    if c.mn_rate is not None and c.mn_rate >= MN_ALERT_RATE and not c.justified_in_attachments:
        if c.justified_in_record:
            add("MN-1-1", MEDIUM, "The record documents why this service was needed: attach that note.",
                "يوثق الملف الطبي مبرر هذه الخدمة: أرفق ذلك التقرير.")
        else:
            add("MN-1-1", MEDIUM, f"This payer cuts {100 * c.mn_rate:.0f}% of this service for medical necessity and "
                "nothing attached documents the indication.",
                f"تخفض شركة التأمين {100 * c.mn_rate:.0f}% من هذه الخدمة لعدم المبرر الطبي ولا يوثق المرفق المبرر.")
    return out
