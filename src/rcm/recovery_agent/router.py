"""The document router: for a denied item that cannot be argued from what is on file, which ONE paper to ask for.

Stage 1 of the two-stage intake (docs/recovery_two_stage.md). A specialist never asks for "the medical file": they read
the denial code and the payer's note, look at what kind of service was cut and in what kind of visit, and ask for the one
paper that answers it. The same three facts decide here:

1. the payer's words: a note or information request that names a paper ("please attach the ECG") is answered with that
   paper, whatever the code;
2. the code (the official NPHIES adjudication-reason list): SE-1-1 vital signs, SE-1-2 history of present illness,
   SE-1-3 chief complaint, SE-1-4 physical examination, SE-1-5 past medical history, SE-1-6 investigation result, SE-1-8
   treatment plan, SE-1-9 quantity; BE-1-2 "service was not performed" asks for the proof the service was done; BE-1-4 /
   BE-1-5 with no approval on file ask for the approval notice;
3. for medical necessity (MN), the kind of service and of visit: an inpatient stay is argued with the discharge summary,
   a surgery with the operative report, an emergency with the emergency physician's note, an outpatient test or scan with
   the clinic note of that visit (with its vital signs), a medicine with the result or note showing why it was needed.
   For medical necessity a paper answers only when it says why THIS service was needed: a statement of need that names
   it, with a clinical reason (a red flag, an abnormal result, a treatment that failed) in that sentence or the one
   before, which is the agent's own standard (rcm.recovery_agent.reader); a complaint, a duration and an examination
   alone do not, nor does a reason written for another service of the claim.

Each request says why it is needed and what the agent will look for in it (`CRITERIA`), so stage 2 can tell a paper that
answers the payer from one that does not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from rcm.codes.sbs import catalog
from rcm.explain.nphies import reason_name
from rcm.localize.glossary import document_name
from rcm.recovery_agent.tools import CaseView, ItemView

ENCOUNTER_CLASS = {"outpatient": "AMB", "emergency": "EMER", "inpatient": "IMP"}  # NPHIES encounter classes
LAB, IMAGING, TEST, PROCEDURE, MEDICATION, CONSULTATION, DENTAL, OTHER = (
    "lab", "imaging", "test", "procedure", "medication", "consultation", "dental", "other")
DENTAL_CHAPTER = 6  # SBS V3 chapter 6: dental services
DENTAL_NAME = re.compile(r"\bDENT|TOOTH|TEETH|ROOT CANAL|\bRCT\b|PULPOTOMY|PULPECTOMY|PULP CAPPING|ENDODONT|PERIODONT|"
                         r"\bSCALING\b|ROOT PLANING|AMALGAM|COMPOSITE (RESTORATION|FILLING)|\bFILLING\b|PERIAPICAL|"
                         r"BITEWING|\bOPG\b|ORTHODONT|DENTURE|\bCROWN\b|\bBRIDGE\b|PROPHYLAXIS")
# reserve (restricted) antibiotics, which payers pay on proof of a bacterial infection (C25)
RESTRICTED_ANTIBIOTIC = re.compile(r"MEROPENEM|IMIPENEM|ERTAPENEM|DORIPENEM|VANCOMYCIN|TEICOPLANIN|LINEZOLID|"
                                   r"DAPTOMYCIN|COLISTIN|POLYMYXIN|TIGECYCLINE|PIPERACILLIN|TAZOBACTAM|CEFEPIME|"
                                   r"CEFTAZIDIME|AVIBACTAM|CEFTOLOZANE|CEFTAROLINE|AMIKACIN|AZTREONAM")
ICU_DAY = re.compile(r"\b(ICU|CCU|NICU|PICU|HDU|INTENSIVE|CRITICAL CARE)\b")
IMAGING_NAME = re.compile(r"\bMRI\b|\bCT\b|\bPET\b|X-?RAY|ULTRASOUND|\bU/?S\b|SCAN|MAMMO|DOPPLER|RADIOGRAPH|\bDEXA\b")
LAB_NAME = re.compile(r"\bLAB\b|\bTEST\b|\bCBC\b|HBA1C|LEVEL|PROFILE|PANEL|SERUM|CULTURE|URINE|BLOOD|ASSAY|ANTIBOD|"
                      r"ANTIGEN|\bTSH\b|VITAMIN|FERRITIN|CREATININE|GLUCOSE|LIPID|ELECTROLYTE|PCR\b")
TEST_NAME = re.compile(r"\bECG\b|\bEKG\b|\bEEG\b|\bEMG\b|ECHO|HOLTER|SPIROMETR|AUDIOMETR|ENDOSCOP|COLONOSCOP|STRESS TEST")
MEDICATION_NAME = re.compile(r"\bTAB(LET)?S?\b|\bCAP(SULE)?S?\b|SYRUP|\bINJ\b|INJECTION|\bAMP\b|VIAL|CREAM|OINTMENT|"
                             r"DROPS?\b|SPRAY|INHALER|\b\d+(?:\.\d+)?\s?(?:MG|ML|MCG|GM|IU)\b|SACHET|SUPPOSITOR")
CONSULTATION_NAME = re.compile(r"CONSULT|VISIT|FOLLOW[- ]?UP|ASSESSMENT")
PROCEDURE_NAME = re.compile(r"SURGERY|OPERATION|ECTOMY|OTOMY|OSTOMY|PLASTY|SCOPY|REPAIR|EXCISION|INCISION|BIOPSY|"
                            r"REMOVAL|INSERTION|REDUCTION|ARTHRO|SUTUR|DEBRIDEMENT|INJECTION OF|ANESTHESIA|ANAESTHESIA")


@dataclass(frozen=True)
class Criterion:
    key: str
    en: str
    ar: str


CRITERIA: dict[str, Criterion] = {c.key: c for c in (
    Criterion("complaint", "the presenting complaint", "الشكوى التي حضر بها المريض"),
    Criterion("duration", "when it started or how long it has lasted", "متى بدأت الشكوى أو مدتها"),
    Criterion("red_flags", "warning signs (red flags) that make the service urgent", "علامات الخطورة التي تجعل الخدمة لازمة"),
    Criterion("exam", "the examination findings", "نتائج الفحص السريري"),
    Criterion("vitals", "the vital signs", "العلامات الحيوية"),
    Criterion("results", "an abnormal or measured result that calls for the service", "نتيجة غير طبيعية أو مقاسة تستدعي الخدمة"),
    Criterion("failed_treatment", "treatment already tried and how it went", "العلاج الذي جُرِّب ونتيجته"),
    Criterion("indication", "why this service was needed (the finding, result or failed treatment that called for it)",
              "سبب الحاجة إلى هذه الخدمة (العَرَض أو النتيجة أو العلاج غير المجدي الذي استدعاها)"),
    Criterion("diagnosis", "the diagnosis the service answers", "التشخيص الذي تخدمه الخدمة"),
    Criterion("plan", "the treatment plan", "الخطة العلاجية"),
    Criterion("history", "the relevant past medical history", "التاريخ المرضي ذو الصلة"),
    Criterion("procedure_done", "the procedure as performed", "وصف الإجراء كما تم"),
    Criterion("admission", "why the patient was admitted and kept", "سبب التنويم واستمراره"),
    Criterion("service_named", "the service itself, named in the paper", "الخدمة نفسها مذكورة في المستند"),
    Criterion("approval_number", "the approval number", "رقم الموافقة"),
    Criterion("result_value", "the result itself", "النتيجة نفسها"),
    Criterion("quantity", "the quantity ordered", "الكمية المطلوبة"),
    Criterion("change", "a dose change, a new indication or an acute event since the last one",
              "تغيير في الجرعة أو استطباب جديد أو حالة حادة منذ المرة السابقة"),
    Criterion("acute_day", "for each denied day, why the patient still needed hospital care that day",
              "لكل يوم مرفوض، سبب حاجة المريض إلى البقاء في المستشفى ذلك اليوم"),
    # the specialty paths (C25-C27): a tooth and its finding, signs of a bacterial infection, intensive care that day
    Criterion("tooth", "the tooth treated, by its number", "السن المعالَج برقمه"),
    Criterion("dental_finding", "the clinical or X-ray finding on that tooth (caries depth, pulp, percussion, periapical "
              "lesion, pocket depth, fracture)", "الموجود السريري أو الشعاعي في ذلك السن (عمق التسوس، اللب، الألم عند "
              "الطرق، آفة الذروة، عمق الجيب اللثوي، الكسر)"),
    Criterion("infection", "signs of a bacterial infection (a culture that grew an organism, or fever with a raised white "
              "count, CRP or procalcitonin)", "دلائل عدوى بكتيرية (مزرعة نمت فيها جرثومة، أو حمى مع ارتفاع كريات الدم "
              "البيضاء أو CRP أو البروكالسيتونين)"),
    Criterion("icu_care", "for each denied day, the intensive care given that day (a drug to support blood pressure, "
              "breathing support, a titrated infusion, hourly neurological checks)", "لكل يوم مرفوض، الرعاية المركزة "
              "التي قُدِّمت ذلك اليوم (دواء لدعم ضغط الدم، دعم التنفس، تسريب يُعاير، فحص عصبي كل ساعة)"),
)}


@dataclass(frozen=True)
class DocRequest:
    """One paper to ask for: what it is, why, and what in it answers the payer. `groups`: the paper answers the
    payer when every group has at least one of its criteria."""

    doc_type: str
    why_en: str
    why_ar: str
    groups: tuple[tuple[str, ...], ...]
    named_by_payer: bool = False
    alternatives: tuple[str, ...] = field(default_factory=tuple)  # other papers that answer the same question
    extras: tuple[str, ...] = field(default_factory=tuple)  # quoted when the paper has them, not required
    # the inpatient days path (C27): the denied days of the stay, (day number, ISO date), whose notes are asked for
    days: tuple[tuple[int, str], ...] = field(default_factory=tuple)

    @property
    def look_for(self) -> list[str]:
        return list(dict.fromkeys([*(k for g in self.groups for k in g), *self.extras]))

    def label(self, lang: str = "en") -> str:
        names = [document_name(self.doc_type, lang), *(document_name(a, lang) for a in self.alternatives)]
        joined = (" أو " if lang == "ar" else " or ").join(names)
        return f"ارفع {joined} فقط" if lang == "ar" else f"Upload the {joined} only"

    def as_dict(self) -> dict:
        return {"doc_type": self.doc_type, "alternatives": list(self.alternatives), "named_by_payer": self.named_by_payer,
                "label_en": self.label("en"), "label_ar": self.label("ar"), "why_en": self.why_en, "why_ar": self.why_ar,
                "look_for": [{"key": k, "en": CRITERIA[k].en, "ar": CRITERIA[k].ar,
                              "required": any(k in g for g in self.groups)} for k in self.look_for],
                "groups": [list(g) for g in self.groups], "extras": list(self.extras),
                "days": [{"day": n, "date": d} for n, d in self.days]}


# a paper the payer names in its note or request (English or Arabic) -> document type
NAMED = (
    (re.compile(r"\bECG\b|\bEKG\b|electrocardiogra|تخطيط (ال)?قلب", re.I), "ecg"),
    (re.compile(r"operati(ve|on) (report|note)|procedure (report|note)|surgical (report|note)|تقرير (ال)?عملية", re.I),
     "operative_report"),
    (re.compile(r"discharge summary|ملخص (ال)?خروج", re.I), "discharge_summary"),
    (re.compile(r"vital signs?|vitals\b|العلامات الحيوية", re.I), "vital_signs"),
    (re.compile(r"radiolog|imaging|x-?ray (report|film)|\bCT\b|\bMRI\b|ultrasound report|تقرير (ال)?أشعة|الاشعة|الأشعة",
                re.I), "radiology_report"),
    (re.compile(r"\blab(oratory)?\b|investigation results?|test results?|تحاليل|التحليل|نتيجة (ال)?تحليل|المختبر", re.I),
     "lab_result"),
    (re.compile(r"pre-?auth|prior auth|approval (notice|letter|response)|الموافقة المسبقة", re.I), "prior_auth_response"),
    (re.compile(r"prescription|وصفة", re.I), "prescription"),
    (re.compile(r"treatment plan|خطة (ال)?علاج", re.I), "treatment_plan"),
    (re.compile(r"progress note|clinical notes?|physician notes?|doctor'?s notes?|medical report|clinic note|"
                r"ملاحظات (ال)?طبيب|تقرير طبي|التقرير الطبي", re.I), "opd_note"),
)
# what each paper is read for when the payer named it (no code says more)
NAMED_GROUPS: dict[str, tuple[tuple[str, ...], ...]] = {
    "ecg": (("result_value",),), "operative_report": (("procedure_done",), ("indication", "diagnosis")),
    "discharge_summary": (("admission",), ("diagnosis", "plan")), "vital_signs": (("vitals",),),
    "radiology_report": (("result_value",),), "lab_result": (("result_value", "results"),),
    "prior_auth_response": (("approval_number",), ("service_named",)), "prescription": (("quantity", "service_named"),),
    "treatment_plan": (("plan",),), "opd_note": (("complaint", "indication"), ("exam", "results", "vitals")),
}
# SE codes: the official name of each says which element was missing (NPHIES adjudication-reason CodeSystem)
SE_ELEMENT: dict[str, tuple[str, tuple[tuple[str, ...], ...]]] = {
    "SE-1-1": ("vital_signs", (("vitals",),)),
    "SE-1-2": ("opd_note", (("complaint",), ("duration",))),
    "SE-1-3": ("opd_note", (("complaint",),)),
    "SE-1-4": ("opd_note", (("exam",),)),
    "SE-1-5": ("opd_note", (("history",),)),
    "SE-1-8": ("treatment_plan", (("plan",),)),
    "SE-1-9": ("prescription", (("quantity",),)),
}


def iso(text: str) -> str:
    """A Latin run (a service name, a title, a quote) inside an Arabic sentence, isolated so it keeps its own direction
    (Unicode FSI ... PDI, as the web's Arabic messages do)."""
    return f"\u2068{text}\u2069" if text else text


def service_kind(item: ItemView) -> str:
    """lab | imaging | test | procedure | medication | consultation | dental | other, from the SBS chapter when the code
    is known (20 imaging, 21 laboratory, 19 other diagnostic tests, 6 dental, 1-18 procedures), else from the category
    and the name."""
    entry = catalog().get(item.sbs_code) if item.sbs_code else None
    chapter = entry.get("chapter") if entry else None
    if chapter == 20:
        return IMAGING
    if chapter == 21:
        return LAB
    if chapter == 19:
        return TEST
    if chapter == DENTAL_CHAPTER:
        return DENTAL
    if isinstance(chapter, int) and 1 <= chapter <= 18:
        return PROCEDURE
    category, name = (item.service_category or "").upper(), (item.service_name or "").upper()
    if "DENT" in category or DENTAL_NAME.search(name):
        return DENTAL
    if "PHARM" in category or MEDICATION_NAME.search(name):
        return MEDICATION
    if "RADIOL" in category or IMAGING_NAME.search(name):
        return IMAGING
    if TEST_NAME.search(name):
        return TEST
    if "LAB" in category or "INVESTIG" in category or LAB_NAME.search(name):
        return LAB
    if CONSULTATION_NAME.search(name):
        return CONSULTATION
    if PROCEDURE_NAME.search(name) or "PROCED" in category or "SURG" in category:
        return PROCEDURE
    return OTHER


def encounter_class(case: CaseView) -> str:
    return ENCOUNTER_CLASS.get((case.encounter_type or "").lower(), "AMB")


def named_by_payer(*texts: str | None) -> str | None:
    """The paper the payer's own words ask for, if they name one."""
    joined = " ".join(t for t in texts if t)
    return next((doc for rx, doc in NAMED if rx.search(joined)), None)


def _service(item: ItemView) -> str:
    return f"{item.service_code} {item.service_name}".strip()


def request_for(code: str | None, item: ItemView, case: CaseView, remark: str = "", info_request: str | None = None,
                approval_on_file: bool = True) -> DocRequest | None:
    """The one paper that answers this denial, or None when no paper is needed (or none would help)."""
    kind, enc = service_kind(item), encounter_class(case)
    meaning_en = reason_name(code, "en") or (code or "the denial")
    meaning_ar = reason_name(code, "ar") or (code or "الرفض")
    named = named_by_payer(info_request, remark)
    if named is not None:
        return DocRequest(named, f"The payer's own note asks for it: \"{(info_request or remark).strip()[:200]}\".",
                          f"طلبته شركة التأمين نصًا في ملاحظتها: «{iso((info_request or remark).strip()[:200])}».",
                          NAMED_GROUPS.get(named, (("service_named", "result_value"),)), named_by_payer=True)
    if code is None:
        return None
    if code in SE_ELEMENT:
        doc, groups = SE_ELEMENT[code]
        return DocRequest(doc, f"{code}: {meaning_en}. The paper that records it for this visit answers the payer.",
                          f"{code}: {meaning_ar}. المستند الذي يسجّل ذلك لهذه الزيارة هو ما يرد على شركة التأمين.", groups)
    if code == "SE-1-6":  # an investigation result: the result of the service itself
        name = item.service_name.upper()
        doc = "radiology_report" if kind == IMAGING else "ecg" if re.search(r"\bECG\b|\bEKG\b", name) else "lab_result"
        return DocRequest(doc, f"{code}: {meaning_en}. The result of {_service(item)} answers it.",
                          f"{code}: {meaning_ar}. نتيجة {iso(_service(item))} هي ما يرد عليه.", (("result_value", "results"),))
    if code == "BE-1-2":  # service not performed: the proof it was performed
        doc = {PROCEDURE: "operative_report", LAB: "lab_result", IMAGING: "radiology_report", TEST: "lab_result",
               MEDICATION: "dispensing_record", DENTAL: "dental_chart"}.get(kind, "opd_note")
        proof: tuple[tuple[str, ...], ...] = ((("procedure_done",), ("service_named",)) if doc == "operative_report"
                                              else (("service_named",), ("result_value", "plan", "exam")))
        return DocRequest(doc, f"{code}: {meaning_en}. The paper that shows {_service(item)} was done proves it.",
                          f"{code}: {meaning_ar}. المستند الذي يثبت تنفيذ {iso(_service(item))} هو الدليل.", proof)
    if code in ("BE-1-4", "BE-1-5", "AD-2-6") and not approval_on_file:
        return DocRequest("prior_auth_response", f"{code}: {meaning_en}. No approval for this service is on file; its "
                          "notice shows the number, the approved service and the dates.",
                          f"{code}: {meaning_ar}. لا توجد موافقة لهذه الخدمة في الملف؛ إشعارها يبيّن الرقم والخدمة "
                          "الموافق عليها والتواريخ.", (("approval_number",), ("service_named",)))
    if code.startswith("MN"):
        return _days(code, item, case, enc, meaning_en, meaning_ar) or _necessity(code, item, kind, enc, meaning_en,
                                                                                  meaning_ar)
    if code == "CV-4-3":  # more than the prescription: the prescription shows what it covers (C25)
        return DocRequest("prescription", f"{code}: {meaning_en}. The prescription shows the dose, how often and for how "
                          "long; what it covers is compared with the quantity claimed.",
                          f"{code}: {meaning_ar}. تبيّن الوصفة الجرعة وعدد المرات والمدة، ويُقارن ما تغطيه بالكمية المطالب بها.",
                          (("quantity",),))
    if code in ("CV-3-2", "CV-4-8"):  # too frequent / refilled too soon: only a change since the last one answers it
        doc = "prescription" if kind == MEDICATION else "opd_note"
        return DocRequest(doc, f"{code}: {meaning_en}. Only a change since the last one answers it: a dose change, a new "
                          "indication or an acute event, written in this visit's note.",
                          f"{code}: {meaning_ar}. لا يرد عليه إلا تغيير منذ المرة السابقة: تعديل الجرعة أو استطباب جديد أو "
                          "حالة حادة، مكتوب في ملاحظة هذه الزيارة.", (("change",),))
    if code == "CV-1-5":  # urgency criteria not met: the emergency triage record shows why it was urgent
        return DocRequest("er_note", f"{code}: {meaning_en}. The emergency triage record (triage level, vital signs, "
                          "presenting complaint) shows why it was urgent.",
                          f"{code}: {meaning_ar}. سجل الفرز في الطوارئ (مستوى الفرز والعلامات الحيوية والشكوى) يبيّن سبب "
                          "الاستعجال.", (("vitals", "red_flags"), ("complaint",)))
    if code == "CV-1-9":  # a follow-up visit: this visit's note shows a new complaint
        return DocRequest("opd_note", f"{code}: {meaning_en}. This visit's note shows whether the complaint was new.",
                          f"{code}: {meaning_ar}. ملاحظة هذه الزيارة تبيّن إن كانت الشكوى جديدة.", (("complaint",), ("duration",)))
    return None


def _days(code: str, item: ItemView, case: CaseView, enc: str, meaning_en: str, meaning_ar: str) -> DocRequest | None:
    """Days of a stay cut (C27): the notes of the denied days only, argued day by day."""
    # imported here: the days path reads papers with the sufficiency gate, which imports this module
    from rcm.recovery_agent import days as stay

    if enc != "IMP" or not stay.is_bed_day(item.service_category, item.service_name):
        return None
    cut = stay.denied_days(case.service_date, item.quantity, item.last.get("approved_qty") if item.decisions else None,
                           item.details)
    if not cut:
        return None
    listed_en = ", ".join(f"day {d.number} ({d.on.isoformat()})" for d in cut)
    listed_ar = "، ".join(f"اليوم {d.number} ({d.on.isoformat()})" for d in cut)
    if ICU_DAY.search(f"{item.service_category or ''} {item.service_name or ''}".upper()):  # an ICU day needs ICU care
        return DocRequest("daily_notes", f"{code}: {meaning_en}. An intensive-care day is argued by the intensive care "
                          f"given that day (not by ward care), day by day: the ICU notes and charts of {listed_en}.",
                          f"{code}: {meaning_ar}. يُرد على يوم العناية المركزة بالرعاية المركزة التي قُدِّمت فيه (لا برعاية "
                          f"الجناح)، يومًا بيوم: ملاحظات العناية المركزة وسجلاتها لـ {listed_ar}.", (("icu_care",),),
                          days=tuple((d.number, d.on.isoformat()) for d in cut))
    return DocRequest("daily_notes", f"{code}: {meaning_en}. Only the denied days are argued, day by day: the progress "
                      f"notes, vital signs and medication record of {listed_en}.",
                      f"{code}: {meaning_ar}. يُرد على الأيام المرفوضة فقط، يومًا بيوم: ملاحظات التقدم والعلامات الحيوية "
                      f"وسجل الأدوية لـ {listed_ar}.", (("acute_day",),), days=tuple((d.number, d.on.isoformat()) for d in cut))


def _necessity(code: str, item: ItemView, kind: str, enc: str, meaning_en: str, meaning_ar: str) -> DocRequest:
    """For medical necessity the paper answers only when it says why THIS service was needed (a statement of need that
    names it, with a clinical reason: the agent's own standard, rcm.recovery_agent.reader); scans, procedures and
    emergencies also need the examination. The rest (complaint, duration, red flags, results, a failed treatment) is
    quoted when it is there."""
    service = _service(item)
    service_ar = iso(service)
    extras = ("complaint", "duration", "red_flags", "results", "failed_treatment", "exam", "vitals", "diagnosis")
    if kind == MEDICATION and RESTRICTED_ANTIBIOTIC.search(item.service_name.upper()):  # C25 (inpatient too)
        return DocRequest("lab_result", f"{code}: {meaning_en}. A reserve antibiotic is paid on proof of a bacterial "
                          "infection: the culture result, or the note with the fever and the raised white count or CRP.",
                          f"{code}: {meaning_ar}. يُدفع المضاد الحيوي المقيَّد عند ثبوت عدوى بكتيرية: نتيجة المزرعة، أو "
                          "الملاحظة التي تذكر الحمى وارتفاع كريات الدم البيضاء أو CRP.", (("infection",),),
                          alternatives=("opd_note",), extras=("indication", "vitals", "failed_treatment", "results"))
    if enc == "IMP":
        return DocRequest("discharge_summary", f"{code}: {meaning_en}. For an inpatient stay the discharge summary shows "
                          f"why the patient needed {service}.", f"{code}: {meaning_ar}. في التنويم يبيّن ملخص الخروج سبب "
                          f"حاجة المريض إلى {service_ar}.", (("admission",), ("indication",)), extras=extras)
    if kind == DENTAL:  # C26: the tooth and what was found on it, from the dental chart or its X-ray report
        return DocRequest("dental_chart", f"{code}: {meaning_en}. For {service} the dental chart of that visit (or the "
                          "X-ray report of the tooth) shows the tooth by its number and the finding that called for it.",
                          f"{code}: {meaning_ar}. لـ {service_ar} يبيّن سجل الأسنان في تلك الزيارة (أو تقرير أشعة السن) رقم "
                          "السن والموجود الذي استدعى العلاج.", (("tooth",), ("dental_finding",)),
                          alternatives=("radiology_report",), extras=("indication", "complaint", "duration", "exam"))
    if kind == PROCEDURE:
        return DocRequest("operative_report", f"{code}: {meaning_en}. For a procedure the operative report (or, for a "
                          "clinic procedure, the doctor's note) shows why it was needed.",
                          f"{code}: {meaning_ar}. في الإجراءات يبيّن تقرير العملية (أو ملاحظة الطبيب لإجراءات العيادة) "
                          "سبب الحاجة إليه.", (("indication",),), alternatives=("opd_note",),
                          extras=(*extras, "procedure_done"))
    if enc == "EMER":
        return DocRequest("er_note", f"{code}: {meaning_en}. In an emergency the emergency physician's note shows the "
                          f"findings that called for {service}.", f"{code}: {meaning_ar}. في الطوارئ تبيّن ملاحظة طبيب "
                          f"الطوارئ ما استدعى {service_ar}.", (("indication",), ("exam", "vitals")), extras=extras)
    if kind == MEDICATION:
        return DocRequest("lab_result", f"{code}: {meaning_en}. For a medicine, the result or the note showing why it "
                          "was needed (for example a first treatment that did not work) answers it.",
                          f"{code}: {meaning_ar}. في الأدوية تُثبت الحاجة نتيجةُ التحليل أو ملاحظةٌ تبيّن السبب "
                          "(مثل علاج أول لم ينجح).", (("indication",),), alternatives=("opd_note",), extras=extras)
    groups: tuple[tuple[str, ...], ...] = (("indication",), ("exam", "vitals")) if kind == IMAGING else (("indication",),)
    return DocRequest("opd_note", f"{code}: {meaning_en}. For {service} in the clinic, the doctor's note of that visit "
                      "(with its vital signs) shows why it was ordered; earlier reports are not needed.",
                      f"{code}: {meaning_ar}. لـ {service_ar} في العيادة تبيّن ملاحظة الطبيب في تلك الزيارة (مع العلامات "
                      "الحيوية) سبب الطلب؛ ولا حاجة لتقارير سابقة.", groups, extras=extras)


ON_FILE = {  # documents of the claims world / uploads that count as the requested paper
    "opd_note": {"opd_note", "clinical_note", "medical_report"}, "er_note": {"er_note", "triage_note", "clinical_note"},
    "vital_signs": {"vital_signs", "clinical_note", "triage_note"}, "lab_result": {"lab_result"},
    "radiology_report": {"radiology_report"}, "operative_report": {"operative_report", "medical_report"},
    "discharge_summary": {"discharge_summary"}, "treatment_plan": {"treatment_plan"},
    "prior_auth_response": {"prior_auth_response"}, "ecg": {"ecg"}, "prescription": {"prescription"},
    "dispensing_record": {"dispensing_record"}, "dental_chart": {"dental_chart"},
}


def on_file(request: DocRequest, case: CaseView) -> list:
    """The claim's documents that are the requested paper (or one of its alternatives)."""
    kinds = set().union(*(ON_FILE.get(d, {d}) for d in (request.doc_type, *request.alternatives)))
    return [d for d in case.documents if d.doc_type in kinds and any((s.get("text") or "").strip() for s in d.sections)]
