"""Matching a hospital's service names to SBS V3 codes: ranked candidates for a person to confirm.

Hospital names are short and abbreviated ("SGPT (ALT)", "US. ABDOMEN AND PELVIS", "MRI LUMBER SPINE W/O CONTRAST");
SBS descriptions are full clinical wording ("Measurement of alanine amino transferase", "Magnetic resonance imaging of
lumbar spine, without contrast medium"). Both sides go through the same normalisation (British/American spelling
folded, abbreviations expanded, frequent typos fixed, light stemming), then BM25 ranks every code on its description
(counted twice), its synonyms and inclusion terms, and its block title. An optional language model may rerank the top
candidates but can only choose among them. Nothing is applied automatically: a person confirms every mapping, because
names often leave the code undecided (a "CONSULTATION" by a GP, a specialist or a consultant are different codes).

Drugs are not SBS: they are coded with SFDA / GTIN identifiers, so pharmacy names get no SBS candidates.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache

from rcm.codes.sbs import SbsCatalog, catalog

K1, B = 1.2, 0.75
DESCRIPTION_WEIGHT = 2  # a term in the description counts twice a term only in the synonyms or the block title
INVESTIGATION_CHAPTERS = {20, 21}  # imaging, laboratory
INVESTIGATION_PRIOR = 1.15
CATCH_ALL_PENALTY = 0.85  # "Unlisted ..." codes are for when nothing else fits
SYNONYM_WEIGHT = 0.5  # a term only the hospital-side synonyms added counts half a term of the name itself
NEGATED_PENALTY = 0.6  # a code that has what the name says it is "without"
EXPLICIT_WITHOUT_BONUS = 1.1  # a code that says "without" the same thing ("..., without contrast medium")
MISMATCH_PENALTY = 0.8  # a code for another specimen or a narrower setting than the name says
PANEL_PENALTY = 0.8  # a panel code lists many tests: it fits a single-test name only when the name asks for a panel
PANEL_WORDS = {"panel", "profile", "package"}
# an imaging name and a code of another modality are different services, however many other words they share
MODALITIES = ({"ultrasound"}, {"radiograph"}, {"computerized", "tomograph"}, {"magnetic", "resonance"}, {"densitometry"},
              {"orthopantomograph"}, {"optical", "coherence"}, {"doppler", "duplex"})
MODALITY_PENALTY = 0.6
VIEW_MATCH, VIEW_MISMATCH = 1.15, 0.9
VIEW_WORDS = {"ap", "pa", "lat", "lateral", "axial", "obl", "oblique", "flex", "ext", "skyline", "tunnel", "mortise"}
# a lab name that does not say which fraction means the total (CK, bilirubin, calcium, PSA)
FRACTIONS = {"total", "free", "direct", "indirect", "ionized", "isoenzyme", "fraction", "isoform", "unsaturated"}
# a lab code for another specimen than the name's is a different test ("calcium" in blood vs in urine)
SPECIMENS = {"urine", "fece", "pus", "sputum", "csf", "cerebrospinal", "wound", "throat", "swab", "semen", "vaginal",
             "genital", "amniotic", "synovial", "pleural", "peritoneal", "bronchial", "nasal", "nasopharyngeal", "tissue"}
# a code narrowed to a setting or group the name does not mention is a worse fit for a general name
QUALIFIERS = {"dental", "neonate", "neonatal", "fetal", "home", "telephone", "pregnancy", "obstetric", "intraoperative",
              "postmortem", "child", "pediatric"}
STOPWORDS = {"of", "the", "a", "an", "in", "on", "for", "and", "or", "to", "by", "per", "at", "as", "is", "test", "tests",
             "level", "levels", "study", "standard", "protocol", "procedure", "service", "services", "only", "e", "g",
             "eg", "etc", "other", "unlisted", "patient", "using", "under", "including", "includes", "screen", "serum",
             "plasma", "side", "op", "ip", "wh", "fee", "fees", "regular"}
# abbreviations and spelling variants, applied in order to names and SBS texts alike (lower case, word boundaries)
PHRASES: list[tuple[str, str]] = [
    (r"x ?ray|xr|radiograph(?:y|s)?", "radiography"),
    (r"panoram(?:ic|a)(?: radiography)?|opg|orthopantomogram", "orthopantomography"),
    (r"usg|u s|us|sono(?:graphy)?|ultrasonography|ultrasond", "ultrasound"),
    (r"mri|mr", "magnetic resonance imaging"), (r"mra", "magnetic resonance angiography"),
    (r"ct|cat scan", "computerized tomography"), (r"cta", "computerized tomography angiography"),
    (r"ecg|ekg|e c g", "electrocardiography"), (r"echo", "echocardiography"), (r"eeg", "electroencephalography"),
    (r"emg", "electromyography"), (r"ncs", "nerve conduction study"),
    (r"cbc", "complete blood count"), (r"hb ?a1c|a1c|glycated (?:hemoglobin|hb)|glycosylated hb", "glycosylated hemoglobin"),
    (r"hb|hgb", "hemoglobin"), (r"sgpt|alt|alti", "alanine amino transferase"),
    (r"sgot|ast", "aspartate amino transferase"), (r"alp", "alkaline phosphatase"),
    (r"ggt|gamma gt", "gamma glutamyl transferase"), (r"ldh", "lactate dehydrogenase"), (r"ck|cpk", "creatine kinase"),
    (r"tsh", "thyroid stimulating hormone"), (r"ft4|free t4", "free thyroxine"), (r"t4", "thyroxine"),
    (r"ft3|free t3", "free triiodothyronine"), (r"t3", "triiodothyronine"),
    (r"crp", "c reactive protein"), (r"esr", "erythrocyte sedimentation rate"),
    (r"vit", "vitamin"), (r"25 hydroxy cholecalciferol|cholecalciferol|25 oh vitamin d", "vitamin d 25 hydroxy"),
    (r"cyanocobalamine?|cobalamin", "vitamin b12"),
    (r"rbs|fbs|random blood sugar|fasting blood sugar|blood sugar|fasting blood glucose|random blood glucose",
     "glucose blood"), (r"sugar", "glucose"), (r"poct", "point of care"),
    (r"bun|urea nitrogen", "blood urea nitrogen"), (r"po4|phos", "phosphate"),
    (r"ldl", "low density lipoprotein"), (r"hdl", "high density lipoprotein"),
    (r"psa", "prostate specific antigen"), (r"prl", "prolactin"),
    (r"beta hcg|b hcg", "beta human chorionic gonadotropin"), (r"hcg", "human chorionic gonadotropin"),
    (r"hbs ?ag", "hepatitis b surface antigen"), (r"hbs ?ab|anti hbs", "hepatitis b surface antibody"),
    (r"hcv", "hepatitis c virus"), (r"hbv", "hepatitis b virus"), (r"hav", "hepatitis a virus"),
    (r"hiv", "human immunodeficiency virus"), (r"abg", "arterial blood gas"), (r"vbg", "venous blood gas"),
    (r"fsh", "follicle stimulating hormone"), (r"lh", "luteinizing hormone"), (r"ige", "immunoglobulin e"),
    (r"ck ?mb", "creatine kinase mb isoenzyme"), (r"dexa|dxa|bmd", "bone densitometry dual energy absorptiometry"),
    (r"oct", "optical coherence tomography"), (r"cbct", "cone beam computerized tomography"),
    (r"kub", "urinary tract kidney ureter bladder"), (r"hvs", "high vaginal swab"), (r"ana", "antinuclear antibody"),
    (r"ccp", "cyclic citrullinated peptide"), (r"lumbo sacral|lumbosacral", "lumbosacral"),
    (r"h pylori", "helicobacter pylori"),
    (r"c s|c and s|culture and sensitivity", "culture sensitivity"),
    (r"urine analysis|urine r e|urine routine|urine examination|urinanalysis", "urinalysis"),
    (r"stool|feces|fecal", "faeces"), (r"pt inr|inr", "prothrombin time international normalized ratio"),
    (r"aptt|ptt", "activated partial thromboplastin time"), (r"iv", "intravenous"),
    (r"pa view|single view|1 view", "1 view"), (r"pa and lat|ap and lat|2 views?", "2 views"),
    (r"w o|w out", "without"), (r"contrast", "contrast medium"), (r"rh", "rhesus"), (r"quad", "quadrant"),
]
# hospital-side synonyms: what a name means in SBS wording (applied to names only, never to the SBS texts)
QUERY_PHRASES: list[tuple[str, str]] = [
    # short abbreviations mean something else inside SBS texts ("CA 125", "Vitamin K"): names only
    (r"na", "sodium"), (r"k", "potassium"), (r"cl", "chloride"), (r"ca", "calcium"), (r"mg", "magnesium"),
    (r"ag", "antigen"), (r"ab", "antibody"),
    # specific phrases before the general synonyms they contain
    (r"(?:12|15|18) leads?", "electrocardiography"),  # an ECG's electrodes; pacemakers have 1 to 3 leads
    (r"(?:renal |kidney )?dialysis", "hemodialysis dialysis"),
    (r"(?:iv|intravenous) (?:cannula|line)", "intravenous cannulation catheterization vein"),
    (r"lipid profile", "lipid profile total cholesterol triglycerides lipoprotein"),
    (r"cannula(?:tion)?", "cannulation catheterization"), (r"physio(?:therapy)?", "physiotherapy"),
    (r"consultation|consult", "consultation office assessment"), (r"gum", "periodontal"),
    (r"microalbuminuria", "microalbumin urine"),
    # a filling is a direct restoration (inlays and onlays are indirect); "compound" means more than one surface
    (r"(?:filling compound|compound filling)", "restoration direct each additional surface"),
    (r"(?:filling simple|simple filling)", "restoration direct one surface"),
    (r"filling|composite filling", "restoration direct"), (r"rct", "root canal"),
    (r"knee|ankle|wrist|elbow|shoulder|hip|foot|hand", r"\g<0> extremity"),
    (r"obstetric|antenatal|prenatal", r"\g<0> fetal pregnancy"),
    (r"anamoly|anomaly|anomalies", "anomaly abnormality"), (r"decid(?:u|i)?ous", "primary"),
    (r"2 sides|both sides|both", "bilateral"), (r"thyroid gland", "thyroid neck"), (r"emergency room|er", "emergency department"),
]
# medical words that differ only by their ending (psychiatric / psychiatrist / psychiatry) share one stem
MEDICAL_STEM = re.compile(r"^(.{4,}?(?:log|iatr|therap|dont|scop|graph|metr))(?:ic|ical|ist|ists|y|ies|al)$")
DOTTED = re.compile(r"\b([A-Za-z])\.(?=[A-Za-z]\b\.?)")
# a single letter that names the thing ("hepatitis C", "vitamin D") is kept as part of a word, not dropped as noise
LETTERED = re.compile(r"\b(hepatitis|vitamin|factor|type|group|blood group) ([a-z])\b")
TYPOS = {"lumber": "lumbar", "abdomenal": "abdominal", "abdomen": "abdominal", "cervial": "cervical",
         "thoracal": "thoracic", "hemoglobine": "hemoglobin", "colesterol": "cholesterol"}
CAMEL = re.compile(r"(?<=[a-z])(?=[A-Z])")
ECG_LEADS = re.compile(r"\b(?:\d{1,2} )?leads?\b")  # beside an ECG, "lead" is an electrode, never the metal
NON_WORD = re.compile(r"[^a-z0-9]+")
_COMPILED = [(re.compile(rf"\b(?:{pat})\b"), rep) for pat, rep in PHRASES]
_QUERY_COMPILED = [(re.compile(rf"\b(?:{pat})\b"), rep) for pat, rep in QUERY_PHRASES]


def _fold(token: str) -> str:
    """One spelling for British and American variants, typos fixed, a light stem."""
    token = TYPOS.get(token, token)
    token = token.replace("ae", "e")
    token = re.sub(r"^oe", "e", token).replace("oea", "ea")
    token = re.sub(r"is(ation|ed|ing|e)$", r"iz\1", token)
    if len(token) > 7 and token.endswith("ogram"):  # "electrocardiogram" and "electrocardiography" are one test
        token = token[:-4] + "graph"
    token = MEDICAL_STEM.sub(r"\1", token)
    if len(token) > 4 and token.endswith("ies"):
        token = token[:-3] + "y"
    elif len(token) > 4 and token.endswith(("ses", "xes", "ches", "shes")):
        token = token[:-2]
    elif len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        token = token[:-1]
    return token


def tokens(text: str, expand: bool = True, query: bool = False) -> list[str]:
    """Normalised terms; `query=True` also applies the hospital-side synonyms (names, not SBS texts)."""
    text = str(text or "")
    while DOTTED.search(text):  # "I.V." -> "IV", "E.C.G." -> "ECG"
        text = DOTTED.sub(r"\1", text)
    text = CAMEL.sub(" ", text).lower().replace("&", " and ").replace("w/o", " without ").replace("w/", " with ")
    text = " ".join(NON_WORD.split(text)).strip()
    if expand:  # shared abbreviations first, so "HBS AG" is read whole before "AG" alone is
        for rx, rep in _COMPILED:
            text = rx.sub(rep, text)
    if expand and query:
        for rx, rep in _QUERY_COMPILED:
            text = rx.sub(rep, text)
        if "electrocardiography" in text:
            text = ECG_LEADS.sub(" ", text)
    text = LETTERED.sub(lambda m: f"{m.group(1)} {m.group(1).split()[-1]}{m.group(2)}", text)  # after "HCV" is read
    out = []
    for raw in text.split():
        if raw in STOPWORDS or (len(raw) == 1 and not raw.isdigit()):
            continue
        out.append(_fold(raw))
    return out


def _negated(query: list[str]) -> set[str]:
    """The terms a name says the service is without ("WITHOUT CONTRAST", "WITHOUT AUTOMATED DIFFERENTIAL")."""
    if "without" not in query:
        return set()
    after = query[query.index("without") + 1:]
    return set(after[:2])


@dataclass
class Candidate:
    code: str
    description: str
    block_title: str
    chapter: int | None
    score: float
    coverage: float  # share of the name's information (IDF) the code's text contains
    partial: bool = False  # the code's description is incomplete in the source extraction
    conflict: bool = False  # it was ranked down for contradicting the name (panel, specimen, setting, modality)
    # none of the name's words is in the code's own description, only in what it includes: "Resting ECG" is listed
    # under the cardiovascular stress test, yet a resting ECG alone is not a stress test
    by_inclusion_only: bool = False

    def as_dict(self) -> dict:
        return {"code": self.code, "description": self.description, "block_title": self.block_title,
                "chapter": self.chapter, "score": round(self.score, 3), "coverage": round(self.coverage, 3),
                "partial": self.partial, "conflict": self.conflict}


class SbsMatcher:
    def __init__(self, sbs: SbsCatalog | None = None) -> None:
        self.sbs = sbs or catalog()
        self.docs: list[dict] = list(self.sbs.codes.values())
        self.tf: list[Counter] = []
        self.length: list[int] = []  # of the description: a code is not penalised for having many synonyms
        self.described: list[set[str]] = []  # the description's own terms (the rules below read only these)
        df: Counter = Counter()
        for d in self.docs:
            # each term once per field: an expanded abbreviation ("hs-CRP" -> "c reactive protein") must not count twice
            described = set(tokens(d["description"]))
            other = set(tokens(" ".join(d["terms"]))) | set(tokens(d["block_title"]))
            tf = Counter({t: DESCRIPTION_WEIGHT for t in described})
            tf.update({t: 1 for t in other - described})
            self.tf.append(tf)
            self.length.append(len(described) * DESCRIPTION_WEIGHT)
            self.described.append(described)
            df.update(tf.keys())
        n = len(self.docs)
        self.avg = sum(self.length) / max(n, 1)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.postings: dict[str, list[int]] = {}
        for i, tf in enumerate(self.tf):
            for t in tf:
                self.postings.setdefault(t, []).append(i)

    def search(self, name: str, category: str | None = None, k: int = 5) -> list[Candidate]:
        if category and "PHARM" in category.upper():
            return []  # drugs are coded with SFDA / GTIN, not SBS
        query = list(dict.fromkeys(tokens(name, query=True)))  # each term once: names repeat words ("CREATININE ( SERUM )")
        views = len(VIEW_WORDS & set(tokens(name, expand=False)))  # "AP & LAT & OBL" is 3 views
        own = set(tokens(name))
        investigation = bool(category and "INVESTIG" in category.upper())
        if investigation and not FRACTIONS & set(query):
            query.append("total")
        weight = {t: 1.0 if t in own else SYNONYM_WEIGHT for t in query}
        negated = _negated(query)
        if not query:
            return []
        scoring = [t for t in query if t not in negated and t != "without"] if negated else query
        scoring = [t for t in scoring if t not in VIEW_WORDS]  # views are counted (below), not matched as words
        scores: dict[int, float] = {}
        conflicts: set[int] = set()
        for t in scoring:
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.postings[t]:
                f = self.tf[i][t]
                scores[i] = scores.get(i, 0.0) + weight[t] * idf * f * (K1 + 1) / (
                    f + K1 * (1 - B + B * self.length[i] / self.avg))
        for i in scores:
            if investigation and self.docs[i]["chapter"] in INVESTIGATION_CHAPTERS:
                scores[i] *= INVESTIGATION_PRIOR
            if self.docs[i]["description"].lower().startswith("unlisted"):  # not "Other ...": in ACHI that is the default
                scores[i] *= CATCH_ALL_PENALTY
            doc, own = self.tf[i], self.described[i]
            before = scores[i]
            if negated and negated <= own:
                scores[i] *= EXPLICIT_WITHOUT_BONUS if "without" in own else NEGATED_PENALTY
            asked = set(query)
            if (SPECIMENS & own) - asked or (SPECIMENS & asked) - set(doc):
                scores[i] *= MISMATCH_PENALTY
            if (QUALIFIERS & own) - asked:
                scores[i] *= MISMATCH_PENALTY
            if PANEL_WORDS & own and not PANEL_WORDS & asked:
                scores[i] *= PANEL_PENALTY
            if views and "view" in own:  # only between codes that are per number of views
                scores[i] *= VIEW_MATCH if str(min(views, 3)) in own or (views >= 3 and "more" in own) else VIEW_MISMATCH
            mine = [m for m in MODALITIES if m <= asked]
            if mine and not any(m <= own for m in mine) and any(m <= own for m in MODALITIES):
                scores[i] *= MODALITY_PENALTY
            if scores[i] < before:
                conflicts.add(i)
            # prefer the code that explains more of the name over a short code that matches one rare word
            scores[i] *= 0.5 + 0.5 * self._coverage(scoring, doc)
        best = sorted(scores, key=lambda i: (-scores[i], self.docs[i]["code"]))[:k]
        return [Candidate(self.docs[i]["code"], self.docs[i]["description"], self.docs[i]["block_title"],
                          self.docs[i]["chapter"], scores[i], self._coverage(scoring, self.tf[i]),
                          bool(self.docs[i].get("partial")), i in conflicts, not set(scoring) & self.described[i])
                for i in best]

    def _coverage(self, query: list[str], doc: Counter) -> float:
        total = sum(self.idf.get(t, 0.0) for t in query) or 1.0
        return sum(self.idf.get(t, 0.0) for t in query if t in doc) / total

    @staticmethod
    def confidence(candidates: list[Candidate]) -> str:
        """high: the name is fully explained by one clear winner; medium: mostly; low: a person must look."""
        if not candidates:
            return "none"
        top = candidates[0]
        margin = top.score / candidates[1].score if len(candidates) > 1 and candidates[1].score > 0 else 2.0
        if top.coverage >= 0.85 and margin >= 1.2 and not (top.partial or top.conflict or top.by_inclusion_only):
            return "high"
        if top.coverage >= 0.6:
            return "medium"
        return "low"


RERANK_SYSTEM = (
    "You are a clinical coder for Saudi health insurance claims using the Saudi Billing System (SBS V3). Given a "
    "hospital's service name and candidate SBS codes, choose the code(s) the service should be billed with. Choose only "
    "from the candidates. A panel or profile billed as separate tests takes one code per test. Return no code when none "
    "fits; never guess. Read abbreviations as a hospital would (CT = computerised tomography, US = ultrasound, "
    "dorsal = thoracic, deciduous = primary tooth).")
RERANK_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["codes", "confidence"],
    "properties": {"codes": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
                   "confidence": {"type": "number"}},
}


def rerank(name: str, candidates: list[Candidate], client, category: str | None = None) -> tuple[list[str], float] | None:
    """A language model picks among the candidates (never outside them). None when it fails or picks nothing
    valid, so the ranked list stands; the person still confirms whatever is chosen."""
    if not candidates or client is None:
        return None
    listing = "\n".join(f"{c.code}: {c.description} [{c.block_title}]" for c in candidates)
    prompt = f"Service name: {name}\nCategory: {category or 'unknown'}\nCandidates:\n{listing}"
    allowed = {c.code for c in candidates}
    # the answer's own shape allows the candidates' codes and nothing else (a provider that enforces the schema cannot
    # write another code); the check below stays for the providers that do not
    schema = {**RERANK_SCHEMA, "properties": {
        "codes": {"type": "array", "maxItems": 6, "items": {"type": "string", "enum": sorted(allowed)}},
        "confidence": {"type": "number"}}}
    try:
        answer = json.loads(client.generate_json(RERANK_SYSTEM, prompt, schema))
    except Exception:  # any provider or parsing failure: keep the ranked list
        return None
    codes = [c for c in answer.get("codes") or [] if c in allowed]
    confidence = float(answer.get("confidence") or 0.0)
    return (list(dict.fromkeys(codes)), max(0.0, min(confidence, 1.0))) if codes else None


@lru_cache(maxsize=1)
def default_matcher() -> SbsMatcher:
    """One index per process, built on first use (about two seconds)."""
    return SbsMatcher()
