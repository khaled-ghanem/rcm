"""The two-stage intake's test bench: denied lines built to cover every bucket and path, each with the answer a denial
specialist would give, and the papers a person would upload for them, each with the reading it should get.

    python -m rcm.recovery_agent.evaluation.bench --tenant sandbox --write [--report docs/reports/intake_evaluation.md]

`write_bench` puts the cases into a synthetic tenant (claims `SAMPLE-..`, members `SAMPLE-M..`, dated from today so
their deadlines are live and they head each bucket); the demo's nightly reset writes them after the world.
`run_bench` sorts them with the tenant's own triage and reads every paper the way an upload is read (the PDF, the
Word file, the scan), then compares with the expected answers. The cases are designed: passing them says the agent
does what a specialist would on these situations, not how often real denials look like them (that needs real
denials and a specialist's labels).
"""

from __future__ import annotations

import argparse
import io
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.db.models import Tenant
from rcm.db.world_models import (
    ORIGIN_SYNTHETIC,
    ORIGIN_UPLOADED,
    Claim,
    ClaimDecision,
    ClaimDocument,
    ClaimItem,
    Member,
    PriorAuthorization,
)
from rcm.localize.glossary import document_name
from rcm.recovery_agent import extract
from rcm.recovery_agent.triage import TriageService
from rcm.world.kb import SANDBOX_NAME, SandboxConflict, origins

PREFIX = "SAMPLE-"
ENOUGH, NOT_ENOUGH, UNREADABLE = "enough", "not_enough", "unreadable"
PDF, DOCX, TXT, SCAN = "pdf", "docx", "txt", "scan"
CONTENT_TYPES = {PDF: "application/pdf", SCAN: "application/pdf", TXT: "text/plain; charset=utf-8",
                 DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
SUFFIX = {PDF: ".pdf", SCAN: ".pdf", TXT: ".txt", DOCX: ".docx"}


@dataclass(frozen=True)
class Paper:
    key: str
    kind: str  # pdf | docx | txt | scan
    title_en: str
    title_ar: str
    text: str
    expected: str  # enough | not_enough | unreadable
    pa_ref: str | None = None  # an approval notice: the number the correction must carry

    @property
    def filename(self) -> str:
        return f"{self.key}{SUFFIX[self.kind]}"


@dataclass(frozen=True)
class Line:
    code: str
    name: str
    category: str
    price: float
    quantity: float = 1
    outcome: str = "denied"  # denied | approved
    reasons: tuple[str, ...] = ()
    remark: str = ""


@dataclass(frozen=True)
class Case:
    """One denied line (item 1 of claim SAMPLE-<n>) and what a specialist would do with it."""

    key: str
    title_en: str
    title_ar: str
    lesson_en: str
    lesson_ar: str
    payer: str
    encounter: str  # outpatient | emergency | inpatient
    department: str
    lines: tuple[Line, ...]
    bucket: str
    pathway: str
    doc_type: str | None = None
    diagnoses: tuple[str, ...] = ()
    on_file: str | None = None  # a clinical note already on file for the claim
    coverage: tuple[int, int] | None = None  # policy start / end, days from the service date
    approval: tuple[int, int, float] | None = None  # decided / valid-until (days from the service date), approved qty
    twin: bool = False  # the same service, same member, same day, already paid on another claim
    papers: tuple[Paper, ...] = field(default_factory=tuple)


LUMBAR = "MRI LUMBAR SPINE WITHOUT CONTRAST"
CASES: tuple[Case, ...] = (
    # ---- ready: nothing to upload -------------------------------------------------------------------------------------
    Case("nphies-error", "NPHIES refused the message (error 273)", "رفضت نفيس الرسالة (الخطأ 273)",
         "Excluded, never adjudicated: fix the missing diagnosis and resend; no appeal.",
         "مستبعدة ولم تُقيَّم: أكمل التشخيص الناقص وأعد الإرسال، دون اعتراض.",
         "BUPA", "outpatient", "FAMILY MEDICINE", (Line("SMP-CON1", "CONSULTATION GENERAL PRACTITIONER", "CONSULTATION",
                                                         150, reasons=("273",)),),
         "ready", "fix_resend"),
    Case("coding-specialty", "Diagnosis does not fit the specialty (AD-1-2)", "التشخيص لا يناسب التخصص (AD-1-2)",
         "A coding fix: the coder puts first the diagnosis that explains the visit, then cancel (WI) and resend.",
         "تصحيح ترميز: يضع المرمّز التشخيص المفسّر للزيارة أولًا، ثم إلغاء (WI) وإعادة إرسال.",
         "TAWUNIYA", "outpatient", "ORTHOPEDICS", (Line("SMP-CON2", "CONSULTATION ORTHOPEDIC", "CONSULTATION", 300,
                                                       reasons=("AD-1-2",)),),
         "ready", "cancel_reissue", diagnoses=("J02.9",)),
    Case("diagnosis-type", "Type of diagnosis missing (SE-1-7)", "نوع التشخيص ناقص (SE-1-7)",
         "Mark principal and secondary diagnoses, then cancel (WI) and resend.",
         "حدّد التشخيص الرئيسي والثانوي، ثم إلغاء (WI) وإعادة إرسال.",
         "MEDGULF", "outpatient", "INTERNAL MEDICINE", (Line("SMP-LAB1", "COMPLETE BLOOD COUNT", "LABORATORY", 80,
                                                             reasons=("SE-1-7",)),),
         "ready", "cancel_reissue"),
    Case("diagnosis-not-covered", "Diagnosis not covered (CV-1-3)", "التشخيص غير مغطى (CV-1-3)",
         "Check whether a covered diagnosis recorded for the visit explains the service; if not, the denial stands.",
         "تحقق من وجود تشخيص مغطى مسجل للزيارة يفسّر الخدمة؛ وإلا فالرفض قائم.",
         "BUPA", "outpatient", "DERMATOLOGY", (Line("SMP-PRC1", "CRYOTHERAPY SKIN LESION", "PROCEDURES", 450,
                                                    reasons=("CV-1-3",)),),
         "ready", "cancel_reissue", diagnoses=("L82",)),
    Case("approval-not-linked", "Approval exists but is not on the claim (BE-1-4)",
         "الموافقة موجودة لكنها غير مذكورة في المطالبة (BE-1-4)",
         "The approval on file covers the service: cancel (WI) and resend with its number in preAuthRef.",
         "الموافقة المسجلة تغطي الخدمة: إلغاء (WI) وإعادة إرسال برقمها في preAuthRef.",
         "TAWUNIYA", "outpatient", "ORTHOPEDICS", (Line("SMP-RAD1", "MRI KNEE WITHOUT CONTRAST", "RADIOLOGY", 1800,
                                                       reasons=("BE-1-4",)),),
         "ready", "cancel_reissue", approval=(-5, 25, 1)),
    Case("member-covered", "Member covered on the service date (CV-2-1)", "المستفيد مغطى في تاريخ الخدمة (CV-2-1)",
         "The coverage on file includes the date: appeal with it (re-adjudication).",
         "التغطية المسجلة تشمل التاريخ: اعتراض بها (إعادة تقييم).",
         "BUPA", "outpatient", "FAMILY MEDICINE", (Line("SMP-CON3", "CONSULTATION GENERAL PRACTITIONER", "CONSULTATION",
                                                         150, reasons=("CV-2-1",)),),
         "ready", "re_adjudication", coverage=(-200, 160)),
    Case("need-on-file", "Medical necessity documented on file (MN-1-1)", "الضرورة الطبية موثقة في الملف (MN-1-1)",
         "The visit note already says why: appeal with its words, no upload needed.",
         "ملاحظة الزيارة تذكر السبب: اعتراض بنصها دون رفع مستند.",
         "MEDGULF", "outpatient", "ORTHOPEDICS", (Line("SMP-RAD2", "MRI KNEE", "RADIOLOGY", 1600, reasons=("MN-1-1",)),),
         "ready", "re_adjudication",
         on_file="Knee pain for 10 weeks despite physiotherapy, with locking episodes. MRI KNEE is needed to assess a "
                 "meniscal tear. O/E: joint line tenderness, positive McMurray test."),
    Case("no-reason", "Denied with no reason", "رفض دون سبب",
         "Ask the payer for the reason (CHI art. 98) before arguing anything.",
         "اطلب السبب من شركة التأمين (المادة 98) قبل أي اعتراض.",
         "TAWUNIYA", "outpatient", "ENT", (Line("SMP-PRC2", "EAR WAX REMOVAL", "PROCEDURES", 220),),
         "ready", "ask_reason"),
    # ---- one paper ----------------------------------------------------------------------------------------------------
    Case("mn-scan-clinic", "MRI in the clinic not justified (MN-1-1)", "رنين في العيادة غير مبرر (MN-1-1)",
         "The doctor's note of that visit must say why the MRI was needed; a complaint and an exam alone are not enough.",
         "يجب أن تذكر ملاحظة الطبيب في تلك الزيارة سبب الحاجة إلى الرنين؛ الشكوى والفحص وحدهما لا يكفيان.",
         "BUPA", "outpatient", "ORTHOPEDICS", (Line("SMP-RAD3", LUMBAR, "RADIOLOGY", 2100, reasons=("MN-1-1",)),),
         "document", "re_adjudication", "opd_note", diagnoses=("M54.5",), papers=(
             Paper("mn-scan-clinic-enough", PDF, "Clinic note that states the reason", "ملاحظة عيادة تذكر السبب",
                   "Orthopaedic clinic note. Low back pain for 8 weeks despite physiotherapy and analgesics, with numbness "
                   "and weakness in the left leg. MRI LUMBAR SPINE is needed to assess nerve root compression. O/E: "
                   "straight leg raise positive on the left, reduced ankle reflex. BP 124/80 mmHg, pulse 74/min.", ENOUGH),
             Paper("mn-scan-clinic-no-reason", DOCX, "Clinic note without a reason", "ملاحظة عيادة بلا سبب",
                   "c/o low back pain for 2 weeks.\nO/E tenderness at L4-L5.\nBP 118/76 mmHg, pulse 70/min.\n"
                   "Plan: MRI LUMBAR SPINE WITHOUT CONTRAST.", NOT_ENOUGH),
             Paper("mn-scan-clinic-negatives", TXT, "Note whose findings are all negative", "ملاحظة كل نتائجها نفي",
                   "Back pain for 1 week. No red flags: no numbness, no weakness, no weight loss, no fever. MRI LUMBAR SPINE "
                   "requested to rule out pathology. O/E: mild paraspinal tenderness.", NOT_ENOUGH),
             Paper("mn-scan-clinic-scan", SCAN, "A scanned page (image only)", "صفحة ممسوحة ضوئيًا (صورة فقط)", "",
                   UNREADABLE))),
    Case("mn-lab", "Lab test not justified (MN-1-1)", "تحليل غير مبرر (MN-1-1)",
         "The note must link the test to a reason (an out-of-range result to follow, a treatment to adjust).",
         "يجب أن تربط الملاحظة التحليل بسبب (نتيجة خارج المدى تُتابع، أو علاج يُعدَّل).",
         "MEDGULF", "outpatient", "ENDOCRINOLOGY", (Line("SMP-LAB2", "HBA1C", "LABORATORY", 120, reasons=("MN-1-1",)),),
         "document", "re_adjudication", "opd_note", diagnoses=("E11.9",), papers=(
             Paper("mn-lab-enough", PDF, "Note with the last result and the reason", "ملاحظة بالنتيجة السابقة والسبب",
                   "Known type 2 diabetes on metformin. The last HbA1c on 2026-06-02 was 8.9 % (reference 4.0-5.6). HBA1C "
                   "is repeated to adjust treatment.", ENOUGH),
             Paper("mn-lab-vague", TXT, "\"Requested by the patient\"", "«بطلب من المريض»",
                   "Routine check requested by the patient. HBA1C requested.", NOT_ENOUGH))),
    Case("mn-medicine", "Medicine not justified (MN-1-1)", "دواء غير مبرر (MN-1-1)",
         "A second-line medicine needs the first line that failed; a reason written for another service on the same claim "
         "does not count.",
         "دواء الخط الثاني يحتاج إلى بيان فشل الخط الأول؛ والسبب المكتوب لخدمة أخرى في المطالبة نفسها لا يُحتسب.",
         "BUPA", "outpatient", "ENDOCRINOLOGY", (
             Line("SMP-MED1", "JARDIANCE 25MG TAB X 30", "PHARMACY", 260, reasons=("MN-1-1",)),
             Line("SMP-LAB3", "LIPID PROFILE", "LABORATORY", 110, outcome="approved")),
         "document", "re_adjudication", "lab_result", diagnoses=("E11.9", "E78.5"), papers=(
             Paper("mn-medicine-enough", PDF, "Note showing the first line failed", "ملاحظة تبيّن فشل الخط الأول",
                   "Type 2 diabetes for 6 years. HbA1c 9.1 % despite metformin 1000 mg twice daily for 12 months. JARDIANCE "
                   "25MG TAB X 30 is the next step of the treatment plan.", ENOUGH),
             Paper("mn-medicine-other-service", TXT, "Reason written for the lipid test, not the medicine",
                   "سبب مكتوب لتحليل الدهون لا للدواء",
                   "Type 2 diabetes with dyslipidaemia. The last LDL was 4.6 mmol/L (reference < 3.0). LIPID PROFILE is "
                   "repeated to adjust statin therapy. JARDIANCE 25MG TAB X 30 prescribed.", NOT_ENOUGH))),
    Case("mn-emergency", "CT in the emergency not justified (MN-1-1)", "أشعة مقطعية في الطوارئ غير مبررة (MN-1-1)",
         "The emergency physician's note must give the findings that called for the CT.",
         "يجب أن تذكر ملاحظة طبيب الطوارئ ما استدعى الأشعة.",
         "TAWUNIYA", "emergency", "EMERGENCY", (Line("SMP-RAD4", "CT BRAIN WITHOUT CONTRAST", "RADIOLOGY", 1400,
                                                     reasons=("MN-1-1",)),),
         "document", "re_adjudication", "er_note", diagnoses=("S06.0",), papers=(
             Paper("mn-emergency-enough", PDF, "Emergency note with the findings", "ملاحظة طوارئ بالنتائج",
                   "Fell from a ladder 2 hours ago with loss of consciousness and vomiting. CT BRAIN WITHOUT CONTRAST is "
                   "needed to exclude intracranial bleeding. O/E: GCS 14, scalp haematoma. BP 150/90 mmHg, pulse 102/min.",
                   ENOUGH),
             Paper("mn-emergency-order-only", TXT, "Only the order line", "سطر الطلب فقط",
                   "Ordered: CT BRAIN WITHOUT CONTRAST. Patient stable. BP 130/80 mmHg.", NOT_ENOUGH))),
    Case("mn-inpatient", "Scan during an admission not justified (MN-1-1)", "أشعة أثناء التنويم غير مبررة (MN-1-1)",
         "The discharge summary must say why the patient was admitted and why the scan was needed.",
         "يجب أن يذكر ملخص الخروج سبب التنويم وسبب الحاجة إلى الأشعة.",
         "MEDGULF", "inpatient", "GENERAL SURGERY", (Line("SMP-RAD5", "CT ABDOMEN WITH CONTRAST", "RADIOLOGY", 1900,
                                                         reasons=("MN-1-1",)),),
         "document", "re_adjudication", "discharge_summary", diagnoses=("K35.8",), papers=(
             Paper("mn-inpatient-enough", PDF, "Discharge summary with both reasons", "ملخص خروج بالسببين",
                   "Admitted with right lower abdominal pain and fever for 2 days. CT ABDOMEN WITH CONTRAST was needed to "
                   "rule out appendicitis given rebound tenderness. Laparoscopic appendicectomy on day 2.", ENOUGH),
             Paper("mn-inpatient-no-reason", TXT, "Summary without the scan's reason", "ملخص بلا سبب الأشعة",
                   "Admitted for observation overnight. CT ABDOMEN WITH CONTRAST done. Discharged home in good condition.",
                   NOT_ENOUGH))),
    Case("mn-procedure", "Surgery not justified (MN-1-1)", "عملية غير مبررة (MN-1-1)",
         "The operative report gives the indication: the symptoms, what failed, and what the imaging showed.",
         "يبيّن تقرير العملية دواعيها: الأعراض، وما لم ينجح، وما أظهرته الأشعة.",
         "BUPA", "outpatient", "ORTHOPEDICS", (Line("SMP-OR1", "ARTHROSCOPY KNEE", "SURGERY", 6500, reasons=("MN-1-1",)),),
         "document", "re_adjudication", "operative_report", diagnoses=("S83.2",), papers=(
             Paper("mn-procedure-enough", PDF, "Operative report with the indication", "تقرير عملية بالدواعي",
                   "Indication: knee locking and pain for 4 months despite physiotherapy; MRI showed a bucket-handle "
                   "meniscal tear. ARTHROSCOPY KNEE was required to repair the tear. Procedure: arthroscopic meniscal "
                   "repair performed under spinal anaesthesia.", ENOUGH),)),
    Case("se-vitals", "Vital signs missing (SE-1-1)", "العلامات الحيوية ناقصة (SE-1-1)",
         "Send the vital signs recorded at the visit, nothing else.",
         "أرسل العلامات الحيوية المسجلة في الزيارة فقط.",
         "TAWUNIYA", "outpatient", "FAMILY MEDICINE", (Line("SMP-CON4", "CONSULTATION GENERAL PRACTITIONER", "CONSULTATION",
                                                            150, reasons=("SE-1-1",)),),
         "document", "re_adjudication", "vital_signs", papers=(
             Paper("se-vitals-enough", TXT, "Vital signs record", "سجل العلامات الحيوية",
                   "Vital signs at 09:40: BP 132/84 mmHg, pulse 88/min, temperature 37.1 C, SpO2 98%, respiratory rate 16/min.",
                   ENOUGH),
             Paper("se-vitals-missing", TXT, "Note without vital signs", "ملاحظة بلا علامات حيوية",
                   "Patient seen in clinic, stable. Follow up in two weeks.", NOT_ENOUGH))),
    Case("se-exam", "Examination missing (SE-1-4)", "الفحص السريري ناقص (SE-1-4)",
         "The visit's note with its examination answers it.",
         "ملاحظة الزيارة بفحصها السريري هي الرد.",
         "MEDGULF", "outpatient", "ENT", (Line("SMP-CON5", "CONSULTATION ENT", "CONSULTATION", 300, reasons=("SE-1-4",)),),
         "document", "re_adjudication", "opd_note", papers=(
             Paper("se-exam-enough", DOCX, "Note with the examination", "ملاحظة بالفحص السريري",
                   "History: sore throat for 3 days.\nO/E: inflamed tonsils with exudate, tender cervical lymph nodes.",
                   ENOUGH),)),
    Case("se-result", "Investigation result missing (SE-1-6)", "نتيجة الفحص ناقصة (SE-1-6)",
         "The test's own result answers it.",
         "نتيجة التحليل نفسه هي الرد.",
         "BUPA", "outpatient", "ENDOCRINOLOGY", (Line("SMP-LAB4", "HBA1C", "LABORATORY", 120, reasons=("SE-1-6",)),),
         "document", "re_adjudication", "lab_result", papers=(
             Paper("se-result-enough", PDF, "Laboratory report", "تقرير المختبر",
                   "Laboratory report. HBA1C result: 8.9 % (reference 4.0-5.6). Flag: high.", ENOUGH),)),
    Case("se-plan", "Treatment plan missing (SE-1-8)", "خطة العلاج ناقصة (SE-1-8)",
         "The treatment plan answers it.",
         "خطة العلاج هي الرد.",
         "TAWUNIYA", "outpatient", "PHYSIOTHERAPY", (Line("SMP-PT1", "PHYSIOTHERAPY SESSION", "PHYSIOTHERAPY", 250,
                                                         reasons=("SE-1-8",)),),
         "document", "re_adjudication", "treatment_plan", papers=(
             Paper("se-plan-enough", TXT, "Treatment plan", "خطة العلاج",
                   "Treatment plan: physiotherapy 3 sessions per week for 4 weeks with home exercises, review after 12 "
                   "sessions.", ENOUGH),)),
    Case("payer-asks-ecg", "The payer's note asks for the ECG", "ملاحظة شركة التأمين تطلب تخطيط القلب",
         "When the payer names a paper, that paper is the answer, sent as a reply to its request.",
         "حين تسمّي شركة التأمين مستندًا فهو الرد، ويُرسل ردًا على طلبها.",
         "MEDGULF", "outpatient", "CARDIOLOGY", (Line("SMP-ECG1", "ECG 12 LEADS", "CARDIOLOGY", 180, reasons=("MN-1-1",),
                                                      remark="Please attach the ECG report. (COMM REQ)"),),
         "document", "information_submission", "ecg", papers=(
             Paper("payer-asks-ecg-enough", PDF, "ECG report", "تقرير تخطيط القلب",
                   "ECG 12 LEADS report. Findings: sinus tachycardia 112/min, ST depression in V4-V6. Impression: abnormal "
                   "ECG.", ENOUGH),)),
    Case("not-performed", "Service said not performed (BE-1-2)", "الخدمة تُعد غير منفذة (BE-1-2)",
         "The paper that shows the service was done (here its result) proves it.",
         "المستند الذي يثبت تنفيذ الخدمة (هنا نتيجتها) هو الدليل.",
         "BUPA", "outpatient", "INTERNAL MEDICINE", (Line("SMP-LAB5", "LIPID PROFILE", "LABORATORY", 110,
                                                         reasons=("BE-1-2",)),),
         "document", "re_adjudication", "lab_result", papers=(
             Paper("not-performed-enough", PDF, "The test's result", "نتيجة التحليل",
                   "Laboratory report for LIPID PROFILE, collected at 09:15. Result: total cholesterol 6.2 mmol/L, LDL 4.1 "
                   "mmol/L.", ENOUGH),)),
    Case("approval-missing", "No approval on file (BE-1-4)", "لا توجد موافقة مسجلة (BE-1-4)",
         "The approval notice gives its number: cancel (WI) and resend with it.",
         "إشعار الموافقة يذكر رقمها: إلغاء (WI) وإعادة إرسال به.",
         "TAWUNIYA", "outpatient", "ORTHOPEDICS", (Line("SMP-RAD6", "MRI SHOULDER WITHOUT CONTRAST", "RADIOLOGY", 1800,
                                                       reasons=("BE-1-4",)),),
         "document", "cancel_reissue", "prior_auth_response", papers=(
             Paper("approval-missing-notice", PDF, "The approval notice", "إشعار الموافقة",
                   "Prior authorization response from the payer.\nApproval No: PA-55821.\nApproved service: MRI SHOULDER "
                   "WITHOUT CONTRAST, quantity 1.\nValid until 2026-12-31.", ENOUGH, pa_ref="PA-55821"),)),
    Case("followup-new", "Counted as a free follow-up (CV-1-9)", "اعتُبرت متابعة مجانية (CV-1-9)",
         "This visit's note shows a new complaint and when it started (an Arabic note is read too).",
         "ملاحظة هذه الزيارة تبيّن شكوى جديدة ومتى بدأت (وتُقرأ الملاحظة العربية أيضًا).",
         "BUPA", "outpatient", "ENT", (Line("SMP-CON6", "CONSULTATION ENT", "CONSULTATION", 300, reasons=("CV-1-9",)),),
         "document", "re_adjudication", "opd_note", papers=(
             Paper("followup-new-arabic", TXT, "Arabic visit note", "ملاحظة زيارة بالعربية",
                   "زيارة جديدة: يشكو المريض من ألم في الأذن اليمنى منذ ثلاثة أيام. الشكوى جديدة وغير مرتبطة بالزيارة "
                   "السابقة.", ENOUGH),)),
    Case("contract-missing", "Price denied, no contract on file (BE-1-3)", "رفض للسعر دون عقد مسجل (BE-1-3)",
         "Only the contract decides a price dispute: the administrator uploads it once.",
         "لا يحسم خلاف السعر إلا العقد: يرفعه المسؤول مرة واحدة.",
         "MEDGULF", "outpatient", "DERMATOLOGY", (Line("SMP-PRC3", "LASER SKIN TREATMENT", "PROCEDURES", 900,
                                                       reasons=("BE-1-3",)),),
         "document", "dispute", "contract"),
    # ---- close: the denial is right ------------------------------------------------------------------------------------
    Case("true-duplicate", "A true duplicate (AD-2-4)", "تكرار حقيقي (AD-2-4)",
         "The same service on the same day was already paid: close it and tell billing.",
         "الخدمة نفسها في اليوم نفسه دُفعت من قبل: أغلقه وأبلغ الفوترة.",
         "BUPA", "outpatient", "RADIOLOGY", (Line("SMP-RAD7", "X-RAY CHEST PA VIEW", "RADIOLOGY", 160, reasons=("AD-2-4",)),),
         "close", "none", twin=True),
    Case("member-not-covered", "Coverage had ended (CV-2-1)", "التغطية كانت منتهية (CV-2-1)",
         "The policy ended before the visit: close it and tell registration.",
         "انتهت الوثيقة قبل الزيارة: أغلقه وأبلغ التسجيل.",
         "TAWUNIYA", "outpatient", "FAMILY MEDICINE", (Line("SMP-CON7", "CONSULTATION GENERAL PRACTITIONER", "CONSULTATION",
                                                            150, reasons=("CV-2-1",)),),
         "close", "none", coverage=(-400, -10)),
    Case("approval-expired", "Approval expired (AD-2-6)", "الموافقة منتهية (AD-2-6)",
         "The approval ended before the service: close it and tell the approvals team.",
         "انتهت الموافقة قبل الخدمة: أغلقه وأبلغ فريق الموافقات.",
         "MEDGULF", "outpatient", "ORTHOPEDICS", (Line("SMP-RAD8", "MRI ANKLE WITHOUT CONTRAST", "RADIOLOGY", 1700,
                                                      reasons=("AD-2-6",)),),
         "close", "none", approval=(-60, -30, 1)),
    Case("over-approval", "More than the approval allowed (BE-1-5)", "أكثر مما سمحت به الموافقة (BE-1-5)",
         "Three were billed and one approved: the excess is not payable.",
         "فُوتر ثلاث ووُوفق على واحدة: الزيادة غير مستحقة.",
         "BUPA", "outpatient", "PHYSIOTHERAPY", (Line("SMP-PT2", "PHYSIOTHERAPY SESSION", "PHYSIOTHERAPY", 250, quantity=3,
                                                     reasons=("BE-1-5",)),),
         "close", "none", approval=(-5, 25, 1)),
    # ---- a person decides ----------------------------------------------------------------------------------------------
    Case("too-frequent", "Too frequent (CV-3-2)", "تكرار أكثر من المسموح (CV-3-2)",
         "No playbook yet: a person checks the payer's frequency limit.",
         "لا توجد خطة عمل بعد: يراجع موظف حد التكرار لدى شركة التأمين.",
         "TAWUNIYA", "outpatient", "INTERNAL MEDICINE", (Line("SMP-LAB6", "VITAMIN D (25-HYDROXY)", "LABORATORY", 140,
                                                             reasons=("CV-3-2",)),),
         "review", "none"),
    Case("refill-too-soon", "Refill too soon (CV-4-8)", "صرف مبكر للدواء (CV-4-8)",
         "No playbook yet: a person checks the dispensing dates.",
         "لا توجد خطة عمل بعد: يراجع موظف تواريخ الصرف.",
         "MEDGULF", "outpatient", "PHARMACY", (Line("SMP-MED2", "AMLODIPINE 5MG TAB X 30", "PHARMACY", 45,
                                                    reasons=("CV-4-8",)),),
         "review", "none"),
)


def claim_ref(n: int) -> str:
    return f"{PREFIX}{n:02d}"


def papers() -> dict[str, tuple[Case, Paper]]:
    return {p.key: (c, p) for c in CASES for p in c.papers}


# ---- the files ----------------------------------------------------------------------------------------------------------
def _pdf_text(lines: list[str] | None) -> bytes:
    """A one-page PDF: Helvetica text when `lines` is given, else only a drawn box (a scan has no text layer)."""
    if lines is None:
        content = b"q 0.85 g 72 520 451 220 re f Q"
    else:
        ops = ["BT /F1 11 Tf 14 TL 72 760 Td"]
        for line in lines:
            ops.append("(" + line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ") Tj T*")
        ops.append("ET")
        content = "\n".join(ops).encode("latin-1", errors="replace")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
               b"/Resources << /Font << /F1 5 0 R >> >> >>",
               b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)


def _wrap(text: str, width: int = 88) -> list[str]:
    """The paper as printed: each paragraph wrapped at `width` characters, so sentences run over lines."""
    lines: list[str] = []
    for para in text.split("\n"):
        line = ""
        for word in para.split():
            if line and len(line) + 1 + len(word) > width:
                lines.append(line)
                line = word
            else:
                line = f"{line} {word}".strip()
        lines.append(line)
    return lines


def _docx(text: str) -> bytes:
    body = "".join(f'<w:p><w:r><w:t xml:space="preserve">{escape(p)}</w:t></w:r></w:p>' for p in text.split("\n"))
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.'
                   'relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName='
                   '"/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.'
                   'document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/'
                   'package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/'
                   'officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0" encoding="UTF-8"?><w:document xmlns:w="{ns}"><w:body>'
                                        f"{body}</w:body></w:document>")
    return buffer.getvalue()


def paper_file(paper: Paper) -> tuple[bytes, str, str]:
    """(content, file name, media type) of a sample paper, made the way a hospital's system would print it."""
    if paper.kind == PDF:
        content = _pdf_text(_wrap(paper.text))
    elif paper.kind == SCAN:
        content = _pdf_text(None)
    elif paper.kind == DOCX:
        content = _docx(paper.text)
    else:
        content = paper.text.encode("utf-8")
    return content, paper.filename, CONTENT_TYPES[paper.kind]


# ---- writing the cases --------------------------------------------------------------------------------------------------
def _clear(db: Session, tenant: str) -> None:
    ids = select(Claim.id).where(Claim.tenant_id == tenant, Claim.claim_ref.like(f"{PREFIX}%"))
    for child in (ClaimDocument, ClaimDecision, ClaimItem):
        db.execute(delete(child).where(child.claim_id.in_(ids)))
    db.execute(delete(Claim).where(Claim.tenant_id == tenant, Claim.claim_ref.like(f"{PREFIX}%")))
    for model in (Member, PriorAuthorization):
        db.execute(delete(model).where(model.tenant_id == tenant, model.member_key.like(f"{PREFIX}%")))


def write_bench(sessions: sessionmaker[Session], tenant: str, today: date | None = None) -> dict[str, int]:
    """The cases as claims of a synthetic tenant (an earlier copy is replaced); dated so their deadlines are live."""
    today = today or date.today()
    service, decided = today - timedelta(days=20), today - timedelta(days=6)
    syn = ORIGIN_SYNTHETIC
    with sessions() as db:
        if ORIGIN_UPLOADED in origins(db, tenant):
            raise SandboxConflict(f"tenant {tenant!r} holds uploaded data; the test cases go to a synthetic tenant")
        if db.get(Tenant, tenant) is None:
            db.add(Tenant(id=tenant, name=SANDBOX_NAME))
        _clear(db, tenant)
        for n, case in enumerate(CASES, start=1):
            ref, member = claim_ref(n), f"{PREFIX}M{n:02d}"
            claims = [(ref, case.lines, case.on_file)]
            if case.twin:  # the paid claim this one duplicates
                first = case.lines[0]
                claims.append((f"{ref}B", (Line(first.code, first.name, first.category, first.price, first.quantity,
                                                "approved"),), None))
            for this_ref, lines, note in claims:
                claim = Claim(tenant_id=tenant, claim_ref=this_ref, member_key=member, payer=case.payer,
                              encounter_type=case.encounter, department=case.department, service_date=service,
                              submitted_on=service + timedelta(days=2), diagnoses=list(case.diagnoses), pa_refs=[],
                              attachments=[], origin=syn, world_id="intake-bench")
                db.add(claim)
                db.flush()
                for seq, line in enumerate(lines, start=1):
                    amount = round(line.price * line.quantity, 2)
                    db.add(ClaimItem(claim_id=claim.id, seq=seq, service_code=line.code, service_name=line.name,
                                     service_category=line.category, quantity=line.quantity, unit_price=line.price,
                                     amount=amount, invoice_no=f"{this_ref}-{seq}"))
                    paid = line.outcome == "approved"
                    db.add(ClaimDecision(claim_id=claim.id, round=1, item_seq=seq, outcome=line.outcome,
                                         approved_qty=line.quantity if paid else 0, approved_amount=amount if paid else 0.0,
                                         reason_codes=list(line.reasons), remark=line.remark or None, info_request=None,
                                         decided_on=decided))
                if note:
                    db.add(ClaimDocument(tenant_id=tenant, claim_id=claim.id, doc_ref=f"DOC-{this_ref}-1",
                                         doc_type="clinical_note", title="Clinic visit note", origin=syn,
                                         sections=[{"ref": "S1", "heading": "Note", "text": note}]))
            if case.coverage:
                start, end = case.coverage
                db.add(Member(tenant_id=tenant, member_key=member, payer=case.payer, policy_class="B",
                              policy_start=service + timedelta(days=start), policy_end=service + timedelta(days=end),
                              origin=syn, world_id="intake-bench"))
            if case.approval:
                made, until, qty = case.approval
                db.add(PriorAuthorization(tenant_id=tenant, pa_ref=f"PA-S{n:03d}", member_key=member, payer=case.payer,
                                          service_code=case.lines[0].code, requested_qty=case.lines[0].quantity,
                                          approved_qty=qty, status="approved", decided_on=service + timedelta(days=made),
                                          valid_until=service + timedelta(days=until), origin=syn,
                                          world_id="intake-bench"))
        db.commit()
    return {"cases": len(CASES), "papers": sum(len(c.papers) for c in CASES)}


def written(db: Session, tenant: str) -> bool:
    return db.scalar(select(Claim.id).where(Claim.tenant_id == tenant, Claim.claim_ref == claim_ref(1))) is not None


# ---- measuring --------------------------------------------------------------------------------------------------------
def _paper_name(doc_type: str | None) -> dict[str, str] | None:
    return {"en": document_name(doc_type), "ar": document_name(doc_type, "ar")} if doc_type else None


def describe() -> list[dict[str, Any]]:
    """The cases as the app lists them (no results)."""
    return [{"key": c.key, "claim_ref": claim_ref(n), "item_seq": 1, "title_en": c.title_en, "title_ar": c.title_ar,
             "lesson_en": c.lesson_en, "lesson_ar": c.lesson_ar,
             "expected": {"bucket": c.bucket, "pathway": c.pathway, "doc_type": c.doc_type},
             "expected_paper": _paper_name(c.doc_type),
             "papers": [{"key": p.key, "filename": p.filename, "kind": p.kind, "title_en": p.title_en,
                         "title_ar": p.title_ar, "expected": p.expected} for p in c.papers]}
            for n, c in enumerate(CASES, start=1)]


def run_bench(triage: TriageService, tenant: str, user: str = "bench") -> dict[str, Any]:
    """Every case through the tenant's triage and every paper through the reading; ok = as a specialist expects."""
    lines = {(x["claim_ref"], x["item_seq"]): x for x in triage.items(tenant)}
    out = describe()
    for row, case in zip(out, CASES, strict=True):
        got = lines.get((row["claim_ref"], 1))
        row["got"] = None if got is None else {"bucket": got["bucket"], "pathway": got["pathway"],
                                               "doc_type": (got["request"] or {}).get("doc_type")}
        row["got_paper"] = _paper_name((row["got"] or {}).get("doc_type"))
        row["ok"] = row["got"] == row["expected"]
        for result, paper in zip(row["papers"], case.papers, strict=True):
            content, name, media = paper_file(paper)
            try:
                sections = extract.sections_of(content, name)
            except extract.Unreadable:
                verdict, extra = UNREADABLE, {}
            else:
                reading = triage.evaluate(tenant, row["claim_ref"], 1, user, sections=sections, title=name,
                                          content_type=media)
                verdict = ENOUGH if reading["sufficient"] else NOT_ENOUGH
                extra = {"missing": [m["key"] for m in reading["missing"]],
                         "correction": (reading.get("correction") or {}).get("pa_ref"),
                         "unsupported": reading["unsupported"]}
            result["got"] = verdict
            result["ok"] = verdict == paper.expected and (paper.pa_ref is None or extra.get("correction") == paper.pa_ref) \
                and not extra.get("unsupported")
            result.update(extra)
    papers_all = [p for r in out for p in r["papers"]]
    return {"cases": out, "summary": {"lines": len(out), "lines_ok": sum(r["ok"] for r in out),
                                      "papers": len(papers_all), "papers_ok": sum(p["ok"] for p in papers_all)}}


def render(result: dict[str, Any]) -> str:
    s = result["summary"]
    rows = ["# The two-stage intake on its test bench", "",
            "Generated by `python -m rcm.recovery_agent.evaluation.bench`. Designed cases (src/rcm/recovery_agent/"
            "evaluation/bench.py): each says what a denial specialist would do; passing says the agent does the same on "
            "these situations, not how often real denials look like them.", "",
            f"- Lines sorted as expected: **{s['lines_ok']} of {s['lines']}**",
            f"- Papers read as expected: **{s['papers_ok']} of {s['papers']}**", "",
            "| Claim | Case | Expected | Got | |", "|---|---|---|---|---|"]
    for r in result["cases"]:
        e, g = r["expected"], r["got"] or {}
        fmt = lambda x: " / ".join(str(x.get(k)) for k in ("bucket", "pathway", "doc_type") if x.get(k))  # noqa: E731
        rows.append(f"| {r['claim_ref']} | {r['title_en']} | {fmt(e)} | {fmt(g) or 'not found'} | {'ok' if r['ok'] else 'FAIL'} |")
    rows += ["", "| Paper | Kind | Expected | Got | |", "|---|---|---|---|---|"]
    for r in result["cases"]:
        for p in r["papers"]:
            rows.append(f"| {p['title_en']} ({r['claim_ref']}) | {p['kind']} | {p['expected']} | {p['got']} | "
                        f"{'ok' if p['ok'] else 'FAIL'} |")
    return "\n".join(rows) + "\n"


def main(argv: list[str] | None = None) -> int:
    from rcm.config import get_settings
    from rcm.db.session import create_schema, make_engine, make_session_factory

    ap = argparse.ArgumentParser(description="Write and run the two-stage intake's test bench in a synthetic tenant.")
    ap.add_argument("--tenant", default="sandbox")
    ap.add_argument("--write", action="store_true", help="write (or refresh) the cases first")
    ap.add_argument("--report", type=Path, default=None, help="write the results as Markdown here")
    args = ap.parse_args(argv)
    engine = make_engine(get_settings().database_url)
    create_schema(engine)
    sessions = make_session_factory(engine)
    if args.write:
        print("written:", write_bench(sessions, args.tenant))
    result = run_bench(TriageService(sessions), args.tenant)
    s = result["summary"]
    print(f"lines {s['lines_ok']}/{s['lines']}  papers {s['papers_ok']}/{s['papers']}")
    for r in result["cases"]:
        if not r["ok"]:
            print("FAIL line", r["claim_ref"], r["key"], "expected", r["expected"], "got", r["got"])
        for p in r["papers"]:
            if not p["ok"]:
                print("FAIL paper", p["key"], "expected", p["expected"], "got", p["got"], p.get("missing"))
    if args.report:
        args.report.write_text(render(result), encoding="utf-8")
    return 0 if s["lines_ok"] == s["lines"] and s["papers_ok"] == s["papers"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
