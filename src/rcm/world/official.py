"""Regulation text every tenant shares: NPHIES reason codes (official wording), the CHI Executive Regulation articles
that govern approvals, claims, rejections and disputes, NPHIES rules for resubmission and information requests, and the
national prior-authorization framework.

`official` sections are published text copied as is: the 71 NPHIES adjudication reason codes
(rcm/explain/data/nphies_reasons.json) and the CHI Executive Regulation articles (`text_ar` verbatim from the CHI PDF,
document CCHI-01-BL-06-1/1; `text` is our English translation of it). `curated` sections are our own short statements of
a published rule, each with its source link; each states one rule and nothing else. The prior-authorization framework is
the client's summary of the CHI categories (no public link yet), so it is curated and says so.

`PA_CATEGORIES` is the same framework as data, used by the synthetic world to decide which services need approval
(and later by the national rule pack that flags requests that do not need one).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

from rcm.db.world_models import ORIGIN_CURATED, ORIGIN_OFFICIAL
from rcm.explain.nphies import known_codes, reason_name

SOURCE_REASONS = "NPHIES-REASONS"
SOURCE_IG = "NPHIES-IG"
SOURCE_PA = "CHI-PA"
SOURCE_EXEC = "CHI-EXEC"
IG = "https://portal.nphies.sa/ig/"
EXEC_URL = ("https://www.chi.gov.sa/business/healthcare-providers/DocLib/%D8%A7%D9%84%D9%84%D8%A7%D8%A6%D8%AD%D8%A9%20"
            "%D8%A7%D9%84%D8%AA%D9%86%D9%81%D9%8A%D8%B0%D9%8A%D8%A9%20%D9%84%D9%86%D8%B8%D8%A7%D9%85%20%D8%A7%D9%84%D8%B6"
            "%D9%85%D8%A7%D9%86%20%D8%A7%D9%84%D8%B5%D8%AD%D9%8A%20%D8%A7%D9%84%D8%AA%D8%B9%D8%A7%D9%88%D9%86%D9%8A%2006"
            "%202023%D9%85.pdf")
FILING_DAYS = 30  # CHI-EXEC 90-7 and 97: claims within 30 days of the service, unless the insurer accepted a delay
RESPONSE_DAYS = 15  # CHI-EXEC 90-13: the provider answers rejections with supporting documents within 15 days
PAYER_REVIEW_DAYS = 15  # CHI-EXEC 90-14: the insurer reviews the documents and pays within 15 days
COMPLAINT_DAYS = 90  # CHI-EXEC 124: a complaint to the CHI General Secretariat within 90 days of the dispute


@dataclass(frozen=True)
class PaCategory:
    """A service group that needs prior authorization. Patterns run on the cleaned (upper-case) service name."""

    key: str
    title: str
    title_ar: str
    pattern: str
    service_categories: tuple[str, ...] = ()  # only these cleaned service categories, when set
    departments: str | None = None  # regex on the cleaned department, when set
    min_quantity: float = 0.0


PA_CATEGORIES: tuple[PaCategory, ...] = (
    PaCategory("advanced_imaging", "Advanced imaging (MRI, CT, PET)", "الأشعة المتقدمة (الرنين المغناطيسي والمقطعية والبوزيتروني)",
               r"\bMRI\b|MAGNETIC RESONANCE|\bCT\b|COMPUTED TOMOGRAPHY|\bPET\b"),
    PaCategory("endoscopy_biopsy", "Endoscopy, cardiac catheterization and biopsy", "المناظير والقسطرة القلبية والخزعات",
               r"ENDOSCOP|COLONOSCOP|GASTROSCOP|BRONCHOSCOP|\bEGD\b|BIOPSY|CARDIAC CATH|CORONARY ANGIO|ANGIOGRA"),
    PaCategory("genetic_sendout", "Genetic and send-out laboratory tests", "الفحوصات الجينية والفحوصات المرسلة لمختبرات خارجية",
               r"GENETIC|KARYOTYP|MOLECULAR|MUTATION|\bGENE\b|SEND ?OUT", service_categories=("INVESTIGATIONS",)),
    PaCategory("dental_major", "Root canal treatment, crowns and dental surgery", "علاج العصب والتيجان وجراحات الأسنان",
               r"ROOT CANAL|PULPECTOMY|CROWN|IMPLANT|SURGICAL EXTRACTION|IMPACTED"),
    PaCategory("physiotherapy", "Physiotherapy from the second session", "العلاج الطبيعي من الجلسة الثانية",
               r"PHYSIO|PHYSICAL THERAPY", min_quantity=2),
    PaCategory("chronic_medication", "Chronic medication for more than one month (two packs or more)",
               "الأدوية المزمنة لأكثر من شهر (عبوتان أو أكثر)", r".", service_categories=("PHARMACY",),
               departments=r"ENDOCR|INTERNAL MEDICINE|CARDIO|PSYCH|NEURO|RHEUMA|NEPHRO|FAMILY", min_quantity=2),
    PaCategory("biologics_oncology", "Biologics, oncology medicines and hormones", "الأدوية الحيوية وأدوية الأورام والهرمونات",
               r"MAB\b|MAB\s|CEPT\b|INTERFERON|SOMATROPIN|GROWTH HORMONE|FILGRASTIM|EPOETIN|ERYTHROPOIETIN",
               service_categories=("PHARMACY",)),
    PaCategory("medical_equipment", "Durable medical equipment", "الأجهزة والمعدات الطبية المعمرة",
               r"WHEEL ?CHAIR|BRACE|CPAP|BIPAP|CRUTCH|WALKER|GLUCOMETER|ORTHOSIS|PROSTHE"),
)
PA_CATEGORY_BY_KEY = {c.key: c for c in PA_CATEGORIES}
_COMPILED = tuple((c, re.compile(c.pattern), re.compile(c.departments) if c.departments else None) for c in PA_CATEGORIES)


def pa_category(service_name: str, service_category: str = "", department: str = "", quantity: float = 1.0) -> str | None:
    """The first prior-authorization category a service line falls in, or None."""
    name, category, dept = (str(v or "").upper() for v in (service_name, service_category, department))
    for cat, pattern, dept_pattern in _COMPILED:
        if cat.service_categories and category not in cat.service_categories:
            continue
        if dept_pattern is not None and not dept_pattern.search(dept):
            continue
        if quantity < cat.min_quantity:
            continue
        if pattern.search(name):
            return cat.key
    return None


def pa_categories(names: pd.Series, categories: pd.Series, departments: pd.Series, quantities: pd.Series) -> pd.Series:
    """`pa_category` for whole columns at once (the first matching category per row, else None)."""
    names, categories, departments = (s.fillna("").astype(str).str.upper() for s in (names, categories, departments))
    out = pd.Series(None, index=names.index, dtype=object)
    for cat, pattern, dept_pattern in _COMPILED:
        hit = names.str.contains(pattern.pattern, regex=True) & (quantities >= cat.min_quantity) & out.isna()
        if cat.service_categories:
            hit &= categories.isin(cat.service_categories)
        if dept_pattern is not None:
            hit &= departments.str.contains(dept_pattern.pattern, regex=True)
        out[hit] = cat.key
    return out.astype(object).where(out.notna(), None)


def _reason_sections() -> list[dict]:
    return [{"source": SOURCE_REASONS, "ref": code, "title": f"{code} {reason_name(code, 'en')}",
             "text": reason_name(code, "en"), "text_ar": reason_name(code, "ar"), "url": None, "origin": ORIGIN_OFFICIAL}
            for code in sorted(known_codes())]


_IG_SECTIONS = (
    ("resubmission", "Resubmission of an adjudicated claim",
     "A resubmission is a new claim that references the original claim's identifier with the relationship 'prior'. It "
     "must include all services of the original claim, including those already approved, together with any additional "
     "supporting information that justifies medical necessity; the payer re-evaluates the whole set.",
     "إعادة التقديم مطالبة جديدة تشير إلى معرّف المطالبة الأصلية بعلاقة 'prior'، ويجب أن تشمل جميع خدمات المطالبة الأصلية "
     "بما فيها الخدمات الموافق عليها، مع أي معلومات داعمة إضافية تبرر الضرورة الطبية، ويعيد الدافع تقييم المطالبة كاملة.",
     "usecase-claims.html"),
    ("information-request", "Payer request for additional information",
     "A payer may ask for additional information with a CommunicationRequest, inside a claim response whose outcome is "
     "queued or partial, or on its own. The provider answers with a Communication that carries the requested "
     "information, such as radiology reports, laboratory results or prescriptions.",
     "يجوز للدافع طلب معلومات إضافية عبر طلب تواصل (CommunicationRequest) ضمن رد المطالبة عندما تكون نتيجتها قيد الانتظار أو "
     "جزئية، أو بشكل مستقل، ويرد مقدم الخدمة برسالة تواصل (Communication) تحمل المعلومات المطلوبة مثل تقارير الأشعة أو نتائج "
     "المختبر أو الوصفات الطبية.",
     "usecase-information-request.html"),
    ("information-submission", "Provider submission of additional information",
     "A provider submits additional information for a claim with a Communication. After reviewing it the payer may issue "
     "a new claim response, which states the reason for the reissue.",
     "يقدم مقدم الخدمة المعلومات الإضافية للمطالبة عبر رسالة تواصل (Communication)، وبعد مراجعتها يجوز للدافع إصدار رد جديد "
     "على المطالبة يذكر سبب إعادة الإصدار.",
     "usecase-information-submission.html"),
    ("cancel-resubmit", "Changing a submitted claim",
     "A submitted claim cannot be changed. To change its content the provider first cancels it and then submits a new "
     "claim.",
     "لا يمكن تعديل مطالبة بعد تقديمها؛ ولتغيير محتواها يلغيها مقدم الخدمة أولاً ثم يقدم مطالبة جديدة.",
     "usecase-claims.html"),
    ("item-adjudication", "Item-level adjudication",
     "Adjudication is returned for the claim and for each item (approved, partially approved or denied), with reason "
     "codes from the categories AD, BE, CV, MN and SE. Each item carries an invoice number.",
     "تصدر نتيجة التقييم للمطالبة ولكل بند فيها (موافقة أو موافقة جزئية أو رفض) مع رموز أسباب من الفئات AD وBE وCV وMN وSE، "
     "ويحمل كل بند رقم فاتورة.",
     "usecase-claims.html"),
    ("batch", "Claim batches",
     "A batch holds at most 200 claims for one payer, and each claim in it is adjudicated on its own.",
     "تضم الدفعة 200 مطالبة على الأكثر لدافع واحد، وتُقيَّم كل مطالبة فيها بشكل مستقل.",
     "usecase-claim-batch.html"),
    ("disputes", "Disputes outside NPHIES",
     "The NPHIES use cases include no appeal or reconsideration transaction. A disagreement that a resubmission or an "
     "information submission does not settle is raised with the payer under the provider-payer contract.",
     "لا تتضمن حالات الاستخدام في منصة نفيس معاملة للاعتراض أو إعادة النظر؛ ويُرفع الخلاف الذي لا تحسمه إعادة التقديم أو تقديم "
     "المعلومات إلى الدافع وفق العقد بين مقدم الخدمة والدافع.",
     "usecases.html"),
)

_PA_SECTIONS = (
    ("categories", "Services that need prior authorization",
     "Prior authorization is needed for: " + "; ".join(c.title[0].lower() + c.title[1:] for c in PA_CATEGORIES) + "; and inpatient "
     "admissions and day cases.",
     "تتطلب الموافقة المسبقة الخدمات التالية: " + "؛ ".join(c.title_ar for c in PA_CATEGORIES) + "؛ والتنويم وحالات "
     "اليوم الواحد."),
    ("monetary-threshold", "Monetary threshold",
     "A payer may require prior authorization through NPHIES for an outpatient encounter above a monetary threshold, "
     "typically SAR 300 to 500 depending on the payer.",
     "يجوز للدافع اشتراط الموافقة المسبقة عبر نفيس للزيارة الخارجية التي تتجاوز حداً مالياً يتراوح عادة بين 300 و500 ريال "
     "حسب الدافع."),
    ("emergency", "Emergency care",
     "Emergency cases do not need prior authorization. The provider notifies the payer within 24 hours.",
     "لا تحتاج الحالات الطارئة إلى موافقة مسبقة، ويُبلغ مقدم الخدمة الدافع خلال 24 ساعة."),
    ("routine-consultations", "Routine consultations",
     "Routine consultations below the payer's threshold do not need prior authorization.",
     "لا تحتاج الاستشارات الروتينية التي تقل عن الحد المالي للدافع إلى موافقة مسبقة."),
)


# CHI Executive Regulation of the Cooperative Health Insurance Law (CCHI-01-BL-06-1/1). Arabic verbatim (page in the PDF).
_EXEC_SECTIONS = (
    ("def-emergency", "Definition: emergency case", 4,
     "Emergency case: urgent medical treatment that the beneficiary's medical condition requires following an event, an "
     "incident or an urgent health condition that calls for rapid medical intervention.",
     "الحالة الطارئة: العلاج الطبي الطارىء الذي تقتضيه الحالة الطبية للمستفيد إثر وقوع حدث، أو عارض أو حالة صحية طارئة "
     "تستدعي التدخل الطبي السريع."),
    ("def-claim", "Definition: claim", 4,
     "Claim: a request to the insurer or its representative, from a provider, the insured or the policyholder, to recover "
     "the cost of health services covered by the policy, accompanied by the supporting financial and medical documents.",
     "المطالبة: طلب مقدم إلى شركة التأمين أو من يمثلها من مقدم خدمة أو المؤمن له أو من حامل الوثيقة، بغرض استعاضة قيمة "
     "نفقات الخدمات الصحية المشمولة ضمن تغطية الوثيقة، والمشفوع بالمستندات المالية والطبية المؤيدة له."),
    ("89", "Article 89: services per professional standards and medical need", 15,
     "Insurers, claims administrators and providers shall: 1. provide services according to generally accepted professional "
     "and ethical standards consistent with accepted modern medical methods; providers may not claim from insurers for "
     "services that do not conform to this; 2. limit medical procedures to what the necessary treatment requires.",
     "المادة التاسعة والثمانون: يلتزم كل من شركات التأمين وشركات إدارة مطالبات التأمين الصحي ومقدمو الخدمات الصحية "
     "وأصحاب المهن الحرة العاملين في مجال الضمان الصحي التعاوني بمراعاة ما يلي: 1. تقديم الخدمات وفقا للمعايير المهنية "
     "والأخلاقية المقبولة عامة التي تتفق والأساليب الطبية والحديثة المقبولة والمتعارف عليها، ولا يجوز لمقدمي الخدمة التقدم "
     "بمطالبات لشركات التأمين لتقديم خدمات لا تتوافق مع ما أشير إليه أعلاه. 2. أن تكون الإجراءات الطبية مقصورة على ما "
     "تتطلبه حاجة العلاج الضرورية."),
    ("90-4", "Article 90(4): the insurer answers an approval request within 60 minutes, with reasons for a refusal", 15,
     "The insurer answers the provider's request for approval of treatment within 60 minutes at most from receiving it; "
     "if it does not approve, it must state the reasons officially.",
     "الرد من قبل شركات التأمين على طلب مقدم الخدمة الموافقة على تقديم العلاج للمستفيدين خلال 60 دقيقة كحد أقصى من وقت "
     "إستلام الطلب، وفي حال عدم الموافقة فيجب توضيح الأسباب رسمياً."),
    ("90-6", "Article 90(6): no answer within the time limit counts as approval", 16,
     "If the provider receives no answer to an approval request within the set time from sending it, the case is treated "
     "as approved, once it is confirmed that the insurer received the request within that time.",
     "في حال عدم استلام مقدم الخدمة الرد على طلب الموافقة في المدة المحددة من إرسالها يتم التعامل مع هذه الحالة على أساس "
     "الموافقة، وذلك بعد التأكد من أن شركة التأمين استلمت طلب الموافقة أثناء هذه المدة المحددة."),
    ("90-7", "Article 90(7): claims are submitted within 30 days of the service", 16,
     "The provider submits claims to the insurer directly, or to the claims administrator (TPA) directly or through a "
     "revenue-cycle-management (RCM) company, within no more than 30 days from the date the service was received, unless "
     "the insurer accepted exceeding that period explicitly or implicitly, or the delay was due to an acceptable excuse.",
     "رفع المطالبات من قبل مقدم الخدمة إلى شركة التأمين مباشرة أو إلى شركة إدارة المطالبات (TPA) من خلاله مباشرة أو من "
     "خلال شركة إدارة دورة الإيرادات (RCM) بحد أقصى خلال مدة لا تزيد عن 30 يوم من تاريخ الحصول على الخدمة، وذلك ما لم "
     "يكن تجاوز تلك المدة قد ارتضته صراحة أو ضمناً شركة التأمين، أو كان راجعا إلى عذر مقبول."),
    ("90-8", "Article 90(8): complete, accepted claims are paid within 30 days", 16,
     "The insurer or the claims administrator settles and pays the provider's complete and accepted claims within no more "
     "than 30 days from the date the claims were received.",
     "تسوية وسداد مطالبات مقدم الخدمة المكتملة والمقبولة من قبل شركة التأمين أو شركة إدارة المطالبات خلال مدة لا تزيد عن "
     "30 يوم من تاريخ استلام المطالبات."),
    ("90-13", "Article 90(13): the provider answers rejections with supporting documents within 15 days", 16,
     "The provider reviews the rejections and provides the insurer with the documents supporting the claim within 15 days "
     "at most from the date the rejections were received.",
     "يقوم مقدم الخدمة بمراجعة المرفوضات وتزويد شركة التأمين بالمستندات المؤيدة للمطالبة بحد أقصى خلال 15 يوم من تاريخ "
     "استلام المرفوضات."),
    ("90-14", "Article 90(14): the insurer reviews the documents and pays within 15 days", 16,
     "The insurer reviews the documents, pays the complete and accepted claims and issues a settlement within 15 days at "
     "most from the date it received the claims that had remarks.",
     "تقوم شركة التأمين بمراجعة المستندات وتلتزم بسداد المطالبات المكتملة والمقبولة وعمل مخالصة بحد أقصى خلال 15 يوم من "
     "تاريخ استلام المطالبات التي يوجد عليها ملاحظات."),
    ("90-15", "Article 90(15): without agreement, the CHI Conciliation and Settlement Center", 16,
     "If the two parties do not agree on the final settlement, or no settlement happens or it stalls, the matter is "
     "referred to the Conciliation and Settlement Center of the Council of Health Insurance.",
     "في حال عدم اتفاق الطرفين على التسوية النهائية أو عدم حصول أية تسوية أو تعثرها فسيتم تحويلها لمركز الصلح والتسويات "
     "التابع لمجلس الضمان الصحي التعاوني."),
    ("94", "Article 94: emergencies without referral, also at providers outside the network", 16,
     "Only in emergencies may treatment be received from specialists and hospitals without referral from a primary-care "
     "facility; this also applies to treatment by providers the insurer has no contract with. If the insurer does not "
     "approve continuing treatment there, the beneficiary is moved to a network provider once stable.",
     "في الحالات الطارئة فقط يمكن تلقي العلاج لدى الأخصائيين والمستشفيات دون إحالة من مرفق رعاية أولية، ويسري هذا الحكم "
     "أيضاً على العلاج بواسطة مقدمي خدمة ممن لم توقع معهم شركة التأمين عقوداً للخدمات الصحية. وفي حالة عدم موافقة شركة "
     "التأمين على مواصلة العلاج في هذا المركز فيتم نقل المستفيد بعد استقرار حالته الصحية إلى أحد مراكز شبكة مقدمي الخدمة "
     "المعتمدة."),
    ("97", "Article 97: the provider claims within 30 days unless the delay is reasonably justified", 17,
     "The provider claims its dues for treating beneficiaries, in the form agreed with the insurer, within no more than "
     "30 days unless there is a reasonable justification for the delay.",
     "على مقدم الخدمة المطالبة بمستحقاته المترتبة على علاج المستفيدين وبالشكل المتفق عليه مع شركة التامين خلال مدة لا "
     "تزيد عن 30 يوم ما لم يكن هناك مبرر معقول للتاخير."),
    ("98", "Article 98: payment within 30 days and a statement of rejected claims with the reasons", 17,
     "The insurer pays the providers' dues within no more than 30 days from receiving the complete and accepted claim, and "
     "sends the provider a statement of the rejected claims explaining the reasons for rejection.",
     "على شركة التأمين سداد مستحقات مقدمي الخدمة في مدة لا تزيد عن 30 يوم من تاريخ استلام الشركة للمطالبة المكتملة "
     "والمقبولة، وارسال كشف بالمطالبات المرفوضة لمقدم الخدمة مع توضيح أسباب الرفض."),
    ("103", "Article 103: emergencies are treated immediately without referring to the insurer", 17,
     "The provider must provide the service immediately for emergency cases without needing to refer to the insurer, and "
     "notifies the insurer within 24 hours from receiving the case.",
     "يجب على مقدم الخدمة تقديم الخدمة مباشرةً للحالات الطارئة فوراً ودون الحاجة للرجوع إلى شركة التأمين على أن يتم إبلاغ "
     "الشركة خلال 24 ساعة من وقت إستقبال الحالة."),
    ("109", "Article 109: the insurer may ask for the details of an emergency", 18,
     "The insurer may request information on the details of the emergency case and the resulting obligations from the "
     "beneficiary or from the provider.",
     "يحق لشركة التأمين طلب المعلومات المتعلقة بتفاصيل الحالة الطارئة والالتزامات المترتبة عليها من المستفيد أو من مقدم "
     "الخدمة."),
    ("124", "Article 124: a complaint to the CHI General Secretariat within 90 days", 19,
     "The party concerned submits the complaint in writing to the General Secretariat within ninety days from the date of "
     "the disagreement that gave rise to the complaint, unless reasonable circumstances prevented it.",
     "تقدم الشكوى من الطرف المعني كتابة للأمانة العامة خلال تسعين يوما من تاريخ وقوع الخلاف الذي ترتب عليه موضوع الشكوى "
     "ما لم تكن هناك ظروف معقولة حالت دون تقديم الشكوى خلال هذه المدة."),
)


def official_sections() -> list[dict]:
    """Every shared regulation section, ready for `kb.seed_official`."""
    out = _reason_sections()
    out += [{"source": SOURCE_EXEC, "ref": ref, "title": f"{title} (CHI Executive Regulation, p. {page})", "text": text,
             "text_ar": text_ar, "url": EXEC_URL, "origin": ORIGIN_OFFICIAL} for ref, title, page, text, text_ar in _EXEC_SECTIONS]
    out += [{"source": SOURCE_IG, "ref": ref, "title": title, "text": text, "text_ar": text_ar, "url": IG + page,
             "origin": ORIGIN_CURATED} for ref, title, text, text_ar, page in _IG_SECTIONS]
    out += [{"source": SOURCE_PA, "ref": ref, "title": title, "text": text, "text_ar": text_ar, "url": None,
             "origin": ORIGIN_CURATED} for ref, title, text, text_ar in _PA_SECTIONS]
    return out


def reason_text(code: str) -> tuple[str, str]:
    """Official (English, Arabic) wording of an NPHIES reason code; ("", "") when unknown."""
    return reason_name(code, "en") or "", reason_name(code, "ar") or ""
