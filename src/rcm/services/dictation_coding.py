"""`MedicalDictationAndCodingService`: the dictation pipeline under the names the Kaggle notebook uses.

The notebook (Notebooks/dictation-and-icd-models-tunned-and-qwuantized-on-kaggle.ipynb) prints a command that calls
`pull_trained_models_from_hub`; this module keeps that name and the class, built on the product code: the local model
(`rcm.services.llm_engine`), the faithful form and its verifier (`rcm.dictation`), and the ICD-10-AM / SBS catalogues
(`rcm.codes`). The first version of this file (heuristic fallback with stock sentences, unconstrained appeal writing) is
kept as Notebooks/reference/dictation_coding_original.py.
"""

from __future__ import annotations

from pathlib import Path

from rcm.config import get_settings
from rcm.dictation.engine import Transcriber, structure, suggest_codes
from rcm.dictation.form import documentation_gaps, verify_form
from rcm.services.llm_engine import clients

# the base Qwen GGUF (the fine-tune was dropped 2026-10-24; docs/services/documentation.md) and the trained
# Whisper
LLM_DIR, ASR_DIR = "qwen2.5_7b_instruct_base_gguf", "saudi_rcm_whisper_turbo_ct2"


class MedicalDictationAndCodingService:
    def __init__(self, settings=None) -> None:
        self.settings = settings or get_settings()
        self.client = clients(self.settings)[0]
        self.transcriber = Transcriber(self.settings.whisper_model, self.settings.whisper_device,
                                       self.settings.whisper_compute_type)

    def process_dictation_to_claim_form(self, raw_text: str | None = None, audio_file_path: str | None = None) -> dict:
        """Text or audio -> {transcription, clinical_form, flags, gaps, diagnoses, procedures} (no code approved)."""
        text = (raw_text or "").strip() or self.transcriber.transcribe(audio_file_path or "")["text"]
        structured = structure(text, self.client)
        verified = verify_form(structured["clinical_form"], text)
        codes = suggest_codes(structured, self.settings.icd_catalog_path)
        first = [d["suggestions"][0] for d in codes["diagnoses"] if d["suggestions"]]
        return {"transcription": text, "clinical_form": verified.form, "flags": [f.as_dict() for f in verified.flags],
                "gaps": documentation_gaps(verified.form, first), **codes, "structured_by": structured["structured_by"]}

    @staticmethod
    def pull_trained_models_from_hub(hf_llm_repo: str, hf_asr_repo: str, local_models_dir: str = "models",
                                     hf_token: str | None = None) -> dict[str, str]:
        """Download the GGUF model and the CTranslate2 Whisper folder from Hugging Face (skips files already here)."""
        from huggingface_hub import snapshot_download

        root = Path(local_models_dir)
        llm = snapshot_download(hf_llm_repo, local_dir=root / LLM_DIR, allow_patterns=["*.gguf"], token=hf_token)
        asr = snapshot_download(hf_asr_repo, local_dir=root / ASR_DIR, token=hf_token)
        return {"llm_dir": llm, "asr_dir": asr}
