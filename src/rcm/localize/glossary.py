"""Hand-checked Arabic names. They win over machine translation, which gets brand names and department names wrong.

Keys are matched with `normalize_key` (case, spacing and punctuation do not matter). Extend a table by adding a line;
a name that is not here is machine translated once and remembered (see translator.NameLocalizer). Hospitals prefix a
department with the branch's city and suffix it with "clinic", "dept" or a nursing unit ("JEDDAH ER - NU"), so
`arabic_name` also tries the name without them and keeps the city in Arabic.
"""

from __future__ import annotations

from rcm.data.name_mapping import normalize_key

PAYERS = {
    "AL RAJHI": "الراجحي", "TAWUNIYA": "التعاونية", "NCCI": "التعاونية", "BUPA": "بوبا العربية", "MEDGULF": "ميدغلف",
    "ARAMCO": "أرامكو", "ARABIAN SHIELD": "الدرع العربي", "GLOBEMED": "جلوب ميد", "GOSI": "المؤسسة العامة للتأمينات الاجتماعية",
    "TRADE UNION": "الاتحاد التجاري", "GULF UNION": "الاتحاد الخليجي", "ASICO": "أسيكو", "MOH": "وزارة الصحة", "AXA": "أكسا",
    "GULF INSURANCE GROUP": "مجموعة الخليج للتأمين", "SAUDI NEXTCARE": "نكست كير السعودية", "TOTAL CARE": "توتال كير",
    "EXPENSE ACCOUNT": "حساب المصروفات", "DIRECT ACCOUNT": "حساب مباشر", "CHARITY": "حساب خيري",
    "RED CRESCENT / EMERGENCY": "الهلال الأحمر / الطوارئ", "SAUDI ARABIAN AIRLINES": "الخطوط الجوية العربية السعودية",
    "SAUDI ARABIAN COOPERATIVE": "العربية السعودية للتأمين التعاوني", "SAICO": "العربية السعودية للتأمين التعاوني",
    "MALATH COOPERATIVE INSURANCE AND REINSURANCE COMPANY": "ملاذ للتأمين", "MALATH": "ملاذ للتأمين", "WALAA": "ولاء للتأمين",
    "SALAMA": "سلامة للتأمين", "ALLIANZ SAUDI FRANSI": "أليانز السعودي الفرنسي", "BURUJ": "بروج للتأمين",
    "AMANA": "أمانة للتأمين", "PRINCE CATEGORY": "فئة الأمراء", "STAFF ACCOUNT": "حساب الموظفين",
    "PERSONAL ACCOUNT": "حساب شخصي", "PERSONNAL ACCOUNT": "حساب شخصي",
}
SERVICE_CATEGORIES = {
    "INVESTIGATIONS": "الفحوصات", "PHARMACY": "الصيدلية", "OTHER PROCEDURES": "إجراءات أخرى", "CONSULTATION": "الاستشارات",
    "CONSULTATIONS": "الاستشارات", "RADIOLOGY": "الأشعة", "LABORATORY": "المختبر", "PROCEDURES": "الإجراءات", "DENTAL": "الأسنان",
}
DEPARTMENTS = {
    "INTERNAL MEDICINE": "الباطنة", "PEDIATRICS": "الأطفال", "PAEDIATRICS": "الأطفال", "OBSTETRICS AND GYNECOLOGY": "النساء والولادة",
    "OBSTETRICS GYNECOLOGY": "النساء والولادة", "OB GYN": "النساء والولادة", "CARDIOLOGY": "القلب", "ORTHOPEDICS": "العظام",
    "ORTHOPAEDICS": "العظام", "DERMATOLOGY": "الجلدية", "E N T": "الأنف والأذن والحنجرة", "ENT": "الأنف والأذن والحنجرة",
    "OPHTHALMOLOGY": "العيون", "PSYCHIATRY": "الطب النفسي", "RADIOLOGY": "الأشعة", "EMERGENCY": "الطوارئ", "UROLOGY": "المسالك البولية",
    "NEUROLOGY": "المخ والأعصاب", "ENDOCRINOLOGY": "الغدد الصماء", "GASTROENTEROLOGY": "الجهاز الهضمي", "DENTAL": "الأسنان",
    "GENERAL SURGERY": "الجراحة العامة", "FAMILY MEDICINE": "طب الأسرة", "NEPHROLOGY": "الكلى", "PULMONOLOGY": "الأمراض الصدرية",
    "ONCOLOGY": "الأورام", "PHYSIOTHERAPY": "العلاج الطبيعي", "NUTRITION": "التغذية", "GENERAL PRACTICE": "الطب العام",
    "GENERAL PRACTITIONER": "الطب العام", "LABORATORY": "المختبر", "PHARMACY": "الصيدلية",
    # spellings seen in hospital exports (typos included: they are how the names arrive)
    "OBSTETRICS & GYNE": "النساء والولادة", "OB & GYNE": "النساء والولادة", "OBS & GYNE": "النساء والولادة",
    "OB AND GYNECOLOGY": "النساء والولادة", "OBSTETRICS & GYNECOLOGY": "النساء والولادة", "GYNECOLOGY": "أمراض النساء",
    "OBSTETRICS": "التوليد", "ORTHOPAEDIC": "العظام", "ORTHOPEDIC": "العظام", "ENDOCRAINOLOGY": "الغدد الصماء",
    "RHEUMATOLOGY": "الروماتيزم", "EMERGENCY ROOM": "الطوارئ", "ER": "الطوارئ",
    "DENTAL & MAXILLOFACIAL": "الأسنان والوجه والفكين", "DENTAL AND MAXILLOFACIAL": "الأسنان والوجه والفكين",
    "PEDIATRIC": "الأطفال", "ONCOLOGY/NUCLEAR MED": "الأورام والطب النووي", "NUCLEAR MEDICINE": "الطب النووي",
    "ENDOSCOPY": "المناظير", "OPTHALMOLOGY": "العيون", "SURGERY": "الجراحة", "NEUROSURGERY": "جراحة المخ والأعصاب",
    "VASCULAR SURGERY": "جراحة الأوعية الدموية", "ORAL AND MAXILLOFACIAL SURGERY": "جراحة الفم والوجه والفكين",
    "CMO OFFICE": "مكتب المدير الطبي", "HOME CARE": "الرعاية المنزلية", "PULMONARY AND RESPIRATORY": "الأمراض الصدرية والتنفسية",
    "PAIN MANAGEMENT": "علاج الألم", "PLASTIC SURGERY": "جراحة التجميل", "CARDIO THORACIC SURGERY": "جراحة القلب والصدر",
    "CARDIOTHORACIC": "جراحة القلب والصدر", "CARDIOTHORACIC SURGERY": "جراحة القلب والصدر", "COMPUTER": "الحاسب الآلي",
    "NEWBORN I.C.U.": "العناية المركزة لحديثي الولادة", "NICU": "العناية المركزة لحديثي الولادة",
    "PEDIATRIC SURGERY": "جراحة الأطفال", "PAEDIATRICS/SUG": "جراحة الأطفال",
    "EXT. SERV/EXT. DOCTO": "خدمات وأطباء من خارج المنشأة", "SPEECH": "التخاطب", "MEDICAL IMAGING": "الأشعة",
    "X-RAY": "الأشعة", "GEN. INT. MEDICINE": "الباطنة العامة", "NEURO SCIENCE": "علوم الأعصاب", "DIABETIC FOOT": "القدم السكرية",
    "NEWBORN": "حديثو الولادة", "ANAESTHESIA": "التخدير", "ANESTHESIA": "التخدير", "BARIATRIC SURGERY": "جراحة السمنة",
    "INTENSIVE CARE UNIT": "العناية المركزة", "INTENSIVE CARE": "العناية المركزة", "ICU": "العناية المركزة",
    "COMPLEMENTARY MEDICINE": "الطب التكميلي", "AUDIOLOGY": "السمعيات", "CLINICAL NUTRITION": "التغذية العلاجية",
    "NURSING ADMINISTRN": "إدارة التمريض", "NURSING ADMINISTRATION": "إدارة التمريض",
    "NEPHROLOGY AND HEMODIALYSIS": "الكلى والغسيل الكلوي", "REVENUE CYCLE MANAGEMENT": "إدارة دورة الإيرادات",
    "CUSTOMER SERVICES": "خدمة العملاء", "AMBULATORY": "الرعاية الخارجية", "OUTPATIENT": "العيادات الخارجية",
    "DELIVERY ROOM": "غرفة الولادة", "OR": "غرفة العمليات", "CENTRAL STERILE SUPP": "التعقيم المركزي",
}
CITIES = {
    "JEDDAH": "جدة", "RIYADH": "الرياض", "MAKKAH": "مكة", "MADINAH": "المدينة", "ASEER": "عسير", "HAIL": "حائل",
    "DAMMAM": "الدمام", "KHOBAR": "الخبر", "TABUK": "تبوك", "QASSIM": "القصيم", "JAZAN": "جازان", "TAIF": "الطائف",
}
UNIT_WORDS = ("NU", "CLINIC", "CLINICS", "DEPT", "DEPARTMENT", "SECTION")  # dropped from the end of a department name
DOCUMENT_TYPES = {  # document type -> (English, Arabic), as a letter or a check names it
    "clinical_note": ("clinic visit note", "ملاحظات الطبيب في الزيارة"),
    "medical_report": ("medical report", "التقرير الطبي"),
    "lab_result": ("laboratory results", "نتائج التحاليل"),
    "radiology_report": ("radiology report", "تقرير الأشعة"),
    "treatment_plan": ("treatment plan", "خطة العلاج"),
    "triage_note": ("emergency triage note", "ملاحظة الفرز في الطوارئ"),
    # what the recovery agent asks for by name (rcm.recovery_agent.router): one paper, not the whole record
    "opd_note": ("outpatient progress note of the visit", "ملاحظة الطبيب في العيادة لتاريخ الزيارة"),
    "er_note": ("emergency physician note", "ملاحظة طبيب الطوارئ"),
    "vital_signs": ("vital signs record", "سجل العلامات الحيوية"),
    "operative_report": ("operative / procedure report", "تقرير العملية أو الإجراء"),
    "discharge_summary": ("discharge summary", "ملخص الخروج"),
    "prior_auth_response": ("prior authorization response", "إشعار الموافقة المسبقة"),
    "ecg": ("ECG tracing and report", "تخطيط القلب وتقريره"),
    "prescription": ("prescription", "الوصفة الطبية"),
    "dispensing_record": ("pharmacy dispensing record", "سجل صرف الصيدلية"),
    "dental_chart": ("dental chart and X-ray report of the tooth", "سجل الأسنان وتقرير أشعة السن"),
    "contract": ("payer contract (prices and exclusions)", "عقد شركة التأمين (الأسعار والاستثناءات)"),
    "daily_notes": ("progress notes, vital signs and medication record of the denied days",
                    "ملاحظات التقدم والعلامات الحيوية وسجل الأدوية للأيام المرفوضة"),
    "addendum": ("addendum (late entry) to the visit note", "ملحق (قيد لاحق) لملاحظة الزيارة"),
}


def _normalized(*tables: dict[str, str]) -> dict[str, str]:
    merged: dict[str, str] = {}
    for table in tables:
        for name, arabic in table.items():
            merged[normalize_key(name)] = arabic
    return merged


GLOSSARY_AR = _normalized(PAYERS, SERVICE_CATEGORIES, DEPARTMENTS)
_CITIES = _normalized(CITIES)


def arabic_name(name: object) -> str | None:
    """The hand-checked Arabic of a payer, department or category name, or None. A department listed only without its
    city prefix or its unit suffix is found too; the city stays, in Arabic ("JEDDAH ER - NU" -> "الطوارئ (جدة)")."""
    key = normalize_key(name)
    if not key:
        return None
    if key in GLOSSARY_AR:
        return GLOSSARY_AR[key]
    words = key.split()
    city = None
    if len(words) > 1 and words[0] in _CITIES:
        city, words = _CITIES[words[0]], words[1:]
    while len(words) > 1 and words[-1] in UNIT_WORDS:
        words = words[:-1]
    core = GLOSSARY_AR.get(" ".join(words))
    if core is None:
        return None
    return f"{core} ({city})" if city else core


def document_name(doc_type: str, lang: str = "en") -> str:
    """How a person names a document type ("lab_result" -> "laboratory results" / "نتائج التحاليل")."""
    en, ar = DOCUMENT_TYPES.get(doc_type, (doc_type.replace("_", " "), ""))
    return (ar or en) if lang == "ar" else en
