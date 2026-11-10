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
import csv
import io
import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from rcm.config.settings import secret_value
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
from rcm.platform.sandbox import origins
from rcm.recovery_agent import extract
from rcm.recovery_agent.triage import TriageService
from rcm.world.kb import SANDBOX_NAME, SandboxConflict
from rcm.world.official import RESPONSE_DAYS

PREFIX = "SAMPLE-"
ENOUGH, NOT_ENOUGH, UNREADABLE = "enough", "not_enough", "unreadable"
PDF, DOCX, TXT, SCAN, PHOTO = "pdf", "docx", "txt", "scan", "photo"
CONTENT_TYPES = {PDF: "application/pdf", SCAN: "application/pdf", TXT: "text/plain; charset=utf-8",
                 DOCX: "application/vnd.openxmlformats-officedocument.wordprocessingml.document", PHOTO: "image/png"}
SUFFIX = {PDF: ".pdf", SCAN: ".pdf", TXT: ".txt", DOCX: ".docx", PHOTO: ".png"}


@dataclass(frozen=True)
class Paper:
    key: str
    kind: str  # pdf | docx | txt | scan | photo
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
    outcome: str = "denied"  # denied | partial | approved
    paid: float = 0.0  # the quantity the payer paid on a partial approval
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
         "review", "fix_resend"),
    Case("coding-specialty", "Diagnosis does not fit the specialty (AD-1-2)", "التشخيص لا يناسب التخصص (AD-1-2)",
         "A coding fix: the coder puts first the diagnosis that explains the visit, then cancel (WI) and resend.",
         "تصحيح ترميز: يضع المرمّز التشخيص المفسّر للزيارة أولًا، ثم إلغاء (WI) وإعادة إرسال.",
         "TAWUNIYA", "outpatient", "ORTHOPEDICS", (Line("SMP-CON2", "CONSULTATION ORTHOPEDIC", "CONSULTATION", 300,
                                                       reasons=("AD-1-2",)),),
         "review", "cancel_reissue", diagnoses=("J02.9",)),
    Case("diagnosis-type", "Type of diagnosis missing (SE-1-7)", "نوع التشخيص ناقص (SE-1-7)",
         "Mark principal and secondary diagnoses, then cancel (WI) and resend.",
         "حدّد التشخيص الرئيسي والثانوي، ثم إلغاء (WI) وإعادة إرسال.",
         "MEDGULF", "outpatient", "INTERNAL MEDICINE", (Line("SMP-LAB1", "COMPLETE BLOOD COUNT", "LABORATORY", 80,
                                                             reasons=("SE-1-7",)),),
         "review", "cancel_reissue"),
    Case("diagnosis-not-covered", "Diagnosis not covered (CV-1-3)", "التشخيص غير مغطى (CV-1-3)",
         "Check whether a covered diagnosis recorded for the visit explains the service; if not, the denial stands.",
         "تحقق من وجود تشخيص مغطى مسجل للزيارة يفسّر الخدمة؛ وإلا فالرفض قائم.",
         "BUPA", "outpatient", "DERMATOLOGY", (Line("SMP-PRC1", "CRYOTHERAPY SKIN LESION", "PROCEDURES", 450,
                                                    reasons=("CV-1-3",)),),
         "review", "cancel_reissue", diagnoses=("L82",)),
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
                   UNREADABLE),
             Paper("mn-scan-clinic-photo", PHOTO, "A blurred phone photo of the note", "صورة مهزوزة للملاحظة بالهاتف",
                   "", UNREADABLE))),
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
    Case("mn-dental", "Root canal not justified (MN-1-1)", "علاج عصب غير مبرر (MN-1-1)",
         "A dental line is answered by the tooth and what was found on it (C26), from the dental chart; a chart that "
         "names the tooth but finds nothing wrong with it is not an answer.",
         "يُرد على بند الأسنان برقم السن وما وُجد فيه (C26)، من سجل الأسنان؛ والسجل الذي يذكر السن ولا يجد فيه علة ليس ردًا.",
         "BUPA", "outpatient", "DENTAL", (Line("SMP-DEN1", "ROOT CANAL TREATMENT - MOLAR", "DENTAL", 950,
                                              reasons=("MN-1-1",)),),
         "document", "re_adjudication", "dental_chart", diagnoses=("K04.0",), papers=(
             Paper("mn-dental-enough", TXT, "Dental chart with the tooth and the finding", "سجل أسنان بالسن والموجود",
                   "Tooth 36 MOD: deep caries reaching the pulp, lingering pain to cold, tender to percussion. Periapical "
                   "X-ray: widened PDL space at the mesial root. Plan: root canal treatment.", ENOUGH),
             Paper("mn-dental-nothing", TXT, "A chart that finds nothing wrong", "سجل لا يجد علة",
                   "Tooth 36 examined: no caries, not tender to percussion, no swelling. Patient asks for root canal "
                   "treatment.", NOT_ENOUGH))),
    Case("mn-reserve-antibiotic", "Reserve antibiotic not justified (MN-1-1)", "مضاد حيوي مقيَّد غير مبرر (MN-1-1)",
         "A reserve antibiotic is paid on proof of a bacterial infection (C25): the culture, or raised infection "
         "markers; a fever alone and an empirical start are not proof.",
         "يُدفع المضاد الحيوي المقيَّد عند ثبوت العدوى البكتيرية (C25): المزرعة أو ارتفاع مؤشرات الالتهاب؛ والحمى وحدها "
         "والبدء التجريبي ليسا دليلًا.",
         "TAWUNIYA", "emergency", "INTERNAL MEDICINE", (Line("SMP-MED9", "MEROPENEM 1 GM VIAL", "PHARMACY", 420,
                                                           quantity=3, reasons=("MN-1-1",)),),
         "document", "re_adjudication", "lab_result", diagnoses=("N10",), papers=(
             Paper("mn-reserve-culture", PDF, "Culture with its sensitivities", "مزرعة مع حساسيتها",
                   "Urine culture grew Escherichia coli (ESBL producer), resistant to ceftriaxone and ciprofloxacin, "
                   "sensitive to meropenem.", ENOUGH),
             Paper("mn-reserve-fever", TXT, "Fever and an empirical start", "حمى وبدء تجريبي",
                   "Temperature 38.6 C, dysuria. Started meropenem empirically.", NOT_ENOUGH))),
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
    Case("true-duplicate", "Matching service needs source review (AD-2-4)", "خدمة مماثلة تحتاج تحققًا من التكرار (AD-2-4)",
         "The same service/date is a duplicate candidate, not proof: compare the source encounter and order before deciding.",
         "تشابه الخدمة والتاريخ لا يثبت التكرار: قارن الزيارة وطلب الخدمة الأصلي قبل اتخاذ القرار.",
         "BUPA", "outpatient", "RADIOLOGY", (Line("SMP-RAD7", "X-RAY CHEST PA VIEW", "RADIOLOGY", 160, reasons=("AD-2-4",)),),
         "review", "none", twin=True),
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
         "Three sessions billed, one approved and paid (a partial approval, as payers answer it): the two over the "
         "approval are not payable.",
         "فُوترت ثلاث جلسات، وُوفق على واحدة ودُفعت (قبول جزئي كما ترد شركات التأمين): الجلستان الزائدتان غير مستحقتين.",
         "BUPA", "outpatient", "PHYSIOTHERAPY", (Line("SMP-PT2", "PHYSIOTHERAPY SESSION", "PHYSIOTHERAPY", 250, quantity=3,
                                                     outcome="partial", paid=1, reasons=("BE-1-5",)),),
         "close", "none", approval=(-5, 25, 1)),
    # ---- a person decides ----------------------------------------------------------------------------------------------
    Case("too-frequent", "Too frequent (CV-3-2)", "تكرار أكثر من المسموح (CV-3-2)",
         "Only a change since the last test answers it (a dose change, a new indication, an acute event): the visit note "
         "is read for it.",
         "لا يرد عليه إلا تغيير منذ التحليل السابق (تعديل جرعة، استطباب جديد، حالة حادة): تُقرأ ملاحظة الزيارة بحثًا عنه.",
         "TAWUNIYA", "outpatient", "INTERNAL MEDICINE", (Line("SMP-LAB6", "VITAMIN D (25-HYDROXY)", "LABORATORY", 140,
                                                             reasons=("CV-3-2",)),),
         "document", "re_adjudication", "opd_note", papers=(
             Paper("too-frequent-dose-change", TXT, "Note with the dose change", "ملاحظة بتعديل الجرعة",
                   "Vitamin D was 12 ng/mL three months ago. The dose was increased to 50,000 IU weekly. VITAMIN D "
                   "(25-HYDROXY) is repeated to adjust the dose.", ENOUGH),
             Paper("too-frequent-routine", TXT, "A routine check", "فحص روتيني",
                   "Routine follow-up visit. Patient well. VITAMIN D (25-HYDROXY) requested.", NOT_ENOUGH))),
    Case("refill-too-soon", "Refill too soon, a small amount (CV-4-8)", "صرف مبكر بمبلغ صغير (CV-4-8)",
         "Under the floor for a doctor's time and no change on record: the write-off basket.",
         "أقل من الحد الذي يستحق وقت الطبيب ولا تغيير مسجل: سلة الشطب.",
         "MEDGULF", "outpatient", "PHARMACY", (Line("SMP-MED2", "AMLODIPINE 5MG TAB X 30", "PHARMACY", 45,
                                                    reasons=("CV-4-8",)),),
         "close", "none"),
    # ---- a claim the payer paid part of: never cancelled (NPHIES reverses a cancelled claim's payments) ----------------
    Case("approval-not-linked-partial", "Approval not on a claim the payer paid part of (BE-1-4)",
         "موافقة غير مذكورة في مطالبة دُفع جزء منها (BE-1-4)",
         "The consultation was paid, so the claim is not cancelled: approval goes in a re-adjudication Communication "
         "for the MRI only.",
         "دُفعت الاستشارة فلا تُلغى المطالبة: تُرسل الموافقة في رسالة Communication لإعادة التقييم لبند الرنين فقط.",
         "TAWUNIYA", "outpatient", "ORTHOPEDICS", (
             Line("SMP-RAD9", "MRI HIP WITHOUT CONTRAST", "RADIOLOGY", 1800, reasons=("BE-1-4",)),
             Line("SMP-CON8", "CONSULTATION ORTHOPEDIC", "CONSULTATION", 300, outcome="approved")),
         "ready", "re_adjudication", approval=(-5, 25, 1)),
    Case("coding-partial", "Diagnosis does not fit the specialty, on a partly paid claim (AD-1-2)",
         "التشخيص لا يناسب التخصص في مطالبة دُفع جزء منها (AD-1-2)",
         "The coder's fix goes in a Communication for the denied item; cancelling would reverse the paid lab test.",
         "يُرسل تصحيح المرمّز في رسالة Communication للبند المرفوض؛ الإلغاء يعكس التحليل المدفوع.",
         "BUPA", "outpatient", "ORTHOPEDICS", (
             Line("SMP-CON9", "CONSULTATION ORTHOPEDIC", "CONSULTATION", 300, reasons=("AD-1-2",)),
             Line("SMP-LAB7", "COMPLETE BLOOD COUNT", "LABORATORY", 80, outcome="approved")),
         "review", "re_adjudication", diagnoses=("J02.9",)),
    # ---- the payer will never pay, and the emergency guard ---------------------------------------------------------------
    Case("limit-exhausted", "Annual limit exhausted (CV-1-8)", "استُنفد الحد السنوي (CV-1-8)",
         "No appeal changes a used-up limit: the patient's share goes to patient accounts, and registration is told.",
         "لا يغيّر الاعتراض حدًا مستنفدًا: تُحوَّل حصة المريض إلى حسابات المرضى ويُبلَّغ التسجيل.",
         "TAWUNIYA", "outpatient", "DENTAL", (Line("SMP-DEN1", "DENTAL FILLING COMPOSITE", "DENTAL", 350,
                                                 reasons=("CV-1-8",)),),
         "close", "patient_collection"),
    Case("approval-after-midnight", "Approval issued the day after the visit (BE-1-4)",
         "موافقة صدرت في اليوم التالي للزيارة (BE-1-4)",
         "The emergency visit was approved after midnight: a person confirms it is this visit's approval, then the claim "
         "is corrected with it.",
         "وُوفق على زيارة الطوارئ بعد منتصف الليل: يؤكد أحد الموظفين أنها موافقة هذه الزيارة، ثم تُصحح المطالبة بها.",
         "BUPA", "emergency", "EMERGENCY", (Line("SMP-RAD10", "CT CHEST WITH CONTRAST", "RADIOLOGY", 1500,
                                                 reasons=("BE-1-4",)),),
         "review", "cancel_reissue", approval=(1, 30, 1)),
    Case("emergency-not-covered", "Coverage ended, but an emergency visit (CV-2-1)", "التغطية منتهية لكن الزيارة طوارئ (CV-2-1)",
         "An emergency visit is never written off by a rule: a person looks at it first.",
         "زيارة الطوارئ لا تُشطب بقاعدة أبدًا: يراجعها أحد الموظفين أولًا.",
         "MEDGULF", "emergency", "EMERGENCY", (Line("SMP-ER1", "EMERGENCY CONSULTATION", "CONSULTATION", 400,
                                                  reasons=("CV-2-1",)),),
         "review", "none", coverage=(-400, -10)),
    Case("urgency-not-met", "Said not urgent (CV-1-5)", "اعتُبرت غير طارئة (CV-1-5)",
         "The emergency triage record shows why it was urgent: the vital signs and the complaint at arrival.",
         "سجل الفرز في الطوارئ يبيّن سبب الاستعجال: العلامات الحيوية والشكوى عند الوصول.",
         "BUPA", "emergency", "EMERGENCY", (Line("SMP-ER2", "EMERGENCY CONSULTATION", "CONSULTATION", 400,
                                                 reasons=("CV-1-5",)),),
         "document", "re_adjudication", "er_note", papers=(
             Paper("urgency-not-met-triage", PDF, "Emergency triage record", "سجل الفرز في الطوارئ",
                   "Triage level 2. Presented with chest pain and shortness of breath for 1 hour. BP 85/50 mmHg, "
                   "pulse 128/min, SpO2 89%.", ENOUGH),)),
    Case("out-of-network", "Provider out of the member's network (CV-1-1)", "مقدم الخدمة خارج الشبكة (CV-1-1)",
         "No appeal changes the network: written off, and registration checks it at the next visit.",
         "لا يغيّر الاعتراض الشبكة: يُشطب، ويتحقق التسجيل منها في الزيارة القادمة.",
         "MEDGULF", "outpatient", "FAMILY MEDICINE", (Line("SMP-CON10", "CONSULTATION GENERAL PRACTITIONER", "CONSULTATION",
                                                           250, reasons=("CV-1-1",)),),
         "close", "none"),
    Case("mn-cheap-lab", "A cheap test not justified (MN-1-1)", "تحليل رخيص غير مبرر (MN-1-1)",
         "Under SAR 100 with nothing on record: not worth a doctor's time, so it goes to the write-off basket.",
         "أقل من 100 ريال ولا شيء في الملف: لا يستحق وقت الطبيب، فيذهب إلى سلة الشطب.",
         "BUPA", "outpatient", "FAMILY MEDICINE", (Line("SMP-LAB8", "C-REACTIVE PROTEIN", "LABORATORY", 60,
                                                        reasons=("MN-1-1",)),),
         "close", "none"),
    # ---- the inpatient days path (C27): only the denied days' notes, argued day by day --------------------------------
    Case("ward-days", "Two ward days of a stay cut (MN-1-1)", "قُطع يومان من التنويم (MN-1-1)",
         "The payer paid 3 of 5 days: only days 4 and 5 are argued, each with a sentence of that day that shows the "
         "patient still needed hospital care. The discharge summary alone does not answer it.",
         "دفعت شركة التأمين 3 من 5 أيام: يُرد على اليومين 4 و5 فقط، لكل يوم جملة من ذلك اليوم تبيّن حاجة المريض إلى "
         "البقاء. ولا يكفي ملخص الخروج وحده.",
         "BUPA", "inpatient", "INTERNAL MEDICINE", (Line("SMP-BED1", "WARD BED DAY (SEMI-PRIVATE)", "ACCOMMODATION", 900,
                                                         quantity=5, outcome="partial", paid=3, reasons=("MN-1-1",)),),
         "document", "re_adjudication", "daily_notes", diagnoses=("J18.9",), papers=(
             Paper("ward-days-notes", TXT, "Progress notes of days 4 and 5", "ملاحظات التقدم لليومين 4 و5",
                   "Day 4: Febrile overnight, temperature 38.6 C. Continued on IV ceftriaxone 2 g daily.\n"
                   "Day 4: Chest clear on the left, crackles on the right base.\n"
                   "Day 5: Still requiring oxygen 2 L/min by nasal cannula, SpO2 91% on room air.\n"
                   "Day 5: Plan to step down to oral antibiotics once afebrile for 24 hours.", ENOUGH),
             Paper("ward-days-thin", TXT, "Progress notes, no acute care", "ملاحظات بلا رعاية حادة",
                   "Day 4: Patient comfortable, ambulating in the ward, tolerating diet.\n"
                   "Day 5: Discharge planning, awaiting family to arrange transport.", NOT_ENOUGH))),
)
# the treating doctors of the cases' departments (synthetic names), for the doctor's card and the directory (C43, C44)
DOCTORS = {"FAMILY MEDICINE": "Dr. Sara Al-Harbi", "ORTHOPEDICS": "Dr. Fahad Al-Qahtani",
           "INTERNAL MEDICINE": "Dr. Omar Al-Shehri", "DERMATOLOGY": "Dr. Lama Al-Otaibi",
           "EMERGENCY": "Dr. Khalid Al-Mutairi", "RADIOLOGY": "Dr. Nora Al-Ghamdi"}


def identifiers(n: int, case: Case) -> dict[str, str]:
    """A case's synthetic record number, treating doctor, sex and age (what a hospital's sheet carries)."""
    return {"mrn": f"MRN-{40000 + n}", "doctor": DOCTORS.get(case.department, "Dr. Hana Al-Zahrani"),
            "sex": "F" if n % 2 else "M", "age": str(24 + (n * 7) % 50)}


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


def _photo(width: int = 320, height: int = 200) -> bytes:
    """A grey, grainy PNG with no legible line: what a blurred phone photo of a note gives the reader. Written by hand
    (no imaging library) so the bench needs none; with OCR installed it is refused as unclear, without it as a scan."""
    rows = b"".join(b"\x00" + bytes((150 + (x * 7 + y * 13) % 60) for x in range(width)) for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit greyscale
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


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
    elif paper.kind == PHOTO:
        content = _photo()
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


def _dates(today: date | None) -> tuple[date, date]:
    """The service date and the payer's answer: twenty and six days ago, so every deadline is still live."""
    today = today or date.today()
    return today - timedelta(days=20), today - timedelta(days=6)


def _paid(line: Line) -> tuple[float, float]:
    """(quantity, amount) the payer paid on the line."""
    qty = line.quantity if line.outcome == "approved" else line.paid if line.outcome == "partial" else 0.0
    return qty, round(line.price * qty, 2)


def _claims(n: int, case: Case) -> list[tuple[str, tuple[Line, ...], str | None]]:
    """The case's claim (with its note on file), and for a duplicate the paid claim it repeats."""
    ref = claim_ref(n)
    claims = [(ref, case.lines, case.on_file)]
    if case.twin:
        first = case.lines[0]
        claims.append((f"{ref}B", (Line(first.code, first.name, first.category, first.price, first.quantity,
                                        "approved"),), None))
    return claims


def write_bench(sessions: sessionmaker[Session], tenant: str, today: date | None = None) -> dict[str, int]:
    """The cases as claims of a synthetic tenant (an earlier copy is replaced); dated so their deadlines are live."""
    service, decided = _dates(today)
    syn = ORIGIN_SYNTHETIC
    with sessions() as db:
        if ORIGIN_UPLOADED in origins(db, tenant):
            raise SandboxConflict(f"tenant {tenant!r} holds uploaded data; the test cases go to a synthetic tenant")
        if db.get(Tenant, tenant) is None:
            db.add(Tenant(id=tenant, name=SANDBOX_NAME))
        _clear(db, tenant)
        for n, case in enumerate(CASES, start=1):
            member = f"{PREFIX}M{n:02d}"
            for this_ref, lines, note in _claims(n, case):
                claim = Claim(tenant_id=tenant, claim_ref=this_ref, member_key=member, payer=case.payer,
                              encounter_type=case.encounter, department=case.department, service_date=service,
                              submitted_on=service + timedelta(days=2), diagnoses=list(case.diagnoses), pa_refs=[],
                              attachments=[], origin=syn, world_id="intake-bench", identifiers=identifiers(n, case))
                db.add(claim)
                db.flush()
                for seq, line in enumerate(lines, start=1):
                    amount = round(line.price * line.quantity, 2)
                    db.add(ClaimItem(claim_id=claim.id, seq=seq, service_code=line.code, service_name=line.name,
                                     service_category=line.category, quantity=line.quantity, unit_price=line.price,
                                     amount=amount, invoice_no=f"{this_ref}-{seq}"))
                    qty, paid = _paid(line)
                    db.add(ClaimDecision(claim_id=claim.id, round=1, item_seq=seq, outcome=line.outcome,
                                         approved_qty=qty, approved_amount=paid,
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


# ---- the same cases as files to upload ----------------------------------------------------------------------------------
# For trying the intake end to end on a real (uploaded) tenant, where a synthetic tenant's shortcut is refused: the
# three files a hospital uploads (rcm.claims.ingest's columns), the papers named after their claims, and a guide.
CLAIM_COLUMNS = ("claim_ref", "payer", "member_id", "mrn", "doctor", "sex", "age", "encounter_type", "department",
                 "service_date", "submitted_on",
                 "diagnoses", "item_seq", "service_code", "service_name", "service_category", "quantity", "unit_price",
                 "amount", "outcome", "approved_qty", "approved_amount", "reason_codes", "remark", "decided_on")
APPROVAL_COLUMNS = ("pa_ref", "member_id", "payer", "service_code", "requested_qty", "approved_qty", "status",
                    "decided_on", "valid_until")
COVERAGE_COLUMNS = ("member_id", "payer", "policy_start", "policy_end", "policy_class")
FILES = {"claims": "1_claims.csv", "approvals": "2_approvals.csv", "coverage": "3_coverage.csv"}
# the platform's own words (web i18n tri.bucket.* / tri.pathway.*), so the guide reads like the screen
BUCKET_AR = {"ready": "جاهز فورًا بدون مرفقات", "document": "يحتاج مرفقًا طبيًا واحدًا", "close": "غير قابل للاسترداد",
             "review": "يقرره موظف"}
PATHWAY_AR = {"re_adjudication": "رسالة Communication لإعادة التقييم", "cancel_reissue": "إلغاء (WI) ومطالبة جديدة",
              "information_submission": "رسالة Communication ردًا على طلب شركة التأمين",
              "dispute": "اعتراض بموجب العقد", "ask_reason": "طلب سبب الرفض من شركة التأمين",
              "fix_resend": "تصحيح الحقل وإعادة الإرسال", "none": "لا يُعاد التقديم",
              "patient_collection": "حسابات المرضى: تحصيل حصة المريض"}
READING_AR = {ENOUGH: "كافية: تبرير ورسالة Communication", NOT_ENOUGH: "غير كافية: سؤال للطبيب",
              UNREADABLE: "تُرفض: صورة بلا نص"}


def note_paper(case: Case) -> Paper | None:
    """A note on file travels as a paper: the platform has no screen that puts a note on a claim's file."""
    if not case.on_file:
        return None
    return Paper(f"{case.key}-note", TXT, "The visit note", "ملاحظة الزيارة", case.on_file, ENOUGH)


def upload_rows(today: date | None = None) -> dict[str, list[dict[str, Any]]]:
    """The claims, approvals and coverage `write_bench` writes, as rows of the three upload files."""
    service, decided = _dates(today)
    rows: dict[str, list[dict[str, Any]]] = {"claims": [], "approvals": [], "coverage": []}
    for n, case in enumerate(CASES, start=1):
        member = f"{PREFIX}M{n:02d}"
        for ref, lines, _note in _claims(n, case):
            for seq, line in enumerate(lines, start=1):
                amount = round(line.price * line.quantity, 2)
                qty, paid = _paid(line)
                ids = identifiers(n, case)
                rows["claims"].append({
                    "claim_ref": ref, "payer": case.payer, "member_id": member, "mrn": ids["mrn"],
                    "doctor": ids["doctor"], "sex": ids["sex"], "age": ids["age"],
                    "encounter_type": case.encounter,
                    "department": case.department, "service_date": service.isoformat(),
                    "submitted_on": (service + timedelta(days=2)).isoformat(), "diagnoses": ";".join(case.diagnoses),
                    "item_seq": seq, "service_code": line.code, "service_name": line.name,
                    "service_category": line.category, "quantity": line.quantity, "unit_price": line.price,
                    "amount": amount, "outcome": line.outcome, "approved_qty": qty,
                    "approved_amount": paid, "reason_codes": ";".join(line.reasons),
                    "remark": line.remark, "decided_on": decided.isoformat()})
        if case.coverage:
            start, end = case.coverage
            rows["coverage"].append({"member_id": member, "payer": case.payer,
                                     "policy_start": (service + timedelta(days=start)).isoformat(),
                                     "policy_end": (service + timedelta(days=end)).isoformat(), "policy_class": "B"})
        if case.approval:
            made, until, qty = case.approval
            rows["approvals"].append({"pa_ref": f"PA-S{n:03d}", "member_id": member, "payer": case.payer,
                                      "service_code": case.lines[0].code, "requested_qty": case.lines[0].quantity,
                                      "approved_qty": qty, "status": "approved",
                                      "decided_on": (service + timedelta(days=made)).isoformat(),
                                      "valid_until": (service + timedelta(days=until)).isoformat()})
    return rows


def _guide(today: date) -> str:
    """The folder's guide (Arabic, for the owner trying the platform): what to upload, and what each line should show."""
    papers = sum(len(c.papers) + bool(c.on_file) for c in CASES)
    decided = _dates(today)[1]
    out = [f"# ملفات تجربة خدمة الاسترداد ({today.isoformat()})", "",
           f"بيانات مصطنعة بالكامل (لا مريض ولا منشأة حقيقية): {len(CASES)} بندًا مرفوضًا صُمم كل واحد منها لحالة "
           f"يعرف أخصائي المرفوضات ردها، و{papers} ورقة تُرفع للبنود التي تحتاج ورقة.", "",
           "## الرفع", "",
           "1. في منشأة تجربة (لا ترفعها في حساب مستشفى حقيقي): الاسترداد ← ارفع `1_claims.csv` في خانة المطالبات.",
           "2. ثم `2_approvals.csv` في خانة الموافقات و`3_coverage.csv` في خانة التغطية (بدونهما تتغير نتيجة البنود "
           "التي تعتمد على موافقة أو تغطية).",
           "3. افتح كل بند وقارنه بالجدول تحت. البنود التي تحتاج ورقة: ارفع لها الأوراق من `papers/` (اسم كل ملف "
           "يبدأ برقم مطالبته). ارفع الأوراق غير الكافية أولًا ثم الكافية: بعد الورقة الكافية يصبح البند جاهزًا.", "",
           f"التواريخ محسوبة من يوم التوليد: رد شركة التأمين بتاريخ {decided.isoformat()}، فآخر موعد للرد "
           f"{(decided + timedelta(days=RESPONSE_DAYS)).isoformat()} (المادة 90-13). بعده ولّد الملفات من جديد:", "",
           "```bash", ".venv/bin/python -m rcm.recovery_agent.evaluation.bench --export data/samples/recovery", "```", "",
           "إعادة رفع `1_claims.csv` نفسه تحتاج اختيار الاستبدال (المطالبات بالأرقام نفسها).", "",
           "## المتوقع لكل بند", "",
           "| المطالبة | الحالة | الفرز المتوقع | المسار | الورقة المطلوبة | لماذا |", "|---|---|---|---|---|---|"]
    for n, case in enumerate(CASES, start=1):
        bucket, ask = case.bucket, document_name(case.doc_type, "ar") if case.doc_type else ""
        if case.on_file:  # its note is not on file here until it is uploaded
            bucket, ask = "document", "ملاحظة الزيارة (بعد رفعها: جاهز فورًا)"
        out.append(f"| {claim_ref(n)} | {case.title_ar} | {BUCKET_AR[bucket]} | {PATHWAY_AR[case.pathway]} | {ask} | "
                   f"{case.lesson_ar} |")
    out += ["", "## الأوراق والقراءة المتوقعة", "", "| الملف | المطالبة | الورقة | القراءة المتوقعة |", "|---|---|---|---|"]
    for n, case in enumerate(CASES, start=1):
        extra = note_paper(case)
        for paper in case.papers + ((extra,) if extra else ()):
            reading = READING_AR[paper.expected]
            if paper.pa_ref:  # an approval notice corrects the claim instead of justifying it
                reading = f"كافية: تصحيح برقم الموافقة {paper.pa_ref} (إلغاء WI ومطالبة جديدة)"
            out.append(f"| `papers/{claim_ref(n)}_{paper.filename}` | {claim_ref(n)} | {paper.title_ar} | {reading} |")
    return "\n".join(out) + "\n"


def export_files(folder: Path, today: date | None = None) -> dict[str, int]:
    """The three upload files, every paper named after its claim, and the guide (README.md)."""
    today = today or date.today()
    rows = upload_rows(today)
    columns = {"claims": CLAIM_COLUMNS, "approvals": APPROVAL_COLUMNS, "coverage": COVERAGE_COLUMNS}
    (folder / "papers").mkdir(parents=True, exist_ok=True)
    for table, name in FILES.items():
        with (folder / name).open("w", encoding="utf-8-sig", newline="") as fh:  # a BOM: Excel then reads UTF-8
            writer = csv.DictWriter(fh, fieldnames=columns[table])
            writer.writeheader()
            writer.writerows(rows[table])
    count = 0
    for n, case in enumerate(CASES, start=1):
        extra = note_paper(case)
        for paper in case.papers + ((extra,) if extra else ()):
            content, name, _media = paper_file(paper)
            (folder / "papers" / f"{claim_ref(n)}_{name}").write_bytes(content)
            count += 1
    (folder / "README.md").write_text(_guide(today), encoding="utf-8")
    return {"claims": len({r["claim_ref"] for r in rows["claims"]}), "lines": len(rows["claims"]),
            "approvals": len(rows["approvals"]), "coverage": len(rows["coverage"]), "papers": count}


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
    ap.add_argument("--export", type=Path, default=None,
                    help="only write the cases as files to upload (claims, approvals, coverage, papers) in this folder")
    args = ap.parse_args(argv)
    if args.export:
        print("exported:", export_files(args.export), "->", args.export)
        return 0
    engine = make_engine(secret_value(get_settings().database_url))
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
