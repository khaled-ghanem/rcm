"""The criteria cards (docs/recovery_change_plan.md C31, C32, C36): for a service family, what shows a service of it was
needed, criterion by criterion, so a denied line's paper is read against the family's own standard instead of only the
generic triangle (the complaint, the examination, the reason).

A card has typed criteria, each of a kind the reader already finds in a paper (rcm.recovery_agent.sufficiency: a red
flag, an abnormal result, a treatment that failed, the statement of need ...) or a diagnosis on the claim
(`diagnosis_codes`), grouped: a paper answers the payer when every group has one criterion met. Each card says what
counts as evidence and its source.

**Who writes them.** Cards are written by a clinician in our own words, with citations; no licensed criteria (MCG,
InterQual) are copied, and each source's terms are checked before release (C31, round 4). The ten cards seeded here are
**drafts** from general practice, with no sources yet: a draft is never used for what the hospital sees. A version is
used only once a named clinician approved it and it was activated; until then the shown reading is the generic triangle
(the router's request) and a draft may only feed the reviewer's shadow run (C38).

**Choosing the card** (C32): the organization's own card first, then the shared library's, then the generic triangle;
the card used is stored with the reading. A payer's own condition (C36), added by the organization's claims physician
from what the payer wrote, is shown on the card and, when it is a diagnosis condition, checked against the claim.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.world_models import CriteriaCard, CriteriaCardVersion, PayerCriterion
from rcm.recovery_agent.router import CRITERIA, DocRequest

LIBRARY = "teriaq-draft"  # who wrote the seeded drafts (a clinician reviews them before any is approved)
DIAGNOSIS = "diagnosis_codes"  # a criterion met by a diagnosis on the claim (ICD-10-AM prefixes)
TYPES = (*CRITERIA, DIAGNOSIS)
STATUSES = ("draft", "approved", "active", "retired")
DRAFT_NOTE = ("A draft written by Teriaq's team from general clinical practice, in our own words. A clinician reviews it, "
              "cites its sources (title, edition, section, date read) and approves it before it is used.")
DRAFT_NOTE_AR = ("مسودة كتبها فريق ترياق من الممارسة السريرية العامة وبصياغتنا. يراجعها طبيب ويوثّق مصادرها (العنوان والإصدار "
                 "والقسم وتاريخ القراءة) ويعتمدها قبل استخدامها.")


def _c(key: str, kind: str, en: str, ar: str, evidence_en: str, evidence_ar: str, document: str = "opd_note",
       codes: tuple[str, ...] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {"key": key, "type": kind, "en": en, "ar": ar, "evidence_en": evidence_en,
                           "evidence_ar": evidence_ar, "document": document}
    if codes:
        out["codes"] = list(codes)
    return out


_NEED = _c("indication", "indication", "Why this service was needed, in the ordering doctor's words",
           "سبب الحاجة إلى هذه الخدمة بكلمات الطبيب الطالب",
           "A sentence that names the service and gives the finding, result or failed treatment that called for it",
           "جملة تذكر الخدمة ومعها العرض أو النتيجة أو العلاج غير المجدي الذي استدعاها")
_EXAM = _c("exam", "exam", "The examination at the visit", "الفحص السريري في الزيارة",
           "The findings of the examination (tenderness, range of movement, power, reflexes ...)",
           "نتائج الفحص (الألم عند الضغط، مدى الحركة، القوة، المنعكسات ...)")
_FLAGS = _c("red_flags", "red_flags", "A warning sign (red flag)", "علامة خطورة",
            "New weakness or numbness, a change in bladder or bowel control, fever, unexplained weight loss, a history "
            "of cancer, significant trauma, or another sign a clinician names", "ضعف أو تنميل جديد، تغير في التحكم بالمثانة أو "
            "الأمعاء، حمى، فقدان وزن غير مبرر، تاريخ سرطان، إصابة شديدة، أو علامة أخرى يحددها الطبيب")
_FAILED = _c("failed_treatment", "failed_treatment", "A first treatment that did not work", "علاج أول لم ينجح",
             "What was tried (medicines, physiotherapy, rest), for how long, and that it did not help (the usual "
             "length is for the reviewing clinician to set)", "ما جُرِّب (أدوية، علاج طبيعي، راحة) ومدته وأنه لم يُجدِ "
             "(المدة المعتادة يحددها الطبيب المراجع)")
_RESULT = _c("results", "results", "An abnormal result that calls for it", "نتيجة غير طبيعية تستدعيها",
             "A result named as abnormal, raised or low, with its value when there is one",
             "نتيجة موصوفة بأنها غير طبيعية أو مرتفعة أو منخفضة، مع قيمتها إن وجدت", "lab_result")
_VITALS = _c("vitals", "vitals", "The vital signs at the visit", "العلامات الحيوية في الزيارة",
             "Blood pressure, pulse, temperature, oxygen saturation", "ضغط الدم والنبض والحرارة وتشبع الأكسجين")
_HISTORY = _c("history", "history", "A known condition that calls for it", "مرض معروف يستدعيها",
              "The relevant past history (a chronic condition being monitored)", "التاريخ المرضي ذو الصلة (مرض مزمن يُتابَع)")
_PLAN = _c("plan", "plan", "The treatment plan and its goals", "الخطة العلاجية وأهدافها",
           "What is planned, how many sessions, and what it should achieve", "ما هو مخطط، وعدد الجلسات، وما يُراد تحقيقه",
           "treatment_plan")

_TOOTH = _c("tooth", "tooth", "The tooth, by its number", "السن برقمه",
            "The tooth number (FDI, for example 36) with the surfaces treated", "رقم السن (بنظام FDI، مثل 36) مع الأسطح "
            "المعالَجة", "dental_chart")
_INFECTION = _c("infection", "infection", "Proof of a bacterial infection", "دليل العدوى البكتيرية",
                "A culture that grew an organism (with its sensitivities), or raised white cells, CRP or procalcitonin",
                "مزرعة نمت فيها جرثومة (مع حساسيتها)، أو ارتفاع كريات الدم البيضاء أو CRP أو البروكالسيتونين", "lab_result")


DRAFTS: tuple[dict[str, Any], ...] = (
    {"key": "mri-lumbar", "title_en": "MRI of the lumbar spine", "title_ar": "رنين مغناطيسي للفقرات القطنية",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["LUMBAR", "LUMBOSACRAL", "L-SPINE", "L SPINE", "LS SPINE"]]},
     "criteria": [_NEED, _FLAGS, _FAILED, _EXAM], "groups": [["indication"], ["red_flags", "failed_treatment"], ["exam"]]},
    {"key": "mri-cervical", "title_en": "MRI of the cervical spine", "title_ar": "رنين مغناطيسي للفقرات العنقية",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["CERVICAL", "C-SPINE", "C SPINE", "NECK"]]},
     "criteria": [_NEED, _FLAGS, _FAILED, _EXAM], "groups": [["indication"], ["red_flags", "failed_treatment"], ["exam"]]},
    {"key": "mri-knee", "title_en": "MRI of the knee", "title_ar": "رنين مغناطيسي للركبة",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["KNEE"]]},
     "criteria": [_NEED, _EXAM, _FAILED, _FLAGS], "groups": [["indication"], ["exam"], ["failed_treatment", "red_flags"]]},
    {"key": "ct-head", "title_en": "CT of the head", "title_ar": "أشعة مقطعية للرأس",
     "match": {"kinds": ["imaging"], "all": [["CT", "COMPUTED"], ["HEAD", "BRAIN", "SKULL"]]},
     "criteria": [_NEED, _FLAGS, _EXAM, _VITALS], "groups": [["indication"], ["red_flags"], ["exam", "vitals"]]},
    {"key": "ct-abdomen", "title_en": "CT of the abdomen and pelvis", "title_ar": "أشعة مقطعية للبطن والحوض",
     "match": {"kinds": ["imaging"], "all": [["CT", "COMPUTED"], ["ABDOMEN", "ABDOMINAL", "PELVIS", "KUB"]]},
     "criteria": [_NEED, _FLAGS, _RESULT, _EXAM, _VITALS],
     "groups": [["indication"], ["red_flags", "results"], ["exam", "vitals"]]},
    {"key": "vitamin-d", "title_en": "Vitamin D level", "title_ar": "مستوى فيتامين د",
     "match": {"kinds": ["lab"], "all": [["VITAMIN D", "25-OH", "25 OH", "25-HYDROXY", "CALCIFEROL"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A diagnosis that calls for the test", "تشخيص يستدعي التحليل",
                            "Osteoporosis or osteomalacia, chronic kidney disease, malabsorption, a calcium or parathyroid "
                            "disorder, a known deficiency being treated", "هشاشة أو لين العظام، مرض الكلى المزمن، سوء "
                            "الامتصاص، اضطراب الكالسيوم أو الغدة الجار درقية، نقص معروف يُعالج", "claim",
                            ("M80", "M81", "M83", "N18", "K90", "E83.5", "E55", "E21")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "hba1c", "title_en": "HbA1c", "title_ar": "السكر التراكمي",
     "match": {"kinds": ["lab"], "all": [["HBA1C", "A1C", "GLYCATED", "GLYCOSYLATED"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "Diabetes or raised blood sugar on the claim", "سكري أو ارتفاع السكر في المطالبة",
                            "A diabetes diagnosis being monitored, or raised blood sugar being checked", "تشخيص سكري يُتابَع أو "
                            "ارتفاع سكر يُفحص", "claim", ("E10", "E11", "E13", "E14", "O24", "R73")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "lipid-profile", "title_en": "Lipid profile", "title_ar": "تحليل الدهون",
     "match": {"kinds": ["lab"], "all": [["LIPID", "CHOLESTEROL", "TRIGLYCERIDE", "LDL", "HDL"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A condition that calls for it", "مرض يستدعيه",
                            "Dyslipidaemia being treated, heart or vessel disease, diabetes, chronic kidney disease",
                            "اضطراب الدهون المعالَج، أمراض القلب أو الأوعية، السكري، مرض الكلى المزمن", "claim",
                            ("E78", "I20", "I21", "I25", "I63", "E10", "E11", "N18")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "thyroid", "title_en": "Thyroid function tests", "title_ar": "وظائف الغدة الدرقية",
     "match": {"kinds": ["lab"], "all": [["TSH", "THYROID", "FT4", "FREE T4", "T3", "T4"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A thyroid condition on the claim", "مرض غدة درقية في المطالبة",
                            "A thyroid disorder being treated or followed", "اضطراب في الغدة الدرقية يُعالج أو يُتابَع",
                            "claim", ("E00", "E01", "E02", "E03", "E04", "E05", "E06", "E07")), _RESULT, _HISTORY],
     "groups": [["indication", "diagnosis", "results", "history"]]},
    {"key": "physiotherapy", "title_en": "Physiotherapy sessions", "title_ar": "جلسات العلاج الطبيعي",
     "match": {"all": [["PHYSIO", "PHYSICAL THERAPY", "REHAB", "PHYSICAL THERAP"]]},
     "criteria": [_NEED, _EXAM, _PLAN, _FAILED], "groups": [["indication"], ["exam"], ["plan"]]},
    # ---- the second twenty (C31, 2026-11-04): families chosen from the plan's list and a Saudi payer's usual
    # medical-necessity denials; criteria in our own words, written as a claims physician reads a denied line ----
    {"key": "biologics", "title_en": "Biologic medicines", "title_ar": "الأدوية البيولوجية",
     "match": {"all": [["ADALIMUMAB", "INFLIXIMAB", "ETANERCEPT", "GOLIMUMAB", "CERTOLIZUMAB", "USTEKINUMAB",
                        "SECUKINUMAB", "IXEKIZUMAB", "TOCILIZUMAB", "RITUXIMAB", "VEDOLIZUMAB", "DUPILUMAB",
                        "OMALIZUMAB", "MEPOLIZUMAB", "BENRALIZUMAB", "GUSELKUMAB", "RISANKIZUMAB", "HUMIRA", "REMICADE",
                        "ENBREL", "STELARA", "COSENTYX", "DUPIXENT", "XOLAIR", "ACTEMRA"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A condition the medicine is used for, on the claim",
                            "مرض يُستعمل له الدواء، في المطالبة",
                            "Rheumatoid or psoriatic arthritis, ankylosing spondylitis, psoriasis, Crohn's disease or "
                            "ulcerative colitis, severe asthma, atopic dermatitis, chronic urticaria",
                            "التهاب المفاصل الروماتويدي أو الصدفي، التهاب الفقار اللاصق، الصدفية، داء كرون أو التهاب "
                            "القولون التقرحي، الربو الشديد، التهاب الجلد التأتبي، الشرى المزمن", "claim",
                            ("M05", "M06", "M07", "L40", "M45", "K50", "K51", "J45", "L20", "L50", "L73.2")),
                  _c("failed_treatment", "failed_treatment", "The standard treatment tried first and why it was stopped",
                     "العلاج المعتاد الذي جُرِّب أولًا وسبب إيقافه",
                     "Which conventional medicine (for example methotrexate, or inhaled steroids at a high dose), for how "
                     "long, and that it did not control the disease or was not tolerated (the usual length is for the "
                     "reviewing clinician to set)", "أي دواء تقليدي (مثل الميثوتريكسات أو الستيرويد المستنشق بجرعة عالية) "
                     "ومدته، وأنه لم يضبط المرض أو لم يُحتمل (المدة المعتادة يحددها الطبيب المراجع)"),
                  _c("activity", "results", "How active the disease is, measured", "نشاط المرض مقيسًا",
                     "A disease-activity score or a measured marker (a joint score, the skin area, the eosinophil count) "
                     "described as high", "مقياس نشاط المرض أو مؤشر مقيس (عدد المفاصل، مساحة الجلد، الحمضات) موصوف "
                     "بأنه مرتفع", "lab_result"),
                  _HISTORY],
     "groups": [["indication"], ["diagnosis"], ["failed_treatment"]]},
    {"key": "iv-antibiotics", "title_en": "Intravenous antibiotics", "title_ar": "المضادات الحيوية الوريدية",
     "match": {"all": [["CEFTRIAXONE", "CEFUROXIME", "CEFAZOLIN", "CEFOTAXIME", "CEFTAZIDIME", "CEFEPIME", "MEROPENEM",
                        "IMIPENEM", "ERTAPENEM", "PIPERACILLIN", "TAZOCIN", "VANCOMYCIN", "TEICOPLANIN", "LINEZOLID",
                        "DAPTOMYCIN", "AMIKACIN", "GENTAMICIN", "AMPICILLIN", "CLINDAMYCIN", "METRONIDAZOLE",
                        "LEVOFLOXACIN", "CIPROFLOXACIN", "COLISTIN", "TIGECYCLINE", "AZTREONAM"],
                       [" IV ", "I.V", "INTRAVENOUS", "VIAL", " INJ", "INFUSION"]]},
     "criteria": [_NEED, _INFECTION, _c("severity", "red_flags", "Signs that the infection is serious", "علامات خطورة العدوى",
                                        "Fever with a fast pulse or low blood pressure, vomiting so that oral medicine "
                                        "cannot be kept down, a spreading infection, sepsis", "حمى مع تسارع النبض أو هبوط "
                                        "الضغط، قيء يمنع بقاء الدواء الفموي، عدوى منتشرة، تعفن الدم"),
                  _FAILED, _VITALS],
     "groups": [["indication"], ["infection", "severity", "failed_treatment"]]},
    {"key": "dental-root-canal", "title_en": "Root canal treatment", "title_ar": "علاج عصب السن",
     "match": {"kinds": ["dental"], "all": [["ROOT CANAL", "RCT", "ENDODONT", "PULPECTOMY", "PULPOTOMY"]]},
     "criteria": [_TOOTH, _c("pulp", "dental_finding", "The finding that the nerve of the tooth is affected",
                             "الموجود الذي يبيّن إصابة عصب السن",
                             "Irreversible pulpitis (lingering or spontaneous pain), a necrotic pulp, tenderness on "
                             "percussion, a periapical lesion on the X-ray", "التهاب لب غير قابل للتراجع (ألم مستمر أو "
                             "تلقائي)، لب متموت، ألم عند الطرق، آفة عند الذروة في الأشعة", "dental_chart"),
                  _c("xray", "result_value", "The X-ray of the tooth", "أشعة السن",
                     "The periapical X-ray report or the finding read from it", "تقرير أشعة الذروة أو الموجود المقروء منها",
                     "radiology_report"), _NEED],
     "groups": [["tooth"], ["pulp"]]},
    {"key": "dental-crowns", "title_en": "Dental crowns", "title_ar": "تيجان الأسنان",
     "match": {"kinds": ["dental"], "all": [["CROWN"]], "none": ["LENGTHENING", "REMOVAL", "RECEMENT", "RE-CEMENT"]},
     "criteria": [_TOOTH, _c("structure", "dental_finding", "Why the tooth needs a crown rather than a filling",
                             "سبب حاجة السن إلى تاج لا إلى حشوة",
                             "A fractured cusp or cracked tooth, a large or failed restoration, or a tooth after root "
                             "canal treatment; the crown is not for appearance", "شرف مكسور أو سن متصدع، حشوة كبيرة أو "
                             "فاشلة، أو سن بعد علاج العصب؛ والتاج ليس للتجميل", "dental_chart"),
                  _c("xray", "result_value", "The X-ray of the tooth", "أشعة السن",
                     "The tooth's X-ray showing the root and the bone around it (and the root filling after a root "
                     "canal)", "أشعة السن تبيّن الجذر والعظم حوله (وحشو القناة بعد علاج العصب)", "radiology_report"),
                  _NEED],
     "groups": [["tooth"], ["structure"]]},
    {"key": "icu-days", "title_en": "Intensive care days", "title_ar": "أيام العناية المركزة",
     "match": {"all": [["ICU", "CCU", "PICU", "NICU", "HDU", "INTENSIVE", "CRITICAL CARE"],
                       ["BED", "DAY", "ROOM", "ACCOMMODATION", "STAY", "DAILY"]]},
     "criteria": [_c("icu_care", "icu_care", "For each denied day, care only an intensive care unit gives",
                     "لكل يوم مرفوض، رعاية لا تُقدَّم إلا في العناية المركزة",
                     "A drug to support blood pressure, a ventilator or BiPAP or high-flow oxygen, a titrated infusion, "
                     "hourly neurological checks, one-to-one nursing; ward-level care (an IV antibiotic alone) does "
                     "not answer an intensive-care day", "دواء لدعم ضغط الدم، جهاز تنفس أو BiPAP أو أكسجين عالي التدفق، "
                     "تسريب يُعاير، فحص عصبي كل ساعة، تمريض فردي؛ ورعاية الجناح (مضاد حيوي وريدي وحده) لا ترد على يوم "
                     "عناية مركزة", "daily_notes"), _VITALS],
     "groups": [["icu_care"]]},
    {"key": "ward-days", "title_en": "Ward days of a stay", "title_ar": "أيام التنويم في الجناح",
     "match": {"all": [["WARD", "BED", "ROOM", "ACCOMMODATION", "INPATIENT DAY", "DAILY CHARGE"]],
               "none": ["ICU", "CCU", "PICU", "NICU", "HDU", "INTENSIVE"]},
     "criteria": [_c("acute_day", "acute_day", "For each denied day, why the patient could not go home that day",
                     "لكل يوم مرفوض، سبب عدم إمكان خروج المريض ذلك اليوم",
                     "An intravenous medicine or oxygen still given, a fever or unstable vital signs, a drain, close "
                     "monitoring, or waiting for a procedure that day", "دواء وريدي أو أكسجين ما زال يُعطى، حمى أو علامات "
                     "حيوية غير مستقرة، أنبوب تصريف، مراقبة لصيقة، أو انتظار إجراء ذلك اليوم", "daily_notes"), _VITALS],
     "groups": [["acute_day"]]},
    {"key": "mri-brain", "title_en": "MRI of the brain", "title_ar": "رنين مغناطيسي للدماغ",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["BRAIN", "HEAD", "PITUITARY", "INTERNAL AUDITORY",
                                                                  "IAM", "ORBIT"]]},
     "criteria": [_NEED, _c("neuro_flags", "red_flags", "A neurological warning sign", "علامة خطورة عصبية",
                            "A new weakness or numbness on one side, a first seizure, a sudden severe headache or one "
                            "that wakes the patient, a change in vision or speech, confusion", "ضعف أو تنميل جديد في جانب "
                            "واحد، أول نوبة تشنج، صداع شديد مفاجئ أو يوقظ المريض، تغير في الرؤية أو الكلام، تشوش"),
                  _c("neuro_exam", "exam", "The neurological examination", "الفحص العصبي",
                     "Power, sensation, reflexes, cranial nerves, coordination, with what was abnormal",
                     "القوة والإحساس والمنعكسات والأعصاب القحفية والتوازن، مع ما كان غير طبيعي"),
                  _c("known", "history", "A known condition followed by imaging", "مرض معروف يُتابع بالتصوير",
                     "A brain tumour, multiple sclerosis or a pituitary lesion under follow-up", "ورم دماغي أو تصلب "
                     "متعدد أو آفة نخامية تحت المتابعة")],
     "groups": [["indication"], ["neuro_flags", "neuro_exam", "known"]]},
    {"key": "mri-shoulder", "title_en": "MRI of the shoulder", "title_ar": "رنين مغناطيسي للكتف",
     "match": {"kinds": ["imaging"], "all": [["MRI", "MAGNETIC"], ["SHOULDER", "ROTATOR"]]},
     "criteria": [_NEED, _EXAM, _FAILED, _c("injury", "red_flags", "An injury or a sudden loss of movement",
                                            "إصابة أو فقدان مفاجئ للحركة",
                                            "A fall or a dislocation, sudden weakness lifting the arm after an injury",
                                            "سقوط أو خلع، ضعف مفاجئ في رفع الذراع بعد إصابة")],
     "groups": [["indication"], ["exam"], ["failed_treatment", "injury"]]},
    {"key": "ct-chest", "title_en": "CT of the chest", "title_ar": "أشعة مقطعية للصدر",
     "match": {"kinds": ["imaging"], "all": [["CT", "COMPUTED"], ["CHEST", "THORAX", "THORACIC", "LUNG", "PULMONARY",
                                                                 "CTPA"]]},
     "criteria": [_NEED, _c("chest_flags", "red_flags", "A warning sign in the chest", "علامة خطورة صدرية",
                            "Coughing blood, sudden breathlessness or chest pain with a fast pulse (a suspected clot), "
                            "weight loss with a cough that does not settle", "سعال دموي، ضيق تنفس أو ألم صدر مفاجئ مع "
                            "تسارع النبض (اشتباه جلطة)، نقص وزن مع سعال لا يتحسن"),
                  _c("xray_or_test", "results", "An abnormal chest X-ray or test", "أشعة صدر أو تحليل غير طبيعي",
                     "A chest X-ray that shows something that needs a closer look, or a raised D-dimer",
                     "أشعة صدر تُظهر ما يحتاج إلى نظرة أدق، أو ارتفاع D-dimer", "radiology_report"),
                  _c("known", "history", "A nodule or a cancer under follow-up", "عقدة أو ورم تحت المتابعة",
                     "A lung nodule due for its follow-up scan, or a cancer being staged or followed",
                     "عقدة رئوية حان موعد متابعتها، أو ورم يُحدَّد انتشاره أو يُتابَع"), _VITALS],
     "groups": [["indication"], ["chest_flags", "xray_or_test", "known"]]},
    {"key": "ultrasound-abdomen", "title_en": "Ultrasound of the abdomen and pelvis", "title_ar": "موجات صوتية للبطن والحوض",
     "match": {"kinds": ["imaging"], "all": [["ULTRASOUND", "U/S", " US ", "SONOGRA"],
                                             ["ABDOMEN", "ABDOMINAL", "PELVI", "LIVER", "GALLBLADDER", "HEPATOBILIARY",
                                              "KIDNEY", "RENAL", "KUB"]]},
     "criteria": [_NEED, _c("abd_exam", "exam", "Where the abdomen is tender or swollen", "موضع الألم أو الانتفاخ في البطن",
                            "Tenderness in a named part of the abdomen, a palpable mass, an enlarged liver",
                            "ألم عند الضغط في جزء محدد من البطن، كتلة محسوسة، تضخم الكبد"),
                  _c("abd_results", "results", "An abnormal result that points to an organ", "نتيجة غير طبيعية تشير إلى عضو",
                     "Raised liver enzymes or bilirubin, raised creatinine, blood in the urine",
                     "ارتفاع إنزيمات الكبد أو البيليروبين، ارتفاع الكرياتينين، دم في البول", "lab_result"),
                  _c("abd_flags", "red_flags", "A warning sign", "علامة خطورة",
                     "Yellow eyes or skin, colicky pain with vomiting, bleeding, weight loss",
                     "اصفرار العينين أو الجلد، ألم مغصي مع قيء، نزيف، نقص الوزن")],
     "groups": [["indication"], ["abd_exam", "abd_results", "abd_flags"]]},
    {"key": "echocardiography", "title_en": "Echocardiography", "title_ar": "تخطيط صدى القلب",
     "match": {"all": [["ECHOCARDIO", "ECHO ", "TTE", "TRANSTHORACIC"]]},
     "criteria": [_NEED, _c("heart_signs", "exam", "A sign of a heart problem on examination", "علامة قلبية في الفحص",
                            "A new murmur, swollen legs, raised neck veins, crackles in the lungs",
                            "نفخة جديدة، تورم الساقين، ارتفاع أوردة الرقبة، خراخر في الرئتين"),
                  _c("heart_symptoms", "red_flags", "A symptom that points to the heart", "عرض يشير إلى القلب",
                     "Breathlessness on effort or lying flat, chest pain, fainting", "ضيق تنفس مع الجهد أو الاستلقاء، "
                     "ألم الصدر، إغماء"),
                  _c("ecg_or_test", "results", "An abnormal ECG or test", "تخطيط قلب أو تحليل غير طبيعي",
                     "A new ECG change, a raised BNP or troponin", "تغير جديد في تخطيط القلب، ارتفاع BNP أو التروبونين"),
                  _c("known", "history", "A heart condition under follow-up", "مرض قلبي تحت المتابعة",
                     "Heart failure, a valve disease or a medicine that affects the heart, due for its review",
                     "قصور القلب أو مرض صمام أو دواء يؤثر في القلب، حان موعد مراجعته")],
     "groups": [["indication"], ["heart_signs", "heart_symptoms", "ecg_or_test", "known"]]},
    {"key": "upper-endoscopy", "title_en": "Upper GI endoscopy", "title_ar": "منظار الجهاز الهضمي العلوي",
     "match": {"all": [["GASTROSCOPY", "OGD", "EGD", "ESOPHAGOGASTRODUODENOSCOPY", "OESOPHAGOGASTRODUODENOSCOPY",
                        "UPPER GI ENDOSCOPY", "UPPER ENDOSCOPY", "UPPER GI SCOPE"]]},
     "criteria": [_NEED, _c("alarm", "red_flags", "An alarm feature", "علامة إنذار",
                            "Difficulty swallowing, vomiting blood or black stools, weight loss, persistent vomiting",
                            "صعوبة البلع، قيء دموي أو براز أسود، نقص الوزن، قيء مستمر"),
                  _c("failed_ppi", "failed_treatment", "Symptoms that did not settle on treatment",
                     "أعراض لم تتحسن مع العلاج", "Indigestion or reflux that continued despite an acid-reducing medicine "
                     "taken for some weeks (the length is for the reviewing clinician to set)", "عسر هضم أو ارتجاع استمر "
                     "رغم دواء يقلل الحموضة لأسابيع (المدة يحددها الطبيب المراجع)"),
                  _c("anaemia", "results", "Iron-deficiency anaemia", "فقر دم بنقص الحديد",
                     "Low haemoglobin or ferritin", "انخفاض الهيموجلوبين أو الفيريتين", "lab_result")],
     "groups": [["indication"], ["alarm", "failed_ppi", "anaemia"]]},
    {"key": "colonoscopy", "title_en": "Colonoscopy", "title_ar": "منظار القولون",
     "match": {"all": [["COLONOSCOPY", "SIGMOIDOSCOPY"]]},
     "criteria": [_NEED, _c("lower_flags", "red_flags", "A lower bowel warning sign", "علامة خطورة في الأمعاء السفلية",
                            "Bleeding from the back passage, a change in bowel habit that lasts, weight loss",
                            "نزيف من الشرج، تغير مستمر في عادة التبرز، نقص الوزن"),
                  _c("lower_results", "results", "A result that calls for it", "نتيجة تستدعيه",
                     "Iron-deficiency anaemia, a positive stool test for blood (FIT)", "فقر دم بنقص الحديد، تحليل براز "
                     "إيجابي للدم (FIT)", "lab_result"),
                  _c("surveillance", "history", "A known condition due for its check", "مرض معروف حان موعد فحصه",
                     "Inflammatory bowel disease, removed polyps, or a family history that sets a surveillance interval",
                     "داء الأمعاء الالتهابي، أو سلائل أُزيلت، أو تاريخ عائلي يحدد موعد المتابعة")],
     "groups": [["indication"], ["lower_flags", "lower_results", "surveillance"]]},
    {"key": "sleep-study", "title_en": "Sleep study", "title_ar": "دراسة النوم",
     "match": {"all": [["SLEEP STUDY", "POLYSOMNOGRA", "PSG", "SLEEP APN"]]},
     "criteria": [_NEED, _c("sleep_symptoms", "complaint", "The night and day symptoms", "أعراض الليل والنهار",
                            "Loud snoring, pauses in breathing someone saw, choking at night, sleepiness in the day",
                            "شخير عالٍ، توقف التنفس الذي لاحظه أحد، اختناق ليلي، نعاس في النهار"),
                  _c("sleep_exam", "exam", "What the examination found", "ما وجده الفحص",
                     "The weight or BMI, the neck size, the throat", "الوزن أو مؤشر كتلة الجسم، محيط الرقبة، الحلق"),
                  _c("sleep_risk", "history", "A condition that makes it matter", "مرض يجعله مهمًا",
                     "Hard-to-control blood pressure, heart rhythm trouble, a job that needs alertness",
                     "ضغط يصعب ضبطه، اضطراب نظم القلب، عمل يتطلب اليقظة")],
     "groups": [["indication"], ["sleep_symptoms"], ["sleep_exam", "sleep_risk"]]},
    {"key": "nerve-conduction", "title_en": "Nerve conduction study / EMG", "title_ar": "دراسة توصيل الأعصاب وتخطيط العضلات",
     "match": {"all": [["NERVE CONDUCTION", "NCS", "NCV", "EMG", "ELECTROMYOGRA"]]},
     "criteria": [_NEED, _c("nerve_exam", "exam", "The examination of the nerves", "فحص الأعصاب",
                            "Where sensation or power is reduced, reflexes, a positive nerve test (for example at the wrist)",
                            "موضع نقص الإحساس أو القوة، المنعكسات، اختبار عصبي إيجابي (مثلًا عند الرسغ)"),
                  _c("nerve_symptoms", "red_flags", "Numbness or weakness", "تنميل أو ضعف",
                     "Numbness, tingling or weakness in a hand or a foot", "تنميل أو وخز أو ضعف في اليد أو القدم"),
                  _FAILED],
     "groups": [["indication"], ["nerve_exam"], ["nerve_symptoms", "failed_treatment"]]},
    {"key": "holter", "title_en": "Holter (ambulatory ECG)", "title_ar": "هولتر (تخطيط القلب المتنقل)",
     "match": {"all": [["HOLTER", "AMBULATORY ECG", "EVENT MONITOR", "LOOP RECORDER"]]},
     "criteria": [_NEED, _c("rhythm_symptoms", "complaint", "Symptoms that come and go", "أعراض تأتي وتذهب",
                            "Palpitations, dizzy spells or near-fainting that the resting ECG did not catch",
                            "خفقان أو نوبات دوار أو شبه إغماء لم يلتقطها تخطيط القلب أثناء الراحة"),
                  _c("faint", "red_flags", "Fainting", "إغماء", "Fainting or a fall without a clear cause",
                     "إغماء أو سقوط دون سبب واضح"),
                  _c("ecg", "results", "An abnormal resting ECG", "تخطيط قلب غير طبيعي أثناء الراحة",
                     "A resting ECG with an abnormal rhythm or conduction", "تخطيط قلب أثناء الراحة فيه نظم أو توصيل "
                     "غير طبيعي")],
     "groups": [["indication"], ["rhythm_symptoms", "faint", "ecg"]]},
    {"key": "iron-studies", "title_en": "Ferritin and iron studies", "title_ar": "الفيريتين ودراسة الحديد",
     "match": {"kinds": ["lab"], "all": [["FERRITIN", "IRON", "TIBC", "TRANSFERRIN"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A condition that calls for it, on the claim", "مرض يستدعيه في المطالبة",
                            "Anaemia, chronic kidney disease, poor absorption, heavy periods, bleeding from the gut, "
                            "pregnancy with anaemia", "فقر الدم، مرض الكلى المزمن، سوء الامتصاص، غزارة الطمث، نزيف "
                            "الجهاز الهضمي، فقر الدم في الحمل", "claim",
                            ("D50", "D63", "D64", "N18", "K90", "N92", "K92.2", "O99.0")),
                  _c("low_counts", "results", "A low blood count", "تعداد دم منخفض",
                     "Low haemoglobin or small red cells (MCV)", "انخفاض الهيموجلوبين أو صِغر كريات الدم الحمراء", "lab_result"),
                  _HISTORY],
     "groups": [["indication", "diagnosis", "low_counts", "history"]]},
    {"key": "vitamin-b12", "title_en": "Vitamin B12 level", "title_ar": "مستوى فيتامين ب12",
     "match": {"kinds": ["lab"], "all": [["B12", "COBALAMIN"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A condition that calls for it, on the claim", "مرض يستدعيه في المطالبة",
                            "Anaemia with large red cells, nerve damage of the hands or feet, poor absorption, a known "
                            "deficiency being treated", "فقر دم بكريات كبيرة، اعتلال أعصاب اليدين أو القدمين، سوء الامتصاص، "
                            "نقص معروف يُعالج", "claim", ("D51", "D52", "D53", "G62", "G63", "K90", "E53.8")),
                  _c("big_cells", "results", "Large red cells or anaemia", "كريات دم كبيرة أو فقر دم",
                     "A raised MCV or a low haemoglobin", "ارتفاع MCV أو انخفاض الهيموجلوبين", "lab_result"),
                  _c("risk", "history", "A medicine or condition that lowers B12", "دواء أو حالة تُنقص ب12",
                     "Long use of metformin or an acid-reducing medicine, stomach or bowel surgery, a strict vegan diet",
                     "استعمال طويل للميتفورمين أو دواء يقلل الحموضة، جراحة في المعدة أو الأمعاء، نظام نباتي صارم")],
     "groups": [["indication", "diagnosis", "big_cells", "risk"]]},
    {"key": "psa", "title_en": "PSA (prostate-specific antigen)", "title_ar": "مستضد البروستاتا النوعي",
     "match": {"kinds": ["lab"], "all": [["PSA", "PROSTATE SPECIFIC", "PROSTATE-SPECIFIC"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "A prostate condition on the claim", "مرض بروستاتا في المطالبة",
                            "An enlarged prostate, prostate cancer under follow-up, a raised PSA being repeated",
                            "تضخم البروستاتا، سرطان بروستاتا تحت المتابعة، ارتفاع PSA يُعاد", "claim",
                            ("N40", "N41", "C61", "R97.2", "Z85.4")),
                  _c("urinary", "complaint", "Urinary symptoms", "أعراض بولية",
                     "A weak stream, getting up at night to pass urine, blood in the urine", "ضعف تدفق البول، الاستيقاظ "
                     "ليلًا للتبول، دم في البول"),
                  _c("dre", "exam", "The prostate examination", "فحص البروستاتا",
                     "A rectal examination that found the prostate hard or irregular", "فحص شرجي وجد البروستاتا صلبة أو "
                     "غير منتظمة"), _HISTORY],
     "groups": [["indication", "diagnosis", "urinary", "dre", "history"]]},
    {"key": "allergy-tests", "title_en": "Allergy blood tests (specific IgE)", "title_ar": "تحاليل الحساسية (IgE النوعي)",
     "match": {"kinds": ["lab"], "all": [["IGE", "ALLERG", "RAST", "IMMUNOCAP"]]},
     "criteria": [_NEED, _c("diagnosis", DIAGNOSIS, "An allergic condition on the claim", "مرض تحسسي في المطالبة",
                            "Allergic rhinitis, asthma, eczema, hives, a reaction to a food or a medicine",
                            "التهاب الأنف التحسسي، الربو، الإكزيما، الشرى، تفاعل مع طعام أو دواء", "claim",
                            ("J30", "J45", "L20", "L50", "T78", "Z91.0")),
                  _c("reaction", "red_flags", "A serious reaction", "تفاعل شديد",
                     "Swelling of the face or throat, difficulty breathing, collapse after a food, a sting or a medicine",
                     "تورم الوجه أو الحلق، صعوبة التنفس، انهيار بعد طعام أو لسعة أو دواء"),
                  _c("not_controlled", "failed_treatment", "Symptoms not controlled by the usual treatment",
                     "أعراض لم يضبطها العلاج المعتاد", "Antihistamines or nasal steroids tried without control",
                     "مضادات الهيستامين أو بخاخ الأنف الستيرويدي جُرِّبت دون ضبط")],
     "groups": [["indication"], ["diagnosis", "reaction", "not_controlled"]]},
)


@dataclass
class Choice:
    """The card a line is read against: a library or organization card version, or the generic triangle."""

    key: str
    version: int | None
    status: str  # active | draft | approved | generic
    title_en: str
    title_ar: str
    criteria: list[dict[str, Any]]
    groups: list[list[str]]
    sources: list[dict[str, Any]] = field(default_factory=list)
    note_en: str = ""
    note_ar: str = ""
    payer: list[dict[str, Any]] = field(default_factory=list)  # the payer's own conditions (C36)

    @property
    def ref(self) -> str:
        return f"{self.key}@{self.version}" if self.version else self.key

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "version": self.version, "status": self.status, "title_en": self.title_en,
                "title_ar": self.title_ar, "sources": self.sources, "note_en": self.note_en, "note_ar": self.note_ar,
                "payer": self.payer}


def generic(request: DocRequest) -> Choice:
    """The generic triangle: what the router asked the paper for (today's standard when a family has no card)."""
    criteria = [{"key": k, "type": k, "en": CRITERIA[k].en, "ar": CRITERIA[k].ar, "evidence_en": "", "evidence_ar": "",
                 "document": request.doc_type} for k in request.look_for if k in CRITERIA]
    return Choice("generic", None, "generic", "The clinical triangle", "المثلث السريري", criteria,
                  [list(g) for g in request.groups])


def _matches(match: dict[str, Any], service_name: str, kind: str) -> bool:
    """Every group of `all` has one of its words in the name; none of `none` is (a neighbour: "CROWN LENGTHENING" is
    gum surgery, not a crown)."""
    name = f" {(service_name or '').upper()} "
    if match.get("kinds") and kind not in match["kinds"]:
        return False
    if any(w in name for w in match.get("none") or []):
        return False
    groups = match.get("all") or []
    return bool(groups) and all(any(w in name for w in words) for words in groups)


def _body(d: dict[str, Any]) -> dict[str, Any]:
    return {"criteria": d["criteria"], "groups": d["groups"], "sources": [], "note_en": DRAFT_NOTE,
            "note_ar": DRAFT_NOTE_AR}


def seed_library(sessions: sessionmaker[Session]) -> int:
    """The shared drafts (idempotent): a new card is added; a library card whose newest version is still the library's
    own draft gets a new draft version when the code's draft changed (so a server keeps up with revised drafts). A
    version a clinician approved or activated, an organization's card and a payer's condition are never touched."""
    made = 0
    with sessions() as db:
        have = {c.key: c for c in db.scalars(select(CriteriaCard).where(CriteriaCard.tenant_id.is_(None)))}
        for d in DRAFTS:
            if (card := have.get(d["key"])) is not None:
                latest = db.scalar(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id)
                                   .order_by(CriteriaCardVersion.number.desc()).limit(1))
                if latest is None or latest.status != "draft" or latest.author != LIBRARY:
                    continue
                old = latest.body or {}
                if (old.get("criteria"), old.get("groups"), card.match, card.title_en, card.title_ar) == (
                        d["criteria"], d["groups"], d["match"], d["title_en"], d["title_ar"]):
                    continue
                card.match, card.title_en, card.title_ar = d["match"], d["title_en"], d["title_ar"]
                db.add(CriteriaCardVersion(card_id=card.id, number=latest.number + 1, status="draft", author=LIBRARY,
                                           body=_body(d)))
                made += 1
                continue
            card = CriteriaCard(tenant_id=None, key=d["key"], title_en=d["title_en"], title_ar=d["title_ar"],
                                match=d["match"], created_by=LIBRARY)
            db.add(card)
            db.flush()
            db.add(CriteriaCardVersion(card_id=card.id, number=1, status="draft", author=LIBRARY, body=_body(d)))
            made += 1
        db.commit()
    return made


def _version(db: Session, card: CriteriaCard, active_only: bool) -> CriteriaCardVersion | None:
    rows = db.scalars(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id)
                      .order_by(CriteriaCardVersion.number.desc())).all()
    active = next((v for v in rows if v.status == "active"), None)
    if active is not None or active_only:
        return active
    return next((v for v in rows if v.status != "retired"), None)


def payer_conditions(db: Session, tenant: str, key: str, payer: str) -> list[dict[str, Any]]:
    return [{"id": p.id, "kind": p.kind, "text": p.text, "codes": list(p.codes or []), "source": p.source,
             "created_by": p.created_by}
            for p in db.scalars(select(PayerCriterion).where(
                PayerCriterion.tenant_id == tenant, PayerCriterion.card_key == key, PayerCriterion.payer == payer,
                PayerCriterion.active.is_(True)).order_by(PayerCriterion.id))]


def choose(db: Session, tenant: str, service_name: str, kind: str, payer: str, request: DocRequest,
           active_only: bool = True) -> Choice:
    """The card a denied line is read against (C32): the organization's own, then the library's, then the generic
    triangle. `active_only` False also takes a card's newest draft (the reviewer's shadow run only)."""
    cards = db.scalars(select(CriteriaCard).where(or_(CriteriaCard.tenant_id == tenant, CriteriaCard.tenant_id.is_(None)))
                       .order_by(CriteriaCard.tenant_id.is_(None), CriteriaCard.id)).all()
    for card in cards:  # the organization's cards sort first
        if not _matches(card.match or {}, service_name, kind):
            continue
        version = _version(db, card, active_only)
        if version is None:
            continue
        body = version.body or {}
        return Choice(card.key, version.number, version.status, card.title_en, card.title_ar,
                      list(body.get("criteria") or []), [list(g) for g in body.get("groups") or []],
                      list(body.get("sources") or []), body.get("note_en", ""), body.get("note_ar", ""),
                      payer_conditions(db, tenant, card.key, payer))
    choice = generic(request)
    choice.payer = payer_conditions(db, tenant, "generic", payer)
    return choice


# ---- the library's lifecycle (C31): draft -> approved (a named clinician) -> active ----------------------------------
class CardError(ValueError):
    """A change the card's lifecycle does not allow (the message says why)."""


def listing(db: Session, tenant: str) -> list[dict[str, Any]]:
    """The cards this organization sees: the shared library and its own, each with its versions' statuses."""
    out = []
    for card in db.scalars(select(CriteriaCard).where(or_(CriteriaCard.tenant_id == tenant, CriteriaCard.tenant_id.is_(None)))
                           .order_by(CriteriaCard.tenant_id.is_(None), CriteriaCard.key)):
        versions = db.scalars(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id)
                              .order_by(CriteriaCardVersion.number)).all()
        out.append({"key": card.key, "shared": card.tenant_id is None, "title_en": card.title_en,
                    "title_ar": card.title_ar, "match": card.match,
                    "versions": [_version_dict(v) for v in versions]})
    return out


def _version_dict(v: CriteriaCardVersion) -> dict[str, Any]:
    return {"number": v.number, "status": v.status, "body": v.body, "author": v.author,
            "clinical_reviewer": v.clinical_reviewer, "approved_by": v.approved_by, "approved_at": v.approved_at,
            "activated_at": v.activated_at, "created_at": v.created_at}


def card_row(db: Session, tenant: str, key: str) -> CriteriaCard:
    card = db.scalar(select(CriteriaCard).where(CriteriaCard.key == key, CriteriaCard.tenant_id == tenant))
    card = card or db.scalar(select(CriteriaCard).where(CriteriaCard.key == key, CriteriaCard.tenant_id.is_(None)))
    if card is None:
        raise LookupError(key)
    return card


def approve(db: Session, card: CriteriaCard, number: int, user: str, reviewer: str) -> CriteriaCardVersion:
    """A clinician approves a draft: their name is recorded, and the draft must cite its sources."""
    v = db.scalar(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id,
                                                    CriteriaCardVersion.number == number))
    if v is None:
        raise LookupError(f"{card.key}@{number}")
    if v.status != "draft":
        raise CardError(f"only a draft can be approved (this version is {v.status})")
    if not (reviewer or "").strip():
        raise CardError("the reviewing clinician's name is required")
    if not (v.body or {}).get("sources"):
        raise CardError("a card is approved only with its sources (title, edition, section, date read)")
    v.status, v.clinical_reviewer, v.approved_by, v.approved_at = "approved", reviewer.strip()[:200], user, datetime.now(UTC)
    return v


def activate(db: Session, card: CriteriaCard, number: int) -> CriteriaCardVersion:
    v = db.scalar(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id,
                                                    CriteriaCardVersion.number == number))
    if v is None:
        raise LookupError(f"{card.key}@{number}")
    if v.status != "approved":
        raise CardError(f"only an approved version can be activated (this version is {v.status})")
    for other in db.scalars(select(CriteriaCardVersion).where(CriteriaCardVersion.card_id == card.id,
                                                              CriteriaCardVersion.status == "active")):
        other.status = "retired"
    v.status, v.activated_at = "active", datetime.now(UTC)
    return v


def new_version(db: Session, card: CriteriaCard, body: dict[str, Any], user: str) -> CriteriaCardVersion:
    """A new draft of a card (its criteria, groups and sources), checked for shape."""
    criteria = body.get("criteria") or []
    keys = [c.get("key") for c in criteria]
    if not criteria or len(set(keys)) != len(keys):
        raise CardError("a card needs criteria with distinct keys")
    for c in criteria:
        if c.get("type") not in TYPES:
            raise CardError(f"{c.get('key')}: unknown criterion type {c.get('type')!r}")
    for g in body.get("groups") or []:
        if not g or any(k not in keys for k in g):
            raise CardError("every group lists criteria of the card")
    last = db.scalar(select(CriteriaCardVersion.number).where(CriteriaCardVersion.card_id == card.id)
                     .order_by(CriteriaCardVersion.number.desc()).limit(1)) or 0
    v = CriteriaCardVersion(card_id=card.id, number=last + 1, status="draft", author=user, body={
        "criteria": criteria, "groups": body.get("groups") or [[k] for k in keys],
        "sources": body.get("sources") or [], "note_en": body.get("note_en", ""), "note_ar": body.get("note_ar", "")})
    db.add(v)
    return v
