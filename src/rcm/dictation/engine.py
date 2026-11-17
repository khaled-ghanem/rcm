"""From a doctor's voice to a faithful English clinical form with suggested ICD-10-AM and SBS codes.

1. `Transcriber`: faster-whisper (`RCM_WHISPER_MODEL`, a CTranslate2 folder) loaded once per process; Arabic, English
   and code-switched speech, the language detected (`language=None`, never forced to Arabic). It is told the style of a
   clinic note (`rcm.dictation.lexicon`: English terms stay in Latin letters) and returns each word with its
   probability, so the unsure ones can be shown (`rcm.dictation.review`). Measured 2026-11-13 on three test recordings:
   without the prompt "chest pain" came out as "شست بين" and "MRI" as "امر اي"; with it both came out right. The voice
   detector keeps faster-whisper's own silence settings: a 1 s silence split a word on one of the three.
2. `structure`: the local model (or the configured provider) fills the form under `STRUCTURE_SCHEMA` (a grammar, so the
   answer always parses) with `STRUCTURE_SYSTEM`: only what was said, "Not documented" otherwise, English only, the
   diagnoses and services the doctor named. Without a model nothing is written into the form: the English terms the
   doctor said (code-switched dictation keeps them in Latin script) are still matched to codes, and the form is left
   for the doctor (`structured_by` says which happened).
   Either way `rcm.dictation.facts` adds what plain patterns read for sure: the dictated vital signs to the
   examination, and the patient's known conditions (hypertension, diabetes...) as diagnoses to code (`conditions`).
3. `rcm.dictation.form.verify_form` removes stock sentences and flags unsupported numbers and doses.
4. `suggest_codes`: each diagnosis phrase against ICD-10-AM, each service against SBS V3 (`rcm.codes.search`).
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from rcm.advice.llm import LlmClient, LlmError
from rcm.codes import search as code_search
from rcm.dictation.facts import CONCEPT, known_conditions, with_vitals
from rcm.dictation.form import DOSE, NON_LATIN, SECTIONS, blank_form, clean_section
from rcm.logging import get_logger

log = get_logger(__name__)
STRUCTURE_SYSTEM = (
    "You turn a physician's dictation (Arabic, English, or Arabic mixed with English medical terms) into a clinical form "
    "in formal medical English. Rules: (1) Use only facts the physician said. Never add a finding, test, result, dose, "
    "duration, history or diagnosis that was not said. (2) A section the physician did not talk about is exactly "
    "\"Not documented\". (3) Translate Arabic into English; keep drug names, doses, numbers and units exactly as said. "
    "(4) `diagnoses`: each diagnosis the physician stated, including the patient's known chronic conditions from the "
    "history (for example hypertension, type 2 diabetes), as a standard English diagnosis term. Do not infer diagnoses. "
    "(5) `procedures`: each investigation, procedure or service ordered or done, as a standard English term. "
    "(6) Write English only; never another language."
)
STRUCTURE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["clinical_form", "diagnoses", "procedures"],
    "properties": {
        "clinical_form": {"type": "object", "additionalProperties": False, "required": list(SECTIONS),
                          "properties": {s: {"type": "string"} for s in SECTIONS}},
        "diagnoses": {"type": "array", "items": {"type": "string"}, "maxItems": 6},
        "procedures": {"type": "array", "items": {"type": "string"}, "maxItems": 10},
    },
}
LATIN_RUN = re.compile(r"[A-Za-z][A-Za-z0-9\-/]*(?:[ \t]+[A-Za-z0-9][A-Za-z0-9\-/]*)*")
FALLBACK_MIN_SCORE = 0.85  # without a model, a term becomes a code only when the code explains all of it
# the diagnosis as the doctor said it, after a marker ("التشخيص unstable angina", "impression: acute otitis media"): it
# goes to the code search beside the model's wording, so a paraphrase never loses the code the doctor's words find
SAID_DIAGNOSIS = re.compile(r"(?:التشخيص(?:\s+المبدئي)?|تشخيص|الانطباع|\bimpression\b|\bdiagnosis\b|\bdx\b|\bassessment\b)"
                            r"\s*(?:هو\s*|:\s*|-\s*)?(?:الـ\s*|ال)?\s*(" + LATIN_RUN.pattern + ")", re.IGNORECASE)
HISTORY_PREFIX = re.compile(r"^(?:(?:past |known )?history of|h/o|k/c/o|known case of|known)\s+", re.IGNORECASE)
NOT_A_DIAGNOSIS = re.compile(r"^Z")  # factors influencing health status: never a dictated diagnosis without a model


# the GPU is there but CUDA's own libraries are not (a laptop's NVIDIA card without the CUDA 12 toolkit): the error
# comes only when the model first runs, e.g. "Library libcublas.so.12 is not found or cannot be loaded"
CUDA_MISSING = re.compile(r"libcublas|libcudnn|cudnn|cublas|CUDA driver|cuda runtime", re.IGNORECASE)


class Transcriber:
    """faster-whisper, loaded once (it is ~1.6 GB); calls are serialized like the language model's.

    With device "auto" it takes the GPU when it sees one; if CUDA's libraries are missing it falls back to the CPU
    (once, for every later call too) instead of failing every recording."""

    _shared: dict[tuple, object] = {}
    _on_cpu: set[tuple] = set()  # "auto" keys whose GPU could not run: these use the CPU from then on
    _guard = threading.Lock()

    def __init__(self, model: str, device: str = "auto", compute_type: str = "int8") -> None:
        self.key = (model, device, compute_type)
        if self.key in self._on_cpu:
            self.key = (model, "cpu", compute_type)

    def _model(self):
        with self._guard:
            if self.key not in self._shared:
                from faster_whisper import WhisperModel  # optional dependency

                started = time.perf_counter()
                self._shared[self.key] = WhisperModel(self.key[0], device=self.key[1], compute_type=self.key[2])
                log.info("speech model loaded in %.1f s", time.perf_counter() - started)
            return self._shared[self.key]

    def transcribe(self, path: str | Path, language: str | None = None, *, prompt: str = "",
                   hotwords: str = "") -> dict:
        """{text, language, duration_s} and, when the model gave them, `words`: [{text, start, end, probability}]."""
        try:
            return self._run(path, language, prompt, hotwords)
        except RuntimeError as exc:
            if self.key[1] != "auto" or not CUDA_MISSING.search(str(exc)):
                raise
            log.warning("speech model: the GPU cannot run here (CUDA libraries missing); using the CPU")
            self._on_cpu.add(self.key)
            self.key = (self.key[0], "cpu", self.key[2])
            return self._run(path, language, prompt, hotwords)

    def _run(self, path: str | Path, language: str | None, prompt: str = "", hotwords: str = "") -> dict:
        model = self._model()
        with self._guard:
            # condition_on_previous_text off: a segment never feeds the next, so a pause cannot start a repeating loop
            segments, info = model.transcribe(str(path), language=language, task="transcribe", vad_filter=True,
                                              beam_size=5, condition_on_previous_text=False, word_timestamps=True,
                                              initial_prompt=prompt or None, hotwords=hotwords or None)
            parts = list(segments)  # the segments run lazily: inside the guard
        out = {"text": " ".join(s.text.strip() for s in parts).strip(), "language": info.language,
               "duration_s": round(float(info.duration), 1)}
        words = [{"text": w.word.strip(), "start": round(float(w.start), 2), "end": round(float(w.end), 2),
                  "probability": round(float(w.probability), 3)}
                 for s in parts for w in (getattr(s, "words", None) or []) if w.word.strip()]
        if words:
            out["words"] = words
        return out


def structure(transcript: str, client: LlmClient | None) -> dict:
    """{clinical_form, diagnoses, conditions, procedures, structured_by}. Never invents: see the module docstring."""
    out: dict | None = None
    if client is not None and transcript.strip():
        try:
            answer = json.loads(client.generate_json(STRUCTURE_SYSTEM, f"Physician dictation:\n{transcript}",
                                                     STRUCTURE_SCHEMA))
            form = {s: clean_section((answer.get("clinical_form") or {}).get(s)) for s in SECTIONS}
            out = {"clinical_form": form, "structured_by": getattr(client, "model", "model"),
                   "diagnoses": _phrases(answer.get("diagnoses")), "procedures": _phrases(answer.get("procedures"))}
        except (LlmError, json.JSONDecodeError, AttributeError, TypeError) as exc:
            log.warning("dictation structuring fell back: %s", type(exc).__name__)
    if out is None:
        out = {"clinical_form": blank_form(), "structured_by": "none", "diagnoses": [], "procedures": [],
               "terms": fallback_terms(transcript)}
    form = out["clinical_form"]
    form["physical_examination"] = with_vitals(form["physical_examination"], transcript)
    out["conditions"] = known_conditions(transcript, out["diagnoses"])
    out["said"] = said_diagnoses(transcript)
    if "terms" in out:  # a term a condition already names ("type 2 diabetes") is coded once, as that condition
        words = [w for c in out["conditions"] for w in CONCEPT[c]]
        out["terms"] = [t for t in out["terms"] if not any(w in t.lower() for w in words)]
    return out


def said_diagnoses(transcript: str) -> list[str]:
    """The English diagnosis terms the doctor named after a diagnosis marker, as said (no dose, no duplicate)."""
    out: list[str] = []
    for m in SAID_DIAGNOSIS.finditer(transcript or ""):
        term = re.sub(r"\s+", " ", m.group(1)).strip()
        if len(term) >= 3 and not DOSE.search(term) and term.lower() not in (t.lower() for t in out):
            out.append(term[:200])
    return out


def fallback_terms(transcript: str) -> list[str]:
    """The English terms of a code-switched dictation, ready to match: "history of X" means the patient has X, and a
    term with a dose is a drug (coded with SFDA, not ICD or SBS)."""
    out: list[str] = []
    for term in LATIN_RUN.findall(transcript):
        term = HISTORY_PREFIX.sub("", term.strip())
        if len(term) >= 3 and not DOSE.search(term) and term.lower() not in (t.lower() for t in out):
            out.append(term)
    return out


def _phrases(items) -> list[str]:
    out: list[str] = []
    for item in items if isinstance(items, list) else []:
        text = re.sub(r"\s+", " ", str(item or "")).strip()
        if text and not NON_LATIN.search(text) and text.lower() not in (p.lower() for p in out):
            out.append(text[:200])
    return out


def suggest_codes(structured: dict, icd_path: str | Path, k: int = 3) -> dict:
    """{diagnoses: [{phrase, suggestions, source}], procedures: [...]}; codes only from the two catalogues. A known
    condition read from the history comes with `source: "history"`: coded, but not the working diagnosis."""
    out: dict[str, list] = {"diagnoses": [], "procedures": []}
    have_icd = Path(icd_path).is_file()
    stated = [(p, "dictation", False) for p in structured.get("diagnoses", [])]
    named = {p.lower() for p, _, _ in stated}
    stated += [(p, "dictation", True) for p in structured.get("said", []) if p.lower() not in named]
    for phrase, source, verbatim in stated + [(p, "history", False) for p in structured.get("conditions", [])]:
        if have_icd:
            found = code_search.suggest(phrase, "icd10am", icd_path, k)
            entry = {"phrase": phrase, "confidence": found["confidence"], "suggestions": found["suggestions"],
                     "specify": found.get("specify", []), "source": source}
            top = entry["suggestions"][0] if entry["suggestions"] else None
            twin = next((d for d in out["diagnoses"] if top and d["suggestions"]
                         and d["suggestions"][0]["code"] == top["code"]), None)
            if twin is None:
                out["diagnoses"].append(entry)
            elif verbatim:  # the same code twice: it is listed once, in the doctor's own words
                out["diagnoses"][out["diagnoses"].index(twin)] = {**entry, "source": twin["source"]}
    for phrase in structured.get("procedures", []):
        found = code_search.suggest(phrase, "sbs", icd_path, k)
        out["procedures"].append({"phrase": phrase, "confidence": found["confidence"], "suggestions": found["suggestions"]})
    for term in structured.get("terms", []):  # no model: a Latin-script term becomes a code only on a full match
        best = []
        if have_icd:
            best.append(("diagnoses", code_search.suggest(term, "icd10am", icd_path, k)))
        best.append(("procedures", code_search.suggest(term, "sbs", icd_path, k)))
        for kind_name, found_codes in best:
            if kind_name == "diagnoses":
                found_codes["suggestions"] = [x for x in found_codes["suggestions"] if not NOT_A_DIAGNOSIS.match(x["code"])]
        kind, found = max(best, key=lambda kv: kv[1]["suggestions"][0]["score"] if kv[1]["suggestions"] else 0.0)
        top = found["suggestions"][0] if found["suggestions"] else None
        already = any(d["suggestions"] and top and d["suggestions"][0]["code"] == top["code"] for d in out[kind])
        if top and not already and top["score"] >= FALLBACK_MIN_SCORE and found["confidence"] in ("high", "medium"):
            out[kind].append({"phrase": term, "confidence": found["confidence"], "suggestions": found["suggestions"]})
    return out
