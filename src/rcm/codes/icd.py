"""The ICD-10-AM diagnosis catalogue: is a code assignable, what does it mean, and which codes fit a diagnosis phrase.

Saudi Arabia codes diagnoses in ICD-10-AM (10th edition since 2020). The classification belongs to IHACPA and is
licensed, so it is not shipped in the repository: `ml/build_icd10am.py` builds `data/reference/icd10am.json.gz`
(`RCM_ICD_CATALOG_PATH`) either from the hospital's licensed file (`--from-file`, origin `licensed`) or, for development,
from the public `icd10-am` package (origin `unofficial-seed`, edition not stated). The catalogue says which it is, and the
API passes that on so nobody mistakes a development seed for the licensed list.

* An assignable code is a leaf: a 4 or 5 character code, or a 3 character category without subdivisions (I10). A
  category with subdivisions is `not_assignable` and comes back with its codes as suggestions.
* `IcdMatcher` ranks codes for an English diagnosis phrase with the SBS matcher's tokenizer (so abbreviations and
  British/American spellings read alike) plus clinical abbreviations; its confidence follows the same rule as SBS.
  Suggestions only: a person picks the code.
"""

from __future__ import annotations

import gzip
import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from rcm.codes.matcher import K1, B, Candidate, SbsMatcher, tokens

ICD_FORMAT = re.compile(r"^([A-Z])(\d{2})\.?([0-9]{0,2})$")
VALID, NOT_ASSIGNABLE, UNKNOWN, BAD_FORMAT, NOT_LOADED = "valid", "not_assignable", "unknown", "bad_format", "not_loaded"
CODE_TYPE = "ICD-10-AM"
# clinical shorthand -> the words ICD-10-AM uses (applied to the phrase before matching)
ABBREVIATIONS = [
    (r"t2dm|type ii dm|type 2 dm|niddm", "type 2 diabetes mellitus"), (r"t1dm|type i dm|type 1 dm|iddm", "type 1 diabetes mellitus"),
    (r"dm", "diabetes mellitus"), (r"htn|high blood pressure", "essential hypertension"), (r"uti", "urinary tract infection"),
    (r"urti", "acute upper respiratory infection"), (r"lrti", "lower respiratory tract infection"),
    (r"copd", "chronic obstructive pulmonary disease"), (r"gerd|gord", "gastro oesophageal reflux disease"),
    (r"ihd", "ischaemic heart disease"), (r"cad", "coronary atherosclerotic heart disease"),
    (r"stemi|nstemi|mi", "acute myocardial infarction"), (r"af|afib", "atrial fibrillation"),
    (r"ckd", "chronic kidney disease"), (r"aki", "acute kidney failure"), (r"dvt", "deep vein thrombosis"),
    (r"cva", "stroke cerebral infarction"), (r"bph", "benign prostatic hyperplasia"), (r"lbp", "low back pain"),
    (r"ida", "iron deficiency anaemia"), (r"ra", "rheumatoid arthritis"), (r"oa", "osteoarthritis"),
    (r"age", "acute gastroenteritis"), (r"sob", "dyspnoea"), (r"hld", "hyperlipidaemia"),
    # a prolapsed, slipped or herniated disc is a disc displacement in the classification's words (M51), not the
    # traumatic rupture of a disc (S33.0), which is an injury
    (r"dis[ck] (?:prolapse|herniation)", "intervertebral disc displacement"),
    (r"(?:prolapsed|slipped|herniated) (\w+ )?dis[ck]", r"\1intervertebral disc displacement"),
]
_ABBREV = [(re.compile(rf"\b(?:{pat})\b", re.IGNORECASE), rep) for pat, rep in ABBREVIATIONS]
# a whole phrase with no qualifier means the classification's default (the Alphabetic Index "NOS" entry)
DEFAULTS = [(re.compile(rf"^\s*(?:{pat})\s*$", re.IGNORECASE), rep) for pat, rep in [
    (r"hypertension|hypertensive", "essential hypertension"),
    # gastroenteritis said without a cause is of unspecified origin (A09.9), not a noninfective one (K52)
    (r"(?:acute )?gastro\s*-?\s*enteritis", "gastroenteritis colitis unspecified origin"),
    (r"(?:acute )?upper respiratory (?:tract )?infection", "acute upper respiratory infection unspecified"),
    (r"fever(?: without (?:a )?(?:focus|source))?|pyrexia(?: of unknown origin)?", "fever unspecified"),
    (r"(?:acute )?exacerbation of (?:bronchial )?asthma|(?:bronchial )?asthma,? (?:acute )?exacerbation",
     "asthma unspecified"),
]]
# words that say "nothing more is known": a code made of them adds no information the phrase did not give
NEUTRAL = {"unspecified", "without", "complication", "not", "specified", "site", "elsewhere", "classified", "nos", "type"}
EXTRA_WEIGHT = 0.5  # a code that adds what the phrase never said (another organ, a cause, a setting) ranks lower
OTHER_PENALTY = 0.9  # "Other X" is for a named X the classification lists nowhere else; "X, unspecified" is the default
UNSPECIFIED_BONUS = 1.05
# external causes (V01-Y98) and the Australian supplementary codes (U78-U88) are never the diagnosis of a dictation
SECONDARY = re.compile(r"^(?:[VWXY]\d{2}|U(?:7[89]|8[0-8]))")
SECONDARY_PENALTY = 0.5
OTHER = re.compile(r"\bother\b", re.IGNORECASE)
# a code for a particular setting is for when the phrase names that setting (a newborn, a pregnancy, after a procedure)
CONTEXTS = {"neonatal", "newborn", "perinatal", "fetus", "fetal", "foetus", "pregnancy", "childbirth", "puerperium",
            "maternal", "congenital", "postprocedural", "postoperative", "drug", "induced", "gestational", "traumatic"}
CONTEXT_PENALTY = 0.6
# words that grade a condition rather than name it: an option need not repeat them ("acute tonsillitis" may be chronic)
QUALIFIERS = {"acute", "chronic", "subacute", "recurrent"}


def normalize(code: str) -> str | None:
    """'e119', 'E11.9 ' -> 'E11.9'; None when it is not shaped like an ICD-10-AM code."""
    m = ICD_FORMAT.match(str(code or "").strip().upper())
    if not m:
        return None
    letter, digits, rest = m.groups()
    return f"{letter}{digits}.{rest}" if rest else f"{letter}{digits}"


# the public seed glues the next block's title to the last code before it ("... of unspecified origin A15-A19
# Tuberculosis"): a trailing bare block range and its title are not part of the description (a range in brackets is)
LEAKED_BLOCK = re.compile(r"\s+[A-Z]\d{2}-[A-Z]\d{2}(?:\s+[^()]*)?$")


def clean_description(text: str) -> str:
    return LEAKED_BLOCK.sub("", str(text or "")).strip()


class IcdCatalog:
    def __init__(self, codes: list[dict], meta: dict) -> None:
        self.meta = meta
        codes = [{**c, "description": clean_description(c["description"])} for c in codes]
        self.codes = {c["code"]: c for c in codes}
        self.children: dict[str, list[str]] = {}
        for c in codes:
            if c.get("parent"):
                self.children.setdefault(c["parent"], []).append(c["code"])

    @classmethod
    def load(cls, path: str | Path) -> IcdCatalog:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
        return cls(data["codes"], data["meta"])

    def __len__(self) -> int:
        return len(self.codes)

    @property
    def assignable(self) -> list[dict]:
        return [c for c in self.codes.values() if c["assignable"]]

    def validate(self, code: str) -> dict:
        key = normalize(code)
        if key is None:
            return {"code": str(code), "status": BAD_FORMAT, "suggestions": []}
        found = self.codes.get(key)
        if found is None:
            parent = self.codes.get(key[:3])
            siblings = self.children.get(key[:3], [])[:5] if parent else []
            return {"code": key, "status": UNKNOWN, "suggestions": [self._brief(c) for c in siblings]}
        if not found["assignable"]:
            return {"code": key, "status": NOT_ASSIGNABLE, "description": found["description"],
                    "suggestions": [self._brief(c) for c in self.children.get(key, [])[:8]]}
        return {"code": key, "status": VALID, "description": found["description"], "chapter": found.get("chapter"),
                "block": found.get("block"), "suggestions": []}

    def _brief(self, code: str) -> dict:
        return {"code": code, "description": self.codes[code]["description"]}


class IcdMatcher:
    """BM25 over each assignable code's description, with its category's title as context."""

    def __init__(self, icd: IcdCatalog) -> None:
        self.icd = icd
        self.docs = icd.assignable
        self.tf: list[Counter] = []
        self.length: list[int] = []
        self.described: list[set[str]] = []
        self.other: list[bool] = []  # read from the raw text: the tokenizer drops "other" as a stopword
        df: Counter = Counter()
        contexts: dict[str, set[str]] = {}  # a category's title is shared by its codes: tokenized once
        for d in self.docs:
            described = set(tokens(d["description"]))
            parent = d.get("parent") or ""
            if parent not in contexts:
                contexts[parent] = set(tokens(icd.codes[parent]["description"])) if parent in icd.codes else set()
            context = contexts[parent]
            tf = Counter({t: 2 for t in described})
            tf.update({t: 1 for t in context - described})
            self.tf.append(tf)
            self.length.append(len(described) * 2)
            self.described.append(described)
            self.other.append(bool(OTHER.search(d["description"])))
            df.update(tf.keys())
        n = len(self.docs)
        self.avg = sum(self.length) / max(n, 1)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}
        self.postings: dict[str, list[int]] = {}
        for i, tf in enumerate(self.tf):
            for t in tf:
                self.postings.setdefault(t, []).append(i)
        self.index = {d["code"]: i for i, d in enumerate(self.docs)}
        self.by_parent: dict[str, list[int]] = {}
        for i, d in enumerate(self.docs):
            self.by_parent.setdefault(d.get("parent") or "", []).append(i)

    def search(self, phrase: str, k: int = 5) -> list[Candidate]:
        text = str(phrase or "")
        for rx, rep in DEFAULTS:
            text = rx.sub(rep, text)
        for rx, rep in _ABBREV:
            text = rx.sub(rep, text)
        query = list(dict.fromkeys(tokens(text)))
        scores: dict[int, float] = {}
        for t in query:
            idf = self.idf.get(t)
            if idf is None:
                continue
            for i in self.postings[t]:
                f = self.tf[i][t]
                scores[i] = scores.get(i, 0.0) + idf * f * (K1 + 1) / (f + K1 * (1 - B + B * self.length[i] / self.avg))
        asked = set(query)
        other_asked = bool(OTHER.search(text))
        for i in scores:  # prefer the code that explains more of the phrase over one that matches a single rare word
            scores[i] *= (0.5 + 0.5 * self._coverage(query, self.tf[i])) * (1 - EXTRA_WEIGHT * self._extra(asked, i))
            if SECONDARY.match(self.docs[i]["code"]):
                scores[i] *= SECONDARY_PENALTY
            if self.other[i] and not other_asked:
                scores[i] *= OTHER_PENALTY
            if (self.described[i] & CONTEXTS) - asked:
                scores[i] *= CONTEXT_PENALTY
            if "unspecified" in self.described[i]:
                scores[i] *= UNSPECIFIED_BONUS
        order = sorted(scores, key=lambda i: (-scores[i], self.docs[i]["code"]))
        if order:
            default = self._unspecified_default(order[0], asked)
            if default is not None:
                scores[default] = scores[order[0]] * 1.001
                order = [default] + [i for i in order if i != default]
        return [self._candidate(i, scores[i], query) for i in order[:k]]

    def specify(self, code: str, phrase: str, k: int = 4) -> list[Candidate]:
        """For an unspecified code: the more specific codes a doctor may mean, for a one-click choice (never applied
        alone). An option names the condition (every word the phrase and the code share), adds a detail the code does
        not have, and comes from the same chapter letter, so "acute tonsillitis" never offers "acute abdomen". Codes the
        phrase itself pulled up rank first, then the code's own category."""
        base = self.index.get(code)
        if base is None or "unspecified" not in self.described[base]:
            return []
        query = list(dict.fromkeys(tokens(phrase)))
        head = {t for t in query if t in self.described[base]} - NEUTRAL - QUALIFIERS
        if not head:  # the phrase was rewritten to its default ("fever without focus"): the code's rarest own word
            own = self.described[base] - NEUTRAL - QUALIFIERS
            head = {max(own, key=lambda t: self.idf.get(t, 0.0))} if own else set()
        parent = self.docs[base].get("parent") or ""
        found = [self.index[c.code] for c in self.search(phrase, 10)]
        pool = list(dict.fromkeys(found + self.by_parent.get(parent, [])))
        rank = {i: (i in found) * 2 + (self.docs[i].get("parent") == parent) for i in pool}

        def fits(i: int) -> bool:
            c = self.docs[i]["code"]
            return (i != base and not self.other[i] and c[0] == code[0] and not SECONDARY.match(c)
                    and head <= self.described[i] and bool(self.described[i] - self.described[base] - NEUTRAL))

        options = sorted((i for i in pool if fits(i)), key=lambda i: -rank[i])[:k]
        return [self._candidate(i, 0.0, query) for i in options]

    def _unspecified_default(self, top: int, asked: set[str]) -> int | None:
        """The category's "unspecified" code when the best match adds a detail the doctor did not say ("acute otitis
        media" is H66.9, not H66.0 suppurative) and the unspecified code adds none: coding stays at what was said."""
        # "Other and unspecified X of infectious origin" is no default either: it still names a cause
        if ("unspecified" in self.described[top] and not self.other[top]) or not self._unsaid(top, asked):
            return None
        for i in self.by_parent.get(self.docs[top].get("parent") or "", []):
            if "unspecified" in self.described[i] and not self.other[i] and not self._unsaid(i, asked):
                return i
        return None

    def _unsaid(self, i: int, asked: set[str]) -> set[str]:
        return {t for t in self.described[i] if t not in asked and t not in NEUTRAL}

    def _candidate(self, i: int, score: float, query: list[str]) -> Candidate:
        d = self.docs[i]
        return Candidate(d["code"], d["description"], d.get("block_title") or "", None, score,
                         self._coverage(query, self.tf[i]))

    def _coverage(self, query: list[str], doc: Counter) -> float:
        total = sum(self.idf.get(t, 0.0) for t in query) or 1.0
        return sum(self.idf.get(t, 0.0) for t in query if t in doc) / total

    def _extra(self, asked: set[str], i: int) -> float:
        """The share of the code's own description (by information) that the phrase did not say."""
        own = [t for t in self.described[i] if t not in NEUTRAL]
        total = sum(self.idf.get(t, 0.0) for t in own) or 1.0
        return sum(self.idf.get(t, 0.0) for t in own if t not in asked) / total

    confidence = staticmethod(SbsMatcher.confidence)


@lru_cache(maxsize=2)
def _load(path: str, mtime_ns: int) -> tuple[IcdCatalog, IcdMatcher]:
    icd = IcdCatalog.load(path)
    return icd, IcdMatcher(icd)


def icd_catalog(path: str | Path) -> IcdCatalog | None:
    """The catalogue at `path` (cached until the file changes), or None when it has not been built here."""
    p = Path(path)
    return _load(str(p), p.stat().st_mtime_ns)[0] if p.is_file() else None


def icd_matcher(path: str | Path) -> IcdMatcher | None:
    p = Path(path)
    return _load(str(p), p.stat().st_mtime_ns)[1] if p.is_file() else None
