# ==============================================================================
# PRODUCTION SERVICE MODULE FOR `src/rcm/services/dictation_coding.py`
# ==============================================================================
# Drop this file into your laptop `rcm` project at:
#   `/home/khaled/Desktop/projects/Pre-submission denial prediction /rcm/src/rcm/services/dictation_coding.py`
#
# UNIFIED AI ARCHITECTURE:
#   - Uses ONE shared Qwen2.5-7B-Instruct GGUF model in memory to power:
#       1. Medical Dictation -> NPHIES Structured English Clinical Form + Coding Queries
#       2. Recovery / Appeal Agent (إيجنت الاسترداد والاعتراضات الطبية) -> Replaces external paid LLM APIs!
#   - Uses `faster-whisper` (`int8`) for Arabic/English code-switched audio transcription.
#   - Uses `SaudiMedicalCodeIndex` for exact ICD-10-AM & SBS lookup with official English descriptions.
#   - Includes `sync_project_with_s3()` to push/pull all `models/` and `data/` cleanly with AWS S3.
# ==============================================================================

import os
import re
import json
import uuid
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field

try:
    from rcm.data.saudi_codes_index import SaudiMedicalCodeIndex
except ImportError:
    from build_saudi_codes_index import SaudiMedicalCodeIndex


# ==============================================================================
# 1. PYDANTIC SCHEMAS FOR API REQUEST / RESPONSE & DOCTOR APPROVAL
# ==============================================================================
class ClinicalFormSection(BaseModel):
    chief_complaint: str = Field(..., description="Primary complaint and duration in formal English")
    history_of_present_illness: str = Field(..., description="Detailed HPI supporting NPHIES medical necessity")
    physical_examination: str = Field(..., description="Vital signs and localized physical exam findings")
    investigations_and_labs: str = Field(..., description="Laboratory and imaging studies ordered or performed")
    treatment_plan: str = Field(..., description="Medications and procedures planned")


class SuggestedMedicalCode(BaseModel):
    code: str = Field(..., description="Official ICD-10-AM or SBS code (e.g., I20.0, 11700-00)")
    code_type: str = Field(..., description="'ICD-10-AM' for diagnosis or 'SBS' for procedure")
    official_english_description: str = Field(
        ...,
        description="Official English description shown next to the code so the doctor can verify without memorizing codes",
    )
    matched_query: str = Field(default="", description="Clinical phrase extracted from doctor's dictation")
    confidence: float = Field(default=0.9, description="Match confidence score (0.0 to 1.0)")
    is_primary: bool = Field(default=False, description="True if primary diagnosis/procedure")
    doctor_approved: bool = Field(default=False, description="Set to True by doctor in UI before claim submission")


class DictationPipelineResponse(BaseModel):
    encounter_id: str
    created_at_utc: str
    raw_transcription: str = Field(..., description="Raw Arabic/English transcription from doctor's voice")
    clinical_form: ClinicalFormSection
    suggested_diagnoses_icd10am: List[SuggestedMedicalCode]
    suggested_procedures_sbs: List[SuggestedMedicalCode]
    status: str = Field(default="PENDING_DOCTOR_APPROVAL")

    def to_json_str(self, indent: int = 2) -> str:
        """Compatible with both Pydantic v1 and Pydantic v2."""
        if hasattr(self, "model_dump"):
            return json.dumps(self.model_dump(), indent=indent, ensure_ascii=False)
        return json.dumps(self.dict(), indent=indent, ensure_ascii=False)


class DoctorClaimApprovalRequest(BaseModel):
    encounter_id: str
    member_id: str
    provider_id: str
    payer_id: str
    clinical_form: ClinicalFormSection
    approved_diagnoses_icd10am: List[SuggestedMedicalCode]
    approved_procedures_sbs: List[SuggestedMedicalCode]
    physician_notes: Optional[str] = None


# ==============================================================================
# 2. UNIFIED LOCAL QWEN2.5-7B + FASTER-WHISPER + S3 SERVICE
# ==============================================================================
class MedicalDictationAndCodingService:
    """
    Unified AI Service for the Saudi RCM Platform:
      1. Transcribes Arabic/English doctor voice (`faster-whisper`)
      2. Structures clinical notes into NPHIES SOAP sections (`Qwen2.5-7B GGUF`)
      3. Maps clinical entities to official Saudi ICD-10-AM & SBS codes + English descriptions
      4. Generates Medical Necessity & Claim Recovery/Appeal letters using the SAME local Qwen model!
    """

    _shared_llm_instance = None
    _shared_whisper_instance = None

    def __init__(
        self,
        whisper_model_path: str = os.environ.get("RCM_WHISPER_MODEL", "models/saudi_rcm_whisper_turbo_ct2"),
        whisper_device: str = os.environ.get("RCM_WHISPER_DEVICE", "auto"),
        whisper_compute_type: str = os.environ.get("RCM_WHISPER_COMPUTE_TYPE", "int8"),
        gguf_model_path: Optional[str] = os.environ.get(
            "RCM_LLM_GGUF_PATH", "models/saudi_rcm_qwen_gguf/unsloth.Q4_K_M.gguf"
        ),
        codes_db_path: str = os.environ.get("RCM_CODES_DB_PATH", "data/saudi_nphies_codes.db"),
    ):
        self.whisper_model_path = (
            whisper_model_path if os.path.exists(whisper_model_path) else "openai/whisper-large-v3-turbo"
        )
        self.whisper_device = whisper_device
        self.whisper_compute_type = whisper_compute_type
        self.gguf_model_path = self._resolve_gguf_path(gguf_model_path)
        self.code_index = SaudiMedicalCodeIndex(db_path=codes_db_path)

    @staticmethod
    def _resolve_gguf_path(configured_path: Optional[str]) -> Optional[str]:
        if configured_path and os.path.exists(configured_path):
            return configured_path
        # Automatically find any downloaded .gguf file inside `models/`
        models_dir = Path("models")
        if models_dir.exists():
            gguf_files = list(models_dir.rglob("*.gguf"))
            if gguf_files:
                return str(gguf_files[0])
        return configured_path

    # --------------------------------------------------------------------------
    # CLOUD SYNC HELPERS: HUGGING FACE -> LAPTOP <-> AWS S3
    # --------------------------------------------------------------------------
    @staticmethod
    def pull_trained_models_from_hub(
        hf_llm_repo: str,
        hf_asr_repo: str,
        local_models_dir: str = "models",
        hf_token: Optional[str] = None,
    ) -> Dict[str, str]:
        """
        Downloads the quantized 4-bit GGUF LLM and CTranslate2 Whisper model
        from Hugging Face straight into your laptop's `models/` directory.
        """
        from huggingface_hub import snapshot_download

        Path(local_models_dir).mkdir(parents=True, exist_ok=True)
        llm_dir = snapshot_download(
            repo_id=hf_llm_repo,
            local_dir=os.path.join(local_models_dir, "saudi_rcm_qwen_gguf"),
            allow_patterns=["*.gguf"],
            token=hf_token,
        )
        asr_dir = snapshot_download(
            repo_id=hf_asr_repo,
            local_dir=os.path.join(local_models_dir, "saudi_rcm_whisper_turbo_ct2"),
            token=hf_token,
        )
        return {"llm_local_dir": llm_dir, "asr_local_dir": asr_dir}

    @staticmethod
    def sync_models_and_data_with_s3(
        bucket_name: str,
        direction: str = "push",
        local_models_dir: str = "models",
        local_data_dir: str = "data",
    ) -> List[str]:
        """
        Organizes and syncs your local `models/` (Denial prediction, Qwen GGUF, Whisper CT2)
        and `data/saudi_nphies_codes.db` with your AWS S3 bucket (`push` or `pull`).
        """
        import boto3

        s3 = boto3.client("s3")
        synced_keys: List[str] = []

        if direction == "push":
            for folder_name, s3_prefix in [(local_models_dir, "models"), (local_data_dir, "reference_data")]:
                base_path = Path(folder_name)
                if not base_path.exists():
                    continue
                for file_path in base_path.rglob("*"):
                    if file_path.is_file():
                        rel_path = file_path.relative_to(base_path).as_posix()
                        s3_key = f"{s3_prefix}/{rel_path}"
                        s3.upload_file(str(file_path), bucket_name, s3_key)
                        synced_keys.append(f"s3://{bucket_name}/{s3_key}")
        elif direction == "pull":
            paginator = s3.get_paginator("list_objects_v2")
            for s3_prefix, local_base in [("models/", local_models_dir), ("reference_data/", local_data_dir)]:
                for page in paginator.paginate(Bucket=bucket_name, Prefix=s3_prefix):
                    for obj in page.get("Contents", []):
                        s3_key = obj["Key"]
                        rel_path = s3_key[len(s3_prefix) :]
                        if not rel_path:
                            continue
                        target_path = Path(local_base) / rel_path
                        target_path.parent.mkdir(parents=True, exist_ok=True)
                        s3.download_file(bucket_name, s3_key, str(target_path))
                        synced_keys.append(str(target_path))
        return synced_keys

    # --------------------------------------------------------------------------
    # STEP 1: SPEECH-TO-TEXT (ARABIC + ENGLISH CODE-SWITCHING)
    # --------------------------------------------------------------------------
    def _get_whisper(self):
        if MedicalDictationAndCodingService._shared_whisper_instance is None:
            from faster_whisper import WhisperModel

            MedicalDictationAndCodingService._shared_whisper_instance = WhisperModel(
                self.whisper_model_path,
                device=self.whisper_device,
                compute_type=self.whisper_compute_type,
            )
        return MedicalDictationAndCodingService._shared_whisper_instance

    def transcribe_doctor_audio(self, audio_file_path: str) -> str:
        whisper = self._get_whisper()
        medical_code_switch_prompt = (
            "تقرير طبي للمريض: Patient presented with chief complaint, history of present illness, "
            "BP, HR, SpO2, ECG, MRI, CT, CBC, Troponin, Mg, PO, BID, TID, ICD-10-AM."
        )
        segments, _info = whisper.transcribe(
            audio_file_path,
            beam_size=5,
            vad_filter=True,
            initial_prompt=medical_code_switch_prompt,
        )
        return " ".join(seg.text.strip() for seg in segments).strip()

    # --------------------------------------------------------------------------
    # STEP 2: SHARED LOCAL QWEN2.5-7B ENGINE (DICTATION + RECOVERY AGENT)
    # --------------------------------------------------------------------------
    def _get_llm(self):
        if (
            MedicalDictationAndCodingService._shared_llm_instance is None
            and self.gguf_model_path
            and os.path.exists(self.gguf_model_path)
        ):
            from llama_cpp import Llama

            MedicalDictationAndCodingService._shared_llm_instance = Llama(
                model_path=self.gguf_model_path,
                n_ctx=4096,
                n_gpu_layers=-1,  # Offloads to GPU if available, otherwise runs on CPU
                verbose=False,
            )
        return MedicalDictationAndCodingService._shared_llm_instance

    def generate_recovery_or_appeal_response(
        self,
        claim_summary: Dict[str, Any],
        denial_reasons: List[str],
    ) -> str:
        """
        Replaces external paid LLM APIs for your Recovery / Appeal Agent!
        Uses the exact same local Qwen2.5-7B model to generate a formal Saudi NPHIES
        Medical Necessity & Claim Recovery Appeal justification.
        """
        llm = self._get_llm()
        system_prompt = (
            "You are a Senior Saudi RCM Clinical Auditor and NPHIES Medical Necessity Specialist. "
            "Write a formal, evidence-based clinical appeal and medical necessity justification "
            "citing ICD-10-AM and SBS coding standards to overturn or prevent the following claim denial."
        )
        user_prompt = (
            f"Claim Clinical Summary:\n{json.dumps(claim_summary, ensure_ascii=False, indent=2)}\n\n"
            f"Flagged Denial Reasons / Rules:\n{json.dumps(denial_reasons, ensure_ascii=False, indent=2)}\n\n"
            "Provide a concise, persuasive clinical justification ready to attach to the NPHIES claim:"
        )
        if llm is not None:
            response = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.2,
                max_tokens=700,
            )
            return response["choices"][0]["message"]["content"].strip()

        # Fallback template when running tests before GGUF download
        reasons_str = "; ".join(denial_reasons) if denial_reasons else "Clinical necessity verification"
        return (
            f"NPHIES Clinical Necessity Justification: Based on the documented presentation "
            f"({claim_summary.get('chief_complaint', 'acute clinical presentation')}), the ordered "
            f"interventions and primary ICD-10-AM diagnosis meet CHI/NPHIES medical necessity criteria "
            f"to address: {reasons_str}."
        )

    def structure_clinical_note_with_llm(self, raw_text: str) -> Dict[str, Any]:
        llm = self._get_llm()
        system_prompt = (
            "You are an expert Medical Documentation and Clinical Coding AI for Saudi NPHIES. "
            "Convert the physician's Arabic/English dictation into a JSON object with keys "
            "'clinical_form' (chief_complaint, history_of_present_illness, physical_examination, "
            "investigations_and_labs, treatment_plan) in formal medical English, and "
            "'extracted_clinical_entities' (diagnoses_search_queries, procedures_search_queries)."
        )

        if llm is not None:
            response = llm.create_chat_completion(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": f"Doctor Dictation:\n{raw_text}"},
                ],
                temperature=0.1,
                max_tokens=1024,
                response_format={"type": "json_object"},
            )
            content = response["choices"][0]["message"]["content"]
            return json.loads(content)

        return self._heuristic_structure_fallback(raw_text)

    def _heuristic_structure_fallback(self, raw_text: str) -> Dict[str, Any]:
        bp_match = re.search(r"(\d{2,3}/\d{2,3})", raw_text)
        bp_str = f"BP {bp_match.group(1)} mmHg. " if bp_match else ""

        diag_queries = []
        proc_queries = []

        keyword_map = [
            (["chest pain", "angina", "ذبحة", "الم بالصدر"], "Unstable angina", "ICD-10-AM"),
            (["hypertension", "htn", "ضغط"], "Essential (primary) hypertension", "ICD-10-AM"),
            (["diabetes", "dm", "سكر"], "Type 2 diabetes mellitus without complication", "ICD-10-AM"),
            (["cystitis", "dysuria", "حرقان البول", "مثانة"], "Acute cystitis", "ICD-10-AM"),
            (["asthma", "wheezing", "ربو", "حساسية الصدر"], "Asthma, unspecified", "ICD-10-AM"),
            (
                ["back pain", "sciatica", "disc", "غضروف", "عرق النسا", "أسفل الظهر"],
                "Lumbar and other intervertebral disc disorders with radiculopathy",
                "ICD-10-AM",
            ),
            (
                ["gastritis", "reflux", "gerd", "معدة", "ارتجاع"],
                "Gastro-oesophageal reflux disease without oesophagitis",
                "ICD-10-AM",
            ),
            (["ecg", "ekg", "رسم قلب", "تخطيط"], "Twelve-lead electrocardiography [ECG]", "SBS"),
            (["mri", "رنين"], "Magnetic resonance imaging of lumbar spine", "SBS"),
            (["nebulizer", "nebuliser", "بخار", "نبيوليزر"], "Respiratory medication administered by nebuliser", "SBS"),
            (["urine", "urinalysis", "تحليل بول"], "Urine microscopy, culture and sensitivity", "SBS"),
            (["troponin", "تروبونين"], "Serum Troponin assay", "SBS"),
            (["cbc", "صورة دم"], "Complete blood count [CBC]", "SBS"),
        ]

        lower_text = raw_text.lower()
        for triggers, canonical_query, ctype in keyword_map:
            if any(t in lower_text for t in triggers):
                if ctype == "ICD-10-AM":
                    diag_queries.append(canonical_query)
                else:
                    proc_queries.append(canonical_query)

        if not diag_queries:
            diag_queries.append(raw_text[:120])

        return {
            "clinical_form": {
                "chief_complaint": f"Patient clinical presentation per physician dictation ({diag_queries[0]}).",
                "history_of_present_illness": raw_text,
                "physical_examination": f"{bp_str}Clinical examination findings documented by attending physician.",
                "investigations_and_labs": (
                    ", ".join(proc_queries) if proc_queries else "Diagnostic workup ordered per clinical protocol."
                ),
                "treatment_plan": "Pharmacological therapy and clinical follow-up initiated as dictated.",
            },
            "extracted_clinical_entities": {
                "diagnoses_search_queries": diag_queries,
                "procedures_search_queries": proc_queries,
            },
        }

    # --------------------------------------------------------------------------
    # STEP 3: HYBRID MEDICAL CODING (ICD-10-AM + SBS WITH ENGLISH DESCRIPTIONS)
    # --------------------------------------------------------------------------
    def process_dictation_to_claim_form(
        self,
        raw_text: Optional[str] = None,
        audio_file_path: Optional[str] = None,
        top_k_per_entity: int = 2,
    ) -> DictationPipelineResponse:
        if audio_file_path:
            transcription = self.transcribe_doctor_audio(audio_file_path)
        elif raw_text:
            transcription = raw_text.strip()
        else:
            raise ValueError("Either `raw_text` or `audio_file_path` must be provided.")

        structured = self.structure_clinical_note_with_llm(transcription)
        form_data = structured.get("clinical_form", {})
        entities = structured.get("extracted_clinical_entities", {})

        seen_diag_codes = set()
        suggested_diagnoses: List[SuggestedMedicalCode] = []
        for q in entities.get("diagnoses_search_queries", []):
            matches = self.code_index.search(q, code_type="ICD-10-AM", top_k=top_k_per_entity)
            for m in matches:
                if m["code"] not in seen_diag_codes:
                    seen_diag_codes.add(m["code"])
                    suggested_diagnoses.append(
                        SuggestedMedicalCode(
                            code=m["code"],
                            code_type="ICD-10-AM",
                            official_english_description=m["official_english_description"],
                            matched_query=q,
                            confidence=m["confidence"],
                            is_primary=(len(suggested_diagnoses) == 0),
                            doctor_approved=False,
                        )
                    )

        seen_proc_codes = set()
        suggested_procedures: List[SuggestedMedicalCode] = []
        for q in entities.get("procedures_search_queries", []):
            matches = self.code_index.search(q, code_type="SBS", top_k=top_k_per_entity)
            for m in matches:
                if m["code"] not in seen_proc_codes:
                    seen_proc_codes.add(m["code"])
                    suggested_procedures.append(
                        SuggestedMedicalCode(
                            code=m["code"],
                            code_type="SBS",
                            official_english_description=m["official_english_description"],
                            matched_query=q,
                            confidence=m["confidence"],
                            is_primary=(len(suggested_procedures) == 0),
                            doctor_approved=False,
                        )
                    )

        return DictationPipelineResponse(
            encounter_id=f"ENC-{uuid.uuid4().hex[:10].upper()}",
            created_at_utc=datetime.now(timezone.utc).isoformat(),
            raw_transcription=transcription,
            clinical_form=ClinicalFormSection(
                chief_complaint=form_data.get("chief_complaint", ""),
                history_of_present_illness=form_data.get("history_of_present_illness", ""),
                physical_examination=form_data.get("physical_examination", ""),
                investigations_and_labs=form_data.get("investigations_and_labs", ""),
                treatment_plan=form_data.get("treatment_plan", ""),
            ),
            suggested_diagnoses_icd10am=suggested_diagnoses,
            suggested_procedures_sbs=suggested_procedures,
            status="PENDING_DOCTOR_APPROVAL",
        )


if __name__ == "__main__":
    service = MedicalDictationAndCodingService(codes_db_path="/tmp/saudi_nphies_codes.db")
    sample_dictation = (
        "المريض 54 سنة جاي بـ severe chest pain بقاله ساعتين وعنده diabetes و hypertension "
        "والـ BP 160/95، عملناله ECG وسحبنا Troponin، التشخيص Unstable angina."
    )
    result = service.process_dictation_to_claim_form(raw_text=sample_dictation)
    print(result.to_json_str(indent=2))
    appeal = service.generate_recovery_or_appeal_response(
        claim_summary=result.clinical_form.dict() if hasattr(result.clinical_form, "dict") else {},
        denial_reasons=["Missing medical necessity justification for STAT Troponin I (73200-00)"],
    )
    print("\n>>> Unified Local Qwen Recovery Agent Output:\n", appeal)