"""Hand-checked Arabic names. They win over machine translation, which gets brand names and department names wrong.

Keys are matched with `normalize_key` (case, spacing and punctuation do not matter). Extend a table by adding a line;
a name that is not here is machine translated once and remembered (see translator.NameLocalizer).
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
}


def _normalized(*tables: dict[str, str]) -> dict[str, str]:
    merged: dict[str, str] = {}
    for table in tables:
        for name, arabic in table.items():
            merged[normalize_key(name)] = arabic
    return merged


GLOSSARY_AR = _normalized(PAYERS, SERVICE_CATEGORIES, DEPARTMENTS)
