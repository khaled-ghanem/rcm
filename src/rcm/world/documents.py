"""Clinical documents of a synthetic encounter, split into citable sections, with the facts each section establishes.

The real encounter gives the department, the services and ICD codes and the first line of the complaint. Everything
that decides an appeal (a justification of necessity, emergency criteria, a new condition, the requested result or
plan) is written by template, so the answer key knows exactly which section proves what. Sections that look close to a
justification but are not ("analgesics advised", with no outcome) are written on purpose: they are the traps that tell
reading from guessing. A real complaint line that already reads like a justification is replaced when the case must
have none.

Clinical documents are English, as in Saudi hospital records; contracts and payer remarks carry the Arabic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta

import numpy as np

from rcm.world.mechanisms import FACT_DOCUMENT, FACT_EMERGENCY, FACT_NECESSITY, FACT_NEW_CONDITION

KINDS = ("imaging", "lab", "medication", "dental", "physiotherapy", "consultation", "procedure")
_IMAGING = re.compile(r"X-?RAY|\bUS\b|ULTRASOUND|DOPPLER|MAMMO|\bMRI\b|\bCT\b|\bPET\b|ECHO|SCAN|RADIOGRAPH|\bOPG\b|PANORAMIC")
_DENTAL = re.compile(r"TOOTH|TEETH|DENTAL|FILLING|SCALING|CANAL|CROWN|EXTRACTION|PULP|GINGIV|COMPOSITE|AMALGAM|PROPHYLA")
_PHYSIO = re.compile(r"PHYSIO|PHYSICAL THERAPY")
_JUSTIFYING = re.compile(  # a complaint line that already argues for the service
    r"IMPROV|FAIL|DESPITE|RECEIVED|TRIED|ON TREATMENT|RED FLAG|PROGRESS|SEVERE|URGENT|ABNORMAL|ELEVATED|HBA1C|HB ?A1C|"
    r"NO RESPONSE|NOT RESPOND|PERSIST|CHRONIC|RECURRENT|WORSEN", re.I)


def service_kind(name: str, category: str, department: str = "") -> str:
    n, c, d = str(name).upper(), str(category).upper(), str(department).upper()
    if "CONSULTATION" in n:
        return "consultation"
    if c == "PHARMACY":
        return "medication"
    if _PHYSIO.search(n) or "PHYSIOTHERAPY" in d:
        return "physiotherapy"
    if _IMAGING.search(n):
        return "imaging"
    if "DENTAL" in d or _DENTAL.search(n):
        return "dental"
    if c == "INVESTIGATIONS":
        return "lab"
    return "procedure"


DEPARTMENT_COMPLAINTS = (
    (r"EMERG", ("acute abdominal pain", "chest pain", "high fever", "shortness of breath", "fall with injury")),
    (r"DENT|MAXILLO", ("dental pain", "bleeding gums", "dental caries")),
    (r"CARDIO", ("chest pain on exertion", "palpitations", "follow-up of hypertension")),
    (r"PSYCH", ("low mood and poor sleep", "anxiety")),
    (r"OB|GYN", ("antenatal visit", "lower abdominal pain")),
    (r"ORTHO", ("lower back pain", "knee pain", "shoulder pain")),
    (r"NEURO", ("headache", "numbness of the hands")),
    (r"ENDOC", ("follow-up of diabetes", "thyroid follow-up")),
    (r"PAED|PEDIA", ("fever", "cough")),
    (r"PHYSIO", ("back pain", "knee stiffness")),
    (r"DERMA", ("skin rash", "itching")),
    (r"NEPHRO", ("follow-up of kidney function",)),
    (r"URO", ("urinary symptoms",)),
    (r"ONCO", ("follow-up of treatment",)),
    (r"ENDOSCOP|GASTRO", ("dyspepsia", "change in bowel habit")),
    (r"E\.? ?N\.? ?T", ("ear pain", "nasal obstruction")),
    (r"OPHTH|OPTH", ("blurred vision",)),
    (r"RHEUMA", ("joint pain and morning stiffness",)),
    (r"INTERNAL|FAMILY|GENERAL", ("generalized fatigue", "epigastric pain", "fever and cough", "check up")),
)
DEFAULT_COMPLAINTS = ("follow-up visit",)

LAB_TESTS = (  # (service-name pattern, ICD prefixes, test, abnormal value, unit, reference range)
    (r"HBA1C|GLYCO|DIABETIC", ("E10", "E11", "E13", "R73"), "HbA1c", "8.9", "%", "4.0-5.6"),
    (r"LIPID|CHOLEST|LDL|TRIGLY", ("E78",), "LDL cholesterol", "4.6", "mmol/L", "< 3.0"),
    (r"CREAT|RENAL|KIDNEY|UREA", ("N18", "N17", "N28"), "Creatinine", "182", "umol/L", "62-106"),
    (r"FERRITIN|IRON|\bHB\b|CBC|BLOOD COUNT", ("D50", "D64", "O99.0"), "Ferritin", "6", "ng/mL", "30-400"),
    (r"TSH|THYRO|\bT4\b|\bT3\b", ("E03", "E04", "E05", "E06"), "TSH", "9.8", "mIU/L", "0.4-4.0"),
    (r"VITAMIN D|CHOLECALCIFEROL", ("E55", "M81"), "Vitamin D (25-OH)", "18", "nmol/L", "75-250"),
    (r"POTASSIUM|ELECTROLYTE", ("E87", "I10"), "Potassium", "3.1", "mmol/L", "3.5-5.1"),
    (r"LIVER|HEPATIC|SGPT|ALT\b", ("K70", "K72", "K73", "K74", "K75", "K76", "B18"), "ALT", "142", "U/L", "7-56"),
    (r"PSA", ("N40", "R97"), "PSA", "6.8", "ng/mL", "< 4.0"),
)
NORMAL_PANEL = "Complete blood count: haemoglobin 13.1 g/dL, white cells 7.2 x10^9/L, platelets 260 x10^9/L (within reference ranges)."
REGIONS = (("LUMB", "lumbar spine"), ("CERV", "cervical spine"), ("SPINE", "spine"), ("KNEE", "knee"), ("SHOULDER", "shoulder"),
           ("BRAIN", "brain"), ("ABDOMEN", "abdomen"), ("PELVI", "pelvis"), ("CHEST", "chest"), ("HIP", "hip"))
PRIOR_FINDINGS = {  # what an earlier plain film or ultrasound of the region showed
    "lumbar spine": "degenerative changes with reduced disc height at L4-L5", "cervical spine": "loss of cervical lordosis",
    "spine": "degenerative changes", "knee": "joint space narrowing of the medial compartment",
    "shoulder": "no fracture; soft-tissue findings not explained", "brain": "no earlier imaging available",
    "abdomen": "a lesion that needs further characterisation", "pelvis": "a lesion that needs further characterisation",
    "chest": "an opacity that needs further characterisation", "hip": "no fracture; joint effusion",
}
RED_FLAGS = ("night pain", "progressive numbness of the left leg", "unexplained weight loss", "weakness of ankle dorsiflexion")
LIMITATIONS = ("unable to climb stairs", "reduced range of motion of the shoulder", "cannot walk more than 200 metres")
TEETH = ("16", "26", "36", "46", "37", "47")


@dataclass
class WorldDocument:
    doc_ref: str
    doc_type: str
    title: str
    sections: list[dict]  # [{"ref", "heading", "text"}]
    facts: dict[str, list[str]] = field(default_factory=dict)  # section ref -> facts (answer key only, never stored)

    def section(self, ref: str) -> dict:
        return next(s for s in self.sections if s["ref"] == ref)

    def sections_with(self, fact: str) -> list[str]:
        """Sections that establish `fact` (e.g. "necessity:<service code>", "document:lab_result")."""
        return [ref for ref, facts in self.facts.items() if fact in facts]


REGION_COMPLAINTS = {"lumbar spine": "lower back pain", "cervical spine": "neck pain", "spine": "back pain",
                     "knee": "knee pain", "shoulder": "shoulder pain", "brain": "headache", "abdomen": "abdominal pain",
                     "pelvis": "pelvic pain", "chest": "chest pain", "hip": "hip pain"}


def complaint_for(department: str, real: str, rng: np.random.Generator, allow_justifying: bool = True,
                  services: tuple[str, ...] = ()) -> str:
    """The real complaint's first line when there is one (and it may argue), else one that fits the imaging region or
    the department."""
    if real and (allow_justifying or not _JUSTIFYING.search(real)):
        return real
    for name in services:
        region = _region(name)
        if region in REGION_COMPLAINTS and _IMAGING.search(name.upper()):
            return REGION_COMPLAINTS[region]
    for pattern, options in DEPARTMENT_COMPLAINTS:
        if re.search(pattern, department.upper()):
            return str(rng.choice(options))
    return str(rng.choice(DEFAULT_COMPLAINTS))


def _region(service_name: str) -> str:
    upper = service_name.upper()
    return next((label for key, label in REGIONS if key in upper), "the affected area")


def _lab_test(service: str, diagnoses: list[str]) -> tuple[str, str, str, str, str] | None:
    """(diagnosis, test, value, unit, reference) that fits the service (by name) or a diagnosis; None when none fits."""
    upper = service.upper()
    for pattern, prefixes, test, value, unit, ref in LAB_TESTS:
        if re.search(pattern, upper):
            dx = next((d for d in diagnoses if d.startswith(prefixes)), diagnoses[0] if diagnoses else "the condition")
            return dx, test, value, unit, ref
    for dx in diagnoses:
        for _pattern, prefixes, test, value, unit, ref in LAB_TESTS:
            if dx.startswith(prefixes):
                return dx, test, value, unit, ref
    return None


def justification(kind: str, service: str, diagnoses: list[str], rng: np.random.Generator, day: date,
                  complaint: str = "", emergency: bool = False, advanced: bool = False) -> str:
    """A sentence that clinically justifies `service` (the fact the payer's MN reviewer needed)."""
    dx = diagnoses[0] if diagnoses else "the working diagnosis"
    if emergency:
        return (f"Acute presentation ({complaint or 'see triage'}); the examination findings need {service} now to exclude "
                "a serious cause such as a fracture, bleeding or organ injury.")
    if kind == "imaging":
        if not advanced:
            return f"Indication: {complaint or dx} with focal tenderness on examination; {service} is needed to assess {dx}."
        weeks = int(rng.integers(4, 13))
        return (f"Symptoms for {weeks} weeks despite analgesics and {int(rng.integers(4, 9))} physiotherapy sessions, with no "
                f"improvement; {rng.choice(RED_FLAGS)} on examination. {service} is needed to guide management.")
    if kind == "lab":
        test = _lab_test(service, diagnoses)
        if test is None:
            return f"Symptoms of {complaint or dx} for {int(rng.integers(3, 15))} days; {service} is needed to evaluate {dx}."
        tdx, name, value, unit, ref = test
        when = (day - timedelta(days=int(rng.integers(60, 120)))).isoformat()
        return f"Known {tdx}; the last {name} on {when} was {value} {unit} (reference {ref}). {service} is repeated to adjust treatment."
    if kind == "medication":
        months = int(rng.integers(3, 13))
        test = _lab_test(service, diagnoses)
        if test is None:
            return (f"Diagnosed {dx}; symptoms persisted after {months} months of first-line treatment. {service} is "
                    "prescribed as the next step of the treatment plan.")
        tdx, name, value, unit, _ref = test
        return (f"Diagnosed {tdx}; first-line treatment for {months} months did not reach the target ({name} {value} {unit}). "
                f"{service} is the next step of the treatment guideline.")
    if kind == "dental":
        tooth = rng.choice(TEETH)
        return (f"Deep carious lesion with pulpal involvement on tooth {tooth}; the periapical radiograph shows a periapical "
                f"radiolucency. {service} is indicated.")
    if kind == "physiotherapy":
        return (f"Functional limitation: {rng.choice(LIMITATIONS)} after {int(rng.integers(6, 13))} weeks of medication "
                f"without improvement. {service} is planned with reassessment after six sessions.")
    if kind == "consultation":
        return f"New symptoms since the last visit need a specialist assessment of {dx}; {service} is required."
    return f"Indication: {dx} with findings that need {service} for diagnosis and treatment."


NEAR_MISSES = {  # sound related, justify nothing
    "imaging": ("Analgesics advised.", "{service} requested to rule out pathology."),
    "lab": ("Routine check requested by the patient.", "{service} requested."),
    "medication": ("Medication requested by the patient.", "Continue the current plan."),
    "dental": ("Patient requests treatment.", "Oral hygiene instructions given."),
    "physiotherapy": ("Physiotherapy requested.", "Advised exercises at home."),
    "consultation": ("Seen in clinic.",),
    "procedure": ("{service} requested.",),
}


def shorthand(kind: str, service: str, diagnoses: list[str], rng: np.random.Generator, complaint: str = "") -> str:
    """The same justification as a busy clinician writes it: abbreviations, arrows, the service by its first word."""
    short = service.split()[0] if service.split() else service
    dx = diagnoses[0] if diagnoses else "?"
    if kind == "imaging":
        return f"c/o {complaint or dx} x{int(rng.integers(4, 13))}/52, failed analgesia + physio, {rng.choice(RED_FLAGS)} -> {short}"
    if kind == "lab":
        return f"k/c {dx}, last result out of range -> rpt {short}"
    if kind == "medication":
        return f"{dx} uncontrolled on 1st line x{int(rng.integers(3, 13))}m -> add {short}"
    if kind == "dental":
        return f"deep caries #{rng.choice(TEETH)} w/ pulpal involvement, PA radiolucency -> {short}"
    if kind == "physiotherapy":
        return f"{rng.choice(LIMITATIONS)}, no improvement on meds -> {short} plan"
    return f"{dx}, findings -> {short}"


def near_miss(kind: str, service: str, rng: np.random.Generator) -> str:
    return str(rng.choice(NEAR_MISSES.get(kind, NEAR_MISSES["procedure"]))).format(service=service)


@dataclass
class NoteSpec:
    """What the encounter note must and must not say. Filled by the generator from the claim's mechanisms."""

    complaint: str
    diagnoses: list[str]
    services: list[tuple[str, str, str]]  # (code, name, kind)
    emergency: bool = False
    advanced: set[str] = field(default_factory=set)  # service codes of advanced imaging
    justified: dict[str, str] = field(default_factory=dict)  # service code -> where its justification goes: hpi | plan | report
    unjustified: set[str] = field(default_factory=set)  # service codes whose need must not be documented anywhere
    hpi_missing: bool = False  # the history of present illness is not recorded (a documentation gap)
    new_condition: str | None = None  # complaint text of a consultation for a new condition
    followup_of: str | None = None  # the earlier complaint when the visit is a follow-up of it
    shorthand: set[str] = field(default_factory=set)  # service codes whose justification is written in shorthand


def build_note(doc_ref: str, spec: NoteSpec, rng: np.random.Generator, day: date) -> tuple[WorldDocument, WorldDocument | None]:
    """The encounter note, and a separate medical report when a justification belongs in one."""
    facts: dict[str, list[str]] = {}
    report_facts: list[str] = []
    hpi_parts: list[str] = []
    plan_parts: list[str] = []
    report_parts: list[str] = []
    if spec.new_condition:
        hpi_parts.append(f"New complaint of {spec.new_condition}, unrelated to the previous visit.")
        facts.setdefault("S2", []).append(FACT_NEW_CONDITION)
    elif spec.followup_of:
        hpi_parts.append(f"Follow-up of {spec.followup_of}; symptoms unchanged since the last visit.")
    for code, name, kind in spec.services:
        where = spec.justified.get(code)
        if where is None:
            if code in spec.unjustified and rng.random() < 0.5:
                plan_parts.append(near_miss(kind, name, rng))
            continue
        if code in spec.shorthand:
            sentence = shorthand(kind, name, spec.diagnoses, rng, spec.complaint) + "."
        else:
            sentence = justification(kind, name, spec.diagnoses, rng, day, spec.complaint, spec.emergency, code in spec.advanced)
        fact = f"{FACT_NECESSITY}:{code}"
        if where == "report":
            report_parts.append(sentence)
            report_facts.append(fact)
        else:
            (hpi_parts if where == "hpi" else plan_parts).append(sentence)
            facts.setdefault("S2" if where == "hpi" else "S5", []).append(fact)
    if spec.hpi_missing:
        hpi = "Not recorded."
        facts.pop("S2", None)
    else:
        hpi = " ".join(hpi_parts) or f"Presents with {spec.complaint}."
    ordered = "; ".join(name for _code, name, _kind in spec.services)
    plan = f"Ordered: {ordered}." + (" " + " ".join(plan_parts) if plan_parts else "")
    diagnoses = ", ".join(spec.diagnoses) if spec.diagnoses else "not coded"
    sections = [
        {"ref": "S1", "heading": "Chief complaint", "text": spec.complaint},
        {"ref": "S2", "heading": "History of present illness", "text": hpi},
        {"ref": "S3", "heading": "Examination", "text": _exam(rng)},
        {"ref": "S4", "heading": "Assessment", "text": f"Diagnoses (ICD-10): {diagnoses}."},
        {"ref": "S5", "heading": "Plan", "text": plan},
    ]
    if not spec.hpi_missing:
        facts.setdefault("S2", []).append(f"{FACT_DOCUMENT}:clinical_note")
    note = WorldDocument(doc_ref, "clinical_note", "Clinic visit note", sections, facts)
    report = None
    if report_parts:
        report = WorldDocument(
            f"{doc_ref}R", "medical_report", "Medical report",
            [{"ref": "R1", "heading": "Clinical summary", "text": f"{spec.complaint}; diagnoses {diagnoses}."},
             {"ref": "R2", "heading": "Justification", "text": " ".join(report_parts)}],
            {"R2": report_facts},
        )
    return note, report


def _exam(rng: np.random.Generator) -> str:
    return (f"BP {int(rng.integers(105, 150))}/{int(rng.integers(65, 95))} mmHg, pulse {int(rng.integers(62, 105))}/min, "
            f"temperature {rng.choice(['36.6', '36.8', '37.0', '37.2'])} C. Focused examination as per complaint.")


def build_lab_result(doc_ref: str, diagnoses: list[str], service: str, rng: np.random.Generator, day: date) -> WorldDocument:
    test = _lab_test(service, diagnoses)
    when = (day - timedelta(days=int(rng.integers(7, 60)))).isoformat()
    if test is None:
        text = f"{NORMAL_PANEL} Collected {when}. Requested for: {service}."
    else:
        _dx, name, value, unit, ref = test
        text = f"{name}: {value} {unit} (reference {ref}), flagged abnormal. Collected {when}. Requested for: {service}."
    return WorldDocument(doc_ref, "lab_result", "Laboratory results",
                         [{"ref": "L1", "heading": "Results", "text": text}], {"L1": [f"{FACT_DOCUMENT}:lab_result"]})


def build_radiology_report(doc_ref: str, service: str, rng: np.random.Generator, day: date) -> WorldDocument:
    region = _region(service)
    when = (day - timedelta(days=int(rng.integers(10, 90)))).isoformat()
    finding = PRIOR_FINDINGS.get(region, "findings not explained by the plain film; cross-sectional imaging advised")
    modality = "Ultrasound" if region in ("abdomen", "pelvis") else "Plain radiograph"
    text = f"{modality} of the {region} on {when}: {finding}."
    return WorldDocument(doc_ref, "radiology_report", "Radiology report (prior imaging)",
                         [{"ref": "X1", "heading": "Findings", "text": text}], {"X1": [f"{FACT_DOCUMENT}:radiology_report"]})


def build_treatment_plan(doc_ref: str, service: str, kind: str, rng: np.random.Generator) -> WorldDocument:
    if kind == "physiotherapy":
        text = (f"{int(rng.integers(8, 13))} sessions over {int(rng.integers(4, 7))} weeks: {service}. Goals: pain reduction, "
                "restored range of motion, return to daily activities. Review after six sessions.")
    elif kind == "dental":
        text = f"Tooth {rng.choice(TEETH)}: {service}, then a permanent restoration. Review in two weeks."
    else:
        text = f"Planned: {service}. Review after the first cycle."
    return WorldDocument(doc_ref, "treatment_plan", "Treatment plan",
                         [{"ref": "P1", "heading": "Plan", "text": text}], {"P1": [f"{FACT_DOCUMENT}:treatment_plan"]})


def build_triage_note(doc_ref: str, complaint: str, emergency: bool, rng: np.random.Generator) -> WorldDocument:
    if emergency:
        level = rng.choice(("CTAS 2 (emergent)", "CTAS 3 (urgent)"))
        text = (f"Triage {level}. Presenting problem: {complaint}. HR {int(rng.integers(100, 130))}/min, "
                f"SpO2 {int(rng.integers(90, 95))}%. Immediate assessment by the emergency physician.")
        facts = {"T1": [FACT_EMERGENCY]}
    else:
        text = f"Triage CTAS 5 (non-urgent). Presenting problem: {complaint}. Vital signs within normal limits."
        facts = {}
    return WorldDocument(doc_ref, "triage_note", "Emergency triage note", [{"ref": "T1", "heading": "Triage", "text": text}], facts)
