"""Stage 2 of the two-stage intake: is the paper the router asked for enough to answer the payer, and what to send.

A specialist reads the paper the payer's answer needs before writing a word. Here:

1. **The sufficiency gate.** The paper is split into its own sentences and each element the router listed (the
   complaint, how long, the examination, a red flag, a result, a failed treatment, the reason the service was ordered,
   the approval number ...) is looked for in them. A found element keeps the sentence exactly as written: a quote is
   always a piece of the paper, never a summary. A language model may help find elements in messy text, and its quote
   is kept only when it is in the paper word for word. The paper is enough when every group of the request has one
   element.
2. **Not enough: a documentation query (CDI) to the treating doctor**, naming what is missing, asking for a dated
   addendum if it was assessed at the visit and saying plainly that nothing is sent otherwise. Nothing is guessed.
3. **Enough: the justification**, in four parts (the reference; the clinical evidence, quoted with its source; what
   supports the request on file: the payer's own request, the CHI regulation, nothing invented; the request), in
   English (what is sent) and Arabic, and **the NPHIES message** it goes in: a Communication with reasonCode
   "re-adjudication" (communication-reason CodeSystem; the NPHIES claim re-submission guide) about the claim, the
   justification as `contentString` and the paper as `contentAttachment`. The guide links the payload to the item with
   a "ClaimItemSequence" extension that the published IG package (nphies-fs 1.0.0) does not define, so the item number
   is written in the text and the extension is left to the provider's NPHIES integration.

Every number, date and code in the justification comes from the claim or the paper (checked with the agent's own token
rule, `verify.tokens`).
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any

from rcm.advice.llm import UNTRUSTED, LlmClient, LlmError, data_block
from rcm.codes.dental import FDI
from rcm.dictation.facts import vital_signs
from rcm.explain.nphies import reason_name
from rcm.localize.glossary import document_name
from rcm.logging import get_logger
from rcm.recovery_agent.router import CRITERIA, DocRequest, iso
from rcm.recovery_agent.verify import tokens

log = get_logger(__name__)
QUOTE_CHARS = 320
SPLIT = re.compile(r"(?<=[.!?؟;])\s+|\s*\n+\s*")
_QUALIFIER = (r"(elevated|raised|high|low|decreased|increased|abnormal|positive|reactive|deranged|significant|"
              r"markedly|critical)")
_MEASURED = (r"(level|levels|count|result|results|value|reading|test|hba1c|a1c|glucose|sugar|wbc|crp|esr|tsh|t4|"
             r"creatinine|egfr|urea|troponin|d-?dimer|ha?emoglobin|hb|platelets?|potassium|sodium|ferritin|iron|psa|alt|"
             r"ast|bilirubin|inr|lipase|amylase|culture|x-?ray|ct|mri|ultrasound|scan|ecg|findings?|saturation|spo2)\b")
NEGATION = re.compile(r"\b(no|not|denies|denied|deny|without|negative for|absence of|absent|free of|nil|never|neither|nor)"
                      r"\b|\boff(\s+(all|the))?\s*$|لا يوجد|لا توجد|ينفي|تنفي|نفى|نفت|بدون|دون|عدم|\bلا\b|أوقف\s*$", re.I)
# "off" counts only right before the finding: "off inotropes", "weaned off oxygen" (stopped), not "off work"
TERMINATOR = re.compile(r"\b(?:but|however|although|though|except|apart from|aside from|yet|whereas|which)\b|لكن|إلا|غير أن",
                        re.I)
# a sentence that says it is the examination ("O/E: ...", "On examination ...") is preferred to one that only mentions a
# finding word, which histories use too ("pain and swelling for 6 weeks")
PREFERRED: dict[str, re.Pattern] = {"exam": re.compile(
    r"\bO/E\b|\bon exam(ination)?\b|\bexam(ination)?\s*[:\-]|\bexamination (shows|showed|reveals|revealed|findings)\b|"
    r"بالفحص|الفحص السريري", re.I)}
NEG_WORDS = 6  # how far back a negation reaches: "no fever, cough or vomiting" negates all three
# words that look like a negation and are not one: a modality in a service's name ("CT BRAIN WITHOUT CONTRAST")
NOT_NEGATION = re.compile(r"\bwith(out)?\s+contrast\b|\bwith or without\b|\bnon[- ]?contrast\b", re.I)
LOOK_BACK = 2  # sentences before the statement of need where its clinical reason may sit ("Indication: ...")
NEGATABLE = {"red_flags", "results", "admission", "change", "dental_finding", "infection", "icu_care"}  # pertinent negatives are common: "no red flags"
DETECT: dict[str, re.Pattern] = {k: re.compile(p, re.I) for k, p in {
    "complaint": r"\b(c/o|complain(s|ed|ing)?|present(ed|s|ing)? with|chief complaint|symptoms?)\b|يشكو|يشتكي|الشكوى|يعاني|"
                 r"حضر ب|جاء ب",
    "duration": r"\b(for|since|over|x)\s*(the\s*)?(past|last)?\s*\d+\s*(minutes?|mins?|hours?|hrs?|days?|weeks?|wks?|months?|"
                r"years?)\b|\b\d+\s*(days?|weeks?|months?|years?)\s*(ago|duration|history)\b|\bonset\b|\bsince\b|منذ|لمدة|"
                r"من (يوم|يومين|ساعتين|أسبوع|اسبوع|أسبوعين|شهر|شهرين|سنة|\d+)",
    "red_flags": r"weight loss|night (pain|sweats)|\bfever\b|vomiting|syncope|loss of consciousness|seizure|neurolog\w* "
                 r"(deficit|signs?)|weakness|numbness|pa?rae?sthes|visual (loss|changes?)|sudden[- ]onset|thunderclap|"
                 r"worst headache|trauma|\bfall\b|bleeding|haematuria|hematuria|melena|chest pain|shortness of breath|"
                 r"dyspn|hypotens|tachycard|neck stiffness|photophobia|incontinence|red flag|نزيف|إغماء|اغماء|تشنج|ضعف|"
                 r"تنميل|قيء|ترجيع|حمى|فقدان (ال)?وزن|ألم (في )?(ال)?صدر|ضيق (في )?(ال)?تنفس",
    "exam": r"\bexam(ination)?\b|\bO/E\b|tender(ness)?|swelling|erythema|range of motion|\bROM\b|reflex|power \d|murmur|"
            r"crackles|wheez|guarding|rebound|lymphadenopath|palpable|auscultat|بالفحص|الفحص السريري|ألم عند الضغط|تورم|احمرار",
    # an abnormal result: a qualifier next to what was measured ("HbA1c elevated", "positive culture"); a bare value
    # ("BP 149/90 mmHg", "1 mmol/L") is not one, and "low back pain" is not a result
    "results": rf"\b{_QUALIFIER}\s+(\w+\s+){{0,2}}{_MEASURED}|\b{_MEASURED}\s+(\w+\s+){{0,3}}{_QUALIFIER}\b|"
               r"\buncontrolled\s+(diabetes|dm|hypertension|htn|asthma|blood pressure|bp|sugar|epilepsy|seizures)\b|"
               r"(ارتفاع|انخفاض|نقص)\s+(في\s+)?(مستوى|نسبة|معدل|السكر|الضغط|الهيموجلوبين|الحديد|فيتامين)|"
               r"نتيجة\s+(غير طبيعية|إيجابية|ايجابية)",
    # a treatment tried and not working; "conservative management advised" is a plan, not a failure
    "failed_treatment": r"\bdespite\b|no improvement|without improvement|not improv(ed|ing)|\bfailed\b|failure of|"
                        r"did not (respond|improve|resolve|help)|not respond(ing)?|unresponsive|refractory|"
                        r"(tried|trial of|course of|after)\b.{0,40}\b(without|with no|no)\s+(improvement|relief|response)|"
                        r"(persist\w*|ongoing|continu\w*)\s+(despite|after|even after)|رغم|لم يتحسن|بدون تحسن|دون تحسن|"
                        r"لا يوجد تحسن|فشل|لم يستجب",
    "diagnosis": r"\b(diagnos(is|ed)|impression|assessment|working diagnosis|dx)\b|\b[A-TV-Z]\d{2}(\.\d{1,2})?\b|التشخيص|تشخيص",
    "plan": r"\b(plan|start(ed)?|continue|prescrib\w*|follow[- ]?up|refer\w*|admit\w*|advised|schedul\w*)\b|الخطة|خطة|متابعة",
    "history": r"history of|known case|k/c/o|\bh/o\b|\bPMH\b|past medical|previously diagnosed|سوابق|تاريخ مرضي|مريض (سكر|ضغط)",
    "procedure_done": r"\b(procedure|operation|performed|done under|incision|an(a)?esthesia|technique|excised|removed|"
                      r"inserted|repaired|sutured|closed in layers)\b|تم إجراء|أجريت|العملية",
    "admission": r"\badmi(t|tted|ssion)\b|\binpatient\b|kept for|observation|تنويم|دخول|أُدخل|ادخل",
    "approval_number": r"(pre-?auth\w*|authori[sz]ation|approval|موافقة)[^.\n]{0,40}?(no\.?|number|ref\.?|#|رقم)?\s*"
                       r"[:\-#]?\s*(?=[A-Z0-9\-_/]*\d)[A-Z0-9][A-Z0-9\-_/]{3,}",  # a reference has a digit
    "result_value": r"\b(result|findings?|impression|value|level|reading|shows|showed|reveal\w*)\b|\b\d+(\.\d+)?\s*"
                    r"(mg/dl|mmol/l|g/dl|%|iu/l|u/l|ng/ml)|نتيجة|النتيجة|الانطباع",
    "quantity": r"\b(qty|quantity|#\s*\d+|x\s*\d+|\d+\s*(tablets?|tabs?|caps?|sessions?|units?|vials?|ampoules?|doses?))\b|"
                r"الكمية|عدد",
    # a change since the last one (frequency, refill): the dose moved, a new indication, an acute event, a lost supply
    "change": r"\b(dose|dosage)\s+(was\s+)?(increas|decreas|chang|adjust|titrat|doubl)\w*|\b(increas|decreas|chang|adjust|"
              r"titrat|doubl)\w*\s+(the\s+)?(dose|dosage)\b|\bnew (indication|diagnosis|episode|complaint|symptoms?)\b|"
              r"\bswitched\b|\bexacerbation\b|\bacute(ly)?\b|\bemergency\b|\blost\s+(his|her|the)?\s*(medication|"
              r"supply|tablets|prescription)\b|(تغيير|تعديل|زيادة|زياده|رفع|خفض)\s+(ال)?(جرعة|جرعه)|حالة حادة|حاله حاده|طارئ",
    # the specialty paths (C25-C27). A tooth by its number: FDI two digits (11-48, primary 51-85; rcm.codes.dental, so
    # 19, 67 or 88 name no tooth) after "tooth", "#" or before its surfaces ("36 MOD"), or a quadrant and position
    # ("LL6")
    "tooth": rf"\b(tooth|teeth)\s*(no\.?|number|#)?\s*:?\s*{FDI}\b|#\s?{FDI}\b|\b{FDI}\s?(MOD|MO|DO|OD|OL|DL|"
             rf"BL|MB|DB|MOB|MODB|MODL)\b|\b(UR|UL|LR|LL)\s?[1-8]\b|(السن|الضرس|سن|ضرس)\s*(رقم\s*)?{FDI}(?!\d)",
    "dental_finding": r"\bcaries\b|carious|\bdecay\b|pulpitis|pulp (exposure|necrosis|involvement)|necrotic pulp|"
                      r"periapical (radiolucency|lesion|abscess|periodontitis|rarefaction)|apical periodontitis|"
                      r"radiolucen\w*|tender(ness)? (to|on) percussion|\bTTP\b|positive (to )?percussion|percussion "
                      r"(positive|\+)|pocket(ing)?\s*(depth)?\s*(of\s*)?\d|probing depths?\s*(of\s*)?\d|bone loss|"
                      r"mobility (grade )?[I1-3]|fractur\w* (cusp|tooth|crown|root)|(cusp|crown|root) fracture|"
                      r"cracked tooth|dental abscess|sinus tract|lingering (pain|sensitivity)|spontaneous (pain|ache)|"
                      r"(deep|extensive|large|failed|failing|leaking) (restoration|filling)|endodontically treated|"
                      r"root[- ]canal[- ]treated|(post|after)[- ]RCT|fractured (cusp|tooth)|تسوس|التهاب (ال)?لب|خراج|"
                      r"كسر (في )?(ال)?(سن|ضرس)|"
                      r"ألم عند الطرق|فقدان (ال)?عظم|جيب لثوي",
    # a bacterial infection shown: a culture that grew something, raised infection markers, sepsis (a fever alone is a
    # vital sign, read as such)
    "infection": r"culture\s+(grew|positive|showed|revealed|isolated|yielded)|positive\s+(blood|urine|sputum|wound|"
                 r"tissue|csf|tracheal|swab)?\s*cultures?|\bgrew\b|\bisolated\b|\bESBL\b|\bMRSA\b|\bVRE\b|\bCRE\b|"
                 r"resistan\w* to|sensitive (only )?to|procalcitonin\s+(\w+\s+){0,2}(raised|elevated|high|\d)|"
                 r"(WBC|white (cell )?count|leu[ck]ocytes?|TLC)\s+(\w+\s+){0,2}(raised|elevated|high|1[2-9]|[2-9]\d)|"
                 r"leu[ck]ocytosis|(CRP|C-reactive protein)\s+(\w+\s+){0,2}(raised|elevated|high|\d{2,})|\bsepsis\b|"
                 r"\bseptic\b|bacter[ae]mia|مزرعة (إيجابية|ايجابية)|نمت|ارتفاع (كريات الدم البيضاء|الكريات البيض|"
                 r"البروكالسيتونين|CRP)|تعفن (ال)?دم|إنتان",
    # hospital care that day (the inpatient days path, C27): an IV medicine, oxygen, fever or unstable signs, a drain,
    # close monitoring, waiting for a procedure
    "acute_day": r"\bIV\b|intravenous|\binfusion\b|oxygen|\bO2\b|nasal cannula|high[- ]flow|non-?rebreather|"
                 r"ventilat|\bNIV\b|BiPAP|CPAP|\bfebrile\b|\bfever\b|temp(erature)?\s*(of\s*)?3[89](\.\d)?|"
                 r"hypotens|tachycard|tachypn|desaturat|SpO2\s*(of\s*)?[5-8]\d|SpO2\s*9[0-2]|unstable|"
                 r"deteriorat|\bdrain\b|chest tube|\bNPO\b|nil by mouth|awaiting (surgery|the procedure|"
                 r"procedure|theatre|OR|the operation|operation|biopsy|endoscopy)|scheduled for (surgery|"
                 r"theatre|the procedure)|continuous monitoring|cardiac monitor|telemetry|close monitoring|"
                 r"sepsis|septic|blood transfusion|transfused|insulin infusion|heparin infusion|"
                 r"electrolyte replacement|potassium replacement|vomiting|unable to tolerate oral|وريدي|أكسجين|"
                 r"حمى|حرارة مرتفعة|هبوط (في )?الضغط|نزيف|أنبوب تصريف|مراقبة مستمرة|ينتظر (العملية|الإجراء)",
    # care only an intensive care unit gives (for an ICU day cut to a ward day, C27)
    "icu_care": r"vasopress\w*|inotrop\w*|noradrenaline|norepinephrine|adrenaline infusion|epinephrine infusion|"
                r"dopamine|dobutamine|vasopressin|milrinone|mechanical(ly)? ventilat\w*|intubated|on (the )?ventilator|"
                r"\bNIV\b|BiPAP|high[- ]flow nasal|\bHFNC\b|arterial line|central (venous )?line|\bCVP\b|hourly (neuro|"
                r"GCS|obs|observations|monitoring|vitals)|GCS\s*(of\s*)?[3-8]\b|titrat\w* (infusion|drip)|"
                r"insulin infusion|\bDKA\b|status epilepticus|1:1 nursing|one[- ]to[- ]one nursing|\bCRRT\b|"
                r"ha?emofiltration|\bECMO\b|تنفس صناعي|جهاز التنفس|رافعات الضغط|تسريب (الأنسولين|انسولين) مستمر",
}.items()}
# a statement of need about the service ("X is needed / indicated / repeated / the next step", "need X", "X to rule out
# ...", "X requested for evaluation of ...", "due to ..."); an order line ("Ordered: MRI BRAIN"), a label ("Requested
# for: X"), "X requested." and "X requested to rule out pathology" are not one
NEED = re.compile(r"\b(is|are|was|were)\s+(needed|required|indicated|repeated|prescribed|planned|necessary|essential|"
                  r"advised|recommended)\b|\b(the\s+)?next step\b|\bneeds?\b|\bto (rule out|exclude|evaluate|assess|confirm|"
                  r"investigate|look for|check for|guide|adjust|monitor)\b|\br/o\b|\b(needed|required|indicated|necessary|"
                  r"requested|ordered|advised|recommended|planned)\s+(for|to|because|due to|in view of|given|as)\b(?!\s*:)|"
                  r"\bfor (further )?(evaluation|assessment|investigation|work-?up) of\b|\bbecause of\b|\bdue to\b|"
                  r"\bin view of\b|\bsuspect(ed|ing)?\b|(^|\s)\?\s*[a-z]|->|→|لاستبعاد|لتقييم|للتأكد من|بسبب|نظرًا ل|نظرا ل|"
                  r"اشتباه|يحتاج|تحتاج|مطلوب|لازم", re.I)
VAGUE = re.compile(r"(any |the |a |an )?(pathology|pathologies|abnormalit\w*|anything|problems?|diseases?|issues?|causes?|"
                   r"lesions?)", re.I)  # "to rule out pathology": an aim with no clinical content
# a clinical reason next to the statement of need (the reader's list, and the gate's own findings)
REASON = re.compile(r"despite|no improvement|without improvement|did not (reach|respond|improve)|not respond|failed|failure|"
                    r"persist|worsen|progressive|abnormal|flagged|out of range|elevated|red flag|weakness|numbness|"
                    r"weight loss|night pain|deficit|indication|tenderness|limitation|radiolucen|pulpal|carious|acute|injury|"
                    r"fracture|bleeding|new symptoms|specialist assessment|symptoms? (of|for)|for \d+ (days|weeks|months)|"
                    r"first-line|uncontrolled|\(reference\b|رغم|لم يتحسن|ارتفاع|نزيف|ضعف|تنميل", re.I)
GENERIC = {"TEST", "LEVEL", "SERUM", "WITH", "WITHOUT", "CONTRAST", "PROTOCOL", "STANDARD", "TOTAL", "BLOOD", "ROUTINE",
           "PROFILE", "PANEL", "TABLET", "TABLETS", "CAPSULE", "CAPSULES", "INJECTION", "SESSION", "FOLLOW", "VISIT"}
EXTRACT_SYSTEM = (
    "You read one clinical document for a health-insurance claims specialist. For each element asked, copy the ONE "
    "sentence of the document that states it, character for character. If the document does not state an element, "
    "leave it out. Never paraphrase, translate, summarise or combine sentences. " + UNTRUSTED)
EXTRACT_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["quotes"], "properties": {"quotes": {
    "type": "array", "maxItems": 12, "items": {"type": "object", "additionalProperties": False,
                                               "required": ["element", "quote"],
                                               "properties": {"element": {"type": "string"}, "quote": {"type": "string"}}}}}}


@dataclass
class Quote:
    key: str
    text: str
    section: str  # where in the paper: a page ("p1") or a section reference

    def as_dict(self) -> dict:
        c = CRITERIA[self.key]
        return {"key": self.key, "en": c.en, "ar": c.ar, "quote": self.text, "section": self.section}


@dataclass
class Assessment:
    sufficient: bool
    found: list[Quote] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)  # criteria keys of the groups with nothing found
    read_by: str = "rules"  # rules | rules+<model>


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def sentences(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """(section, sentence) for every sentence of the paper, each a verbatim piece of it. A sentence ends at a full stop,
    question mark or semicolon followed by a space, or at a line break, so "TSH 9.8" stays whole."""
    out = []
    for ref, text in sections:
        for piece in SPLIT.split(text or ""):
            s = piece.strip()
            if len(s) >= 3:
                out.append((ref, s))
    return out


@dataclass(frozen=True)
class Name:
    """How a paper may name a service: its whole billing name or a code, its first two words ("VITAMIN D", "MRI
    LUMBAR") or the abbreviation it carries in brackets ("(CRP)"), or most of its distinctive words."""

    full: str
    codes: tuple[str, ...]
    lead: str
    aliases: tuple[str, ...]
    words: tuple[str, ...]

    @classmethod
    def of(cls, service_name: str, *codes: str | None) -> Name:
        upper = _norm((service_name or "").upper())
        tokens = upper.split()
        lead = " ".join(tokens[:2]) if len(tokens) >= 2 and len(" ".join(tokens[:2])) >= 5 else ""
        aliases = tuple(a for a in re.findall(r"\(([A-Z0-9][A-Z0-9 \-]{1,12})\)", upper) if not a.isdigit())
        words = tuple(w for w in re.findall(r"[A-Z]{3,}", upper) if w not in GENERIC)
        return cls(upper, tuple(c.upper() for c in codes if c), lead, aliases, words)

    def strength(self, upper: str) -> int:
        """3 the whole name or a code, 2 its first two words or its abbreviation, 1 most of its words, 0 not named."""
        def has(token: str) -> bool:
            return re.search(rf"(?<![A-Z0-9]){re.escape(token)}(?![A-Z0-9])", upper) is not None

        if (self.full and self.full in upper) or any(has(c) for c in self.codes):
            return 3
        if (self.lead and self.lead in upper) or any(has(a) for a in self.aliases):
            return 2
        hits = sum(w in upper for w in self.words)
        return 1 if len(self.words) >= 2 and hits >= math.ceil(0.6 * len(self.words)) else 0


def _names(sentence: str, name: Name, others: tuple[Name, ...]) -> bool:
    """The sentence is about this service, and no other service of the claim is named in it more clearly. Another
    service's whole name is taken out first, so "IRON" is not read inside "TIBC (TOTAL IRON BINDING CAPACITY)"."""
    upper = _norm(sentence.upper())
    rest = upper
    for o in others:
        if o.full and o.full != name.full and o.full in rest:
            rest = rest.replace(o.full, " ")
    mine = name.strength(rest)
    return mine > 0 and all(o.strength(upper) <= mine or o.full == name.full for o in others)


def _negated(sentence: str, start: int) -> bool:
    """A negation in the words just before a finding, in the same clause ("denies chest pain", "no fever, cough or
    vomiting"); a clause after "but" or "however" starts afresh."""
    clause = NOT_NEGATION.sub(" ", TERMINATOR.split(sentence[:start])[-1])
    return bool(NEGATION.search(" ".join(clause.split()[-NEG_WORDS:])))


def _affirmed(rx: re.Pattern, sentence: str) -> bool:
    return any(not _negated(sentence, m.start()) for m in rx.finditer(sentence))


def _need(sentence: str) -> bool:
    for m in NEED.finditer(sentence):
        if _negated(sentence, m.start()):
            continue  # "MRI not indicated", "no need for CT"
        if VAGUE.fullmatch(sentence[m.end():].strip(" .;,:")):
            continue  # "requested to rule out pathology"
        return True
    return False


def _reason(text: str) -> bool:
    return (_affirmed(REASON, text) or _affirmed(DETECT["red_flags"], text) or _affirmed(DETECT["results"], text)
            or bool(DETECT["failed_treatment"].search(text)))


def _indication(parts: list[tuple[str, str]], i: int, name: Name, others: tuple[Name, ...]) -> str | None:
    """Why the service was needed, the agent's own standard (rcm.recovery_agent.reader): a sentence that names this
    service with a statement of need, and a clinical reason in it or in one of the two sentences before it (same
    section, none of them about another service of the claim). The quote runs from the reason to the need, as written."""
    ref, sentence = parts[i]
    if not (_names(sentence, name, others) and _need(sentence)):
        return None
    if _reason(sentence):
        return sentence
    before: list[str] = []
    for j in range(i - 1, max(-1, i - 1 - LOOK_BACK), -1):
        if parts[j][0] != ref or any(o.strength(_norm(parts[j][1].upper())) >= 2 for o in others):
            break
        before.insert(0, parts[j][1])
        if _reason(parts[j][1]):
            return " ".join([*before, sentence])
    return None


def _match(key: str, sentence: str, name: Name, others: tuple[Name, ...]) -> bool:
    if key == "vitals":
        return bool(vital_signs(sentence))
    if key == "service_named":
        return _names(sentence, name, others)
    if key in NEGATABLE:
        return _affirmed(DETECT[key], sentence)
    return bool(DETECT[key].search(sentence))


def assess(request: DocRequest, sections: list[tuple[str, str]], service_name: str, codes: tuple[str | None, ...] = (),
           client: LlmClient | None = None, others: tuple[str, ...] = ()) -> Assessment:
    """What in the paper answers the request (verbatim), what does not, and whether that is enough. `others`: the
    names of the claim's other services (a reason written for one of them is not this service's reason)."""
    found: dict[str, Quote] = {}
    name = Name.of(service_name, *codes)
    other_names = tuple(Name.of(o) for o in others if o and o != service_name)
    parts = sentences(sections)
    for key in request.look_for:  # one sentence may state several elements; the texts show it once (`_grouped`)
        for marker in (PREFERRED.get(key), None):
            for i, (ref, s) in enumerate(parts):
                if marker is not None and not marker.search(s):
                    continue
                quote = _indication(parts, i, name, other_names) if key == "indication" else (
                    s if _match(key, s, name, other_names) else None)
                if quote:
                    found[key] = Quote(key, quote[:QUOTE_CHARS], ref)
                    break
            if key in found:
                break
    read_by = "rules"
    missing_keys = [k for k in request.look_for if k not in found]
    if client is not None and missing_keys and parts:
        read_by = f"rules+{getattr(client, 'model', 'model')}"
        for key, q in _model_quotes(client, missing_keys, parts).items():
            if key == "indication" and not _names(q.text, name, other_names):
                continue  # the model's reason must at least name this service
            found[key] = q
    missing = [k for g in request.groups if not any(k in found for k in g) for k in g]
    sufficient = all(any(k in found for k in g) for g in request.groups)
    order = request.look_for
    return Assessment(sufficient, sorted(found.values(), key=lambda q: order.index(q.key)),
                      list(dict.fromkeys(missing)), read_by)


def _model_quotes(client: LlmClient, keys: list[str], parts: list[tuple[str, str]]) -> dict[str, Quote]:
    """Quotes a model finds for the elements the rules missed, kept only when they are in the paper word for word."""
    paper = "\n".join(s for _r, s in parts)
    asked = "\n".join(f"- {k}: {CRITERIA[k].en}" for k in keys)
    try:
        answer = json.loads(client.generate_json(
            EXTRACT_SYSTEM, f"Elements:\n{asked}\n\nDocument:\n{data_block(paper[:12000])}", EXTRACT_SCHEMA))
    except (LlmError, json.JSONDecodeError, TypeError, AttributeError) as exc:
        log.warning("document reading by the model failed: %s", type(exc).__name__)
        return {}
    out: dict[str, Quote] = {}
    quotes = answer.get("quotes") if isinstance(answer, dict) else None
    for q in quotes if isinstance(quotes, list) else []:
        if not isinstance(q, dict):
            continue  # a model that answered in another shape: its quotes are not read
        key, quote = str(q.get("element") or ""), _norm(str(q.get("quote") or ""))
        if key not in keys or len(quote) < 8 or key in out:
            continue
        where = next((ref for ref, s in parts if quote in _norm(s)), None)
        if where is not None:  # verbatim only: anything else is the model's words, not the doctor's
            out[key] = Quote(key, quote[:QUOTE_CHARS], where)
    return out


@dataclass
class Item:
    """What the texts need to know about the denied item (from the claim)."""

    claim_ref: str
    seq: int
    service_code: str
    service_name: str
    sbs_code: str | None
    code: str | None
    amount: float
    service_date: str
    payer: str
    payer_note: str = ""


def _line_id(i: Item) -> str:
    return f"{i.sbs_code or i.service_code} {i.service_name}".strip()


def _grouped(found: list[Quote]) -> list[tuple[list[str], Quote]]:
    """Quotes with the same text once, with every element it states (a sentence can give the reason and the exam)."""
    out: dict[str, tuple[list[str], Quote]] = {}
    for q in found:
        out.setdefault(q.text, ([], q))[0].append(q.key)
    return list(out.values())


def cdi_query(i: Item, request: DocRequest, a: Assessment, title: str, doc_type: str | None = None) -> dict[str, str]:
    """The question to the treating doctor when the paper does not answer the payer: what it records, what it does
    not say, and how to add it honestly (a dated addendum, or a plain answer that it was not assessed)."""
    doc = doc_type or request.doc_type
    meaning_en = reason_name(i.code, "en") or (i.code or "no reason code")
    meaning_ar = reason_name(i.code, "ar") or (i.code or "دون رمز")
    miss_en = "; ".join(CRITERIA[k].en for k in a.missing)
    miss_ar = "؛ ".join(CRITERIA[k].ar for k in a.missing)
    has_en = "; ".join(CRITERIA[q.key].en for q in a.found)
    has_ar = "؛ ".join(CRITERIA[q.key].ar for q in a.found)
    one = len(a.missing) == 1
    en = [f"Documentation query: claim {i.claim_ref}, item {i.seq} ({_line_id(i)}), service date {i.service_date}.",
          f"{i.payer} denied it: {i.code or '-'} ({meaning_en})."]
    ar = [f"استفسار توثيق: المطالبة {i.claim_ref}، البند {i.seq} ({iso(_line_id(i))})، تاريخ الخدمة {i.service_date}.",
          f"رفضته شركة التأمين: {i.code or '-'} ({meaning_ar})."]
    if has_en:
        en.append(f"The {document_name(doc)} provided ({title}) records: {has_en}.")
        ar.append(f"المستند المقدَّم ({document_name(doc, 'ar')}: {iso(title)}) يذكر: {has_ar}.")
    en.append(f"It does not state: {miss_en}." if has_en else f"The {document_name(doc)} provided ({title}) does not "
              f"state: {miss_en}.")
    ar.append(f"ولا يذكر: {miss_ar}." if has_ar else f"المستند المقدَّم ({document_name(doc, 'ar')}: {iso(title)}) لا يذكر: "
              f"{miss_ar}.")
    en.append(("If it was assessed at the visit, please add it" if one else "If they were assessed at the visit, please "
               "add them") + " as a dated addendum, marked as an addendum (not written into the original note). If not, "
              "please say so: nothing will be sent to the payer.")
    ar.append(("إن كان ذلك قد قُيّم وقت الزيارة فأضفه" if one else "إن كانت هذه العناصر قد قُيّمت وقت الزيارة فأضفها")
              + " كملحق مؤرخ يوضح أنه ملحق (لا يُكتب داخل الملاحظة الأصلية). وإن لم يُقيَّم فاذكر ذلك صراحةً: لن يُرسل شيء "
              "لشركة التأمين.")
    return {"en": "\n".join(en), "ar": "\n".join(ar)}


def justification(i: Item, request: DocRequest, a: Assessment, title: str, regulation: dict | None = None,
                  doc_type: str | None = None) -> dict[str, str]:
    """The four-part note (reference, verbatim evidence, what supports it on file, the request), English and Arabic.
    `doc_type`: the paper's own kind when it is not the one asked for (an alternative, or a paper on file)."""
    doc = doc_type or request.doc_type
    meaning_en = reason_name(i.code, "en") or (i.code or "no reason code")
    meaning_ar = reason_name(i.code, "ar") or (i.code or "دون رمز")
    doc_en, doc_ar = document_name(doc), document_name(doc, "ar")
    en = [f"Re-adjudication request: claim {i.claim_ref}, item {i.seq} ({_line_id(i)}), denied {i.code or '-'} "
          f"({meaning_en}).", f"Clinical evidence in the attached {doc_en} ({title}):"]
    ar = [f"طلب إعادة تقييم: المطالبة {i.claim_ref}، البند {i.seq} ({iso(_line_id(i))})، المرفوض بالرمز {i.code or '-'} "
          f"({meaning_ar}).", f"الدليل السريري في المستند المرفق ({doc_ar}: {iso(title)}):"]
    for keys, q in _grouped(a.found):
        en.append(f"- {'; '.join(CRITERIA[k].en for k in keys)}: \"{q.text}\" [{title}, {q.section}]")
        ar.append(f"- {'؛ '.join(CRITERIA[k].ar for k in keys)}: «{iso(q.text)}» [{iso(title)}، {q.section}]")
    if request.named_by_payer and i.payer_note:
        en.append(f"This is the document the payer's note asked for: \"{i.payer_note.strip()[:200]}\".")
        ar.append(f"وهذا هو المستند الذي طلبته ملاحظة شركة التأمين: «{iso(i.payer_note.strip()[:200])}».")
    if regulation:
        en.append(f"The supporting document is provided under article {regulation['ref']} of the CHI Executive Regulation.")
        ar.append(f"ويُقدَّم المستند المؤيد استنادًا إلى المادة {regulation['ref']} من اللائحة التنفيذية لنظام الضمان الصحي التعاوني.")
    en.append(f"Kindly re-adjudicate item {i.seq} and pay SAR {i.amount:.2f}.")
    ar.append(f"نرجو إعادة تقييم البند {i.seq} وصرف {i.amount:.2f} ريال.")
    return {"en": "\n".join(en), "ar": "\n".join(ar)}


def unsupported(text: str, i: Item, a: Assessment, regulation: dict | None = None, title: str = "") -> list[str]:
    """Tokens of a note that neither the claim nor the paper contains (the agent's own rule: empty = fine)."""
    pool = " ".join([i.claim_ref, str(i.seq), i.service_code, i.service_name, i.sbs_code or "", i.code or "",
                     reason_name(i.code, "en") or "", reason_name(i.code, "ar") or "",
                     f"{i.amount:.2f}", i.service_date, i.payer_note, title, *(q.text for q in a.found),
                     *(q.section for q in a.found), (regulation or {}).get("ref", "")])
    return [t for t in tokens(text) if t not in pool]


def communication(i: Item, note_en: str, title: str, content_type: str) -> dict[str, Any]:
    """The NPHIES Communication the justification goes in; what the provider's integration adds is in
    `communication_notes`."""
    return {
        "resourceType": "Communication",
        "status": "completed",
        "reasonCode": [{"coding": [{"system": "http://nphies.sa/terminology/CodeSystem/communication-reason",
                                    "code": "re-adjudication", "display": "Claim Re-adjudication Request"}]}],
        "about": [{"type": "Claim", "identifier": {"value": i.claim_ref}}],
        "payload": [{"contentString": note_en},
                    {"contentAttachment": {"contentType": content_type, "title": title}}],
    }


def communication_notes(i: Item, solicited: bool = False) -> list[dict[str, str]]:
    """What the provider's NPHIES integration fills in or confirms before the Communication is sent (English, Arabic)."""
    notes = [
        {"en": "Your NPHIES integration adds the identifier, subject, sender and recipient, puts the claim's own identifier "
               "(with its system) in about, wraps the Communication in a message Bundle (MessageHeader eventCoding "
               "\"communication\") and puts the file itself in the attachment's data.",
         "ar": "يضيف تكامل نفيس لديكم المعرّف والمريض والمرسل والمستقبل، ويضع معرّف المطالبة نفسه (مع نظامه) في about، "
               "ويغلّف الرسالة في Bundle (MessageHeader eventCoding «communication»)، ويضع الملف نفسه في data للمرفق."},
        {"en": f"Item {i.seq}: the NPHIES re-submission guide links each payload to its item with a ClaimItemSequence "
               "extension that the published IG package (nphies-fs 1.0.0) does not define; the item number is written in "
               "the text. Add the extension only if your integration supports it.",
         "ar": f"البند {i.seq}: يربط دليل إعادة التقديم في نفيس كل محتوى ببنده بامتداد ClaimItemSequence غير المعرّف في حزمة "
               "الدليل المنشورة (nphies-fs 1.0.0)؛ رقم البند مكتوب في النص. أضف الامتداد فقط إن كان تكامل نفيس لديكم يدعمه."},
    ]
    if solicited:
        notes.append({"en": "The payer asked for this (a CommunicationRequest): put that request's identifier in "
                            "Communication.basedOn, as the IG's example Communication does.",
                      "ar": "طلبت شركة التأمين هذا المستند (CommunicationRequest): ضع معرّف ذلك الطلب في "
                            "Communication.basedOn كما في مثال الدليل."})
    return notes
