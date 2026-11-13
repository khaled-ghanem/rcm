"""What the speech model is told before it hears a dictation: a clinic note in Arabic keeps its English terms in Latin.

A doctor in a Saudi or Egyptian clinic speaks Arabic with the disease, the test, the dose and the frequency in English
("عنده chest pain من ساعتين، طلبنا ECG و troponin"). With nothing to go on, Whisper writes those English words in
Arabic letters ("شست بين", "امر اي"), and nothing after it (the form, the codes) can read them. Measured on 2026-11-13
with three of the owner's test recordings: a short bilingual prompt was enough for "chest pain" and "MRI" to come out
in Latin letters.

`speech_prompt` gives faster-whisper two things:

* `initial_prompt`: one example sentence in that style (Arabic with English terms and a dose written the English way).
  It names no disease, test or drug of a real patient: a word in the prompt can come back in the transcript when the
  audio is unclear, so the example is about style, not content;
* `hotwords`: a closed list of the abbreviations a clinic note writes in Latin letters, plus at most fifteen
  investigation and anatomy words of the visit's department. No drug names: there is no SFDA list in the repository,
  and a list written from memory would bend the transcript toward drugs nobody said.

faster-whisper puts both in front of the audio's own context, each cut at 223 tokens; `MAX_PROMPT_WORDS` keeps the two
together well under that.
"""

from __future__ import annotations

import re

MAX_PROMPT_WORDS = 120
# the style example: Arabic with the English clinical words, a test and a dose in Latin letters
STYLE_EXAMPLE = ("المريض عنده shortness of breath من يومين، الضغط 130/80 والنبض 96، طلبنا CBC و CRP "
                 "وبدأنا العلاج 500 mg PO BID لمدة 5 أيام.")
# written in Latin letters in a clinic note: frequencies and routes, units, tests and measures, spine levels
ABBREVIATIONS: tuple[str, ...] = (
    "BID", "TID", "QID", "OD", "PRN", "PO", "IV", "IM", "SC", "STAT", "HS",
    "mg", "mcg", "g", "ml", "IU", "mmHg", "bpm",
    "CBC", "HbA1c", "CRP", "ESR", "TSH", "LFT", "RFT", "ECG", "MRI", "CT", "X-ray", "SpO2", "BP", "HR", "RR", "BMI",
    "L4-L5", "L5-S1", "C5-C6",
)
# investigation and anatomy words by department (matched on the department's own name, in English or Arabic)
SPECIALTY_TERMS: dict[str, tuple[str, ...]] = {
    "cardio": ("echocardiography", "troponin", "angiography", "ejection fraction", "Holter", "stress test",
               "atrial fibrillation", "murmur"),
    "ortho": ("fracture", "lumbar spine", "cervical spine", "knee", "shoulder", "straight leg raise",
              "range of motion", "physiotherapy", "disc prolapse"),
    "dental": ("caries", "pulpitis", "root canal", "periapical", "crown", "extraction", "scaling", "composite",
               "panoramic X-ray"),
    "pediatric": ("fever", "vaccination", "growth chart", "otitis media", "tonsillitis", "dehydration"),
    "internal": ("diabetes", "hypertension", "creatinine", "lipid profile", "ultrasound abdomen", "urine analysis"),
    "obgyn": ("gestational age", "ultrasound", "CTG", "antenatal", "beta hCG", "Pap smear"),
    "ent": ("otoscopy", "sinusitis", "tonsils", "audiometry", "nasal endoscopy"),
    "emergency": ("triage", "GCS", "laceration", "nebulizer", "ECG", "CT brain"),
    "derma": ("eczema", "psoriasis", "acne", "biopsy", "dermatoscopy"),
    "ophthal": ("visual acuity", "intraocular pressure", "fundoscopy", "cataract", "slit lamp"),
}
DEPARTMENT_KEYS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"cardi|قلب", re.I), "cardio"),
    (re.compile(r"ortho|spine|عظام|عمود", re.I), "ortho"),
    (re.compile(r"dent|اسنان|أسنان", re.I), "dental"),
    (re.compile(r"pediat|paediat|child|اطفال|أطفال", re.I), "pediatric"),
    (re.compile(r"internal|medicine|باطن", re.I), "internal"),
    (re.compile(r"obst|gyn|ob/?gyn|نساء|ولادة", re.I), "obgyn"),
    (re.compile(r"\bent\b|ear|nose|throat|انف|أنف", re.I), "ent"),
    (re.compile(r"emerg|\ber\b|طوارئ|طوارىء", re.I), "emergency"),
    (re.compile(r"derma|skin|جلد", re.I), "derma"),
    (re.compile(r"ophth|eye|عيون", re.I), "ophthal"),
)


def department_key(department: str | None) -> str | None:
    """The department's key in `SPECIALTY_TERMS`, or None when its name says nothing we know."""
    text = (department or "").strip()
    return next((key for pattern, key in DEPARTMENT_KEYS if text and pattern.search(text)), None)


def speech_prompt(department: str | None = None) -> tuple[str, str]:
    """(initial_prompt, hotwords) for one dictation."""
    key = department_key(department)
    terms = dict.fromkeys((*SPECIALTY_TERMS.get(key or "", ()), *ABBREVIATIONS))
    return STYLE_EXAMPLE, ", ".join(terms)  # tests keep every department under MAX_PROMPT_WORDS
