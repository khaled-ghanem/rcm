# Documentation & coding: from the doctor's voice to a faithful, coded form and the check before sending

The fourth product of the suite (decided with the user 2026-10-23). It changes one standing rule: the system now
**suggests** ICD-10-AM codes, always as suggestions a doctor ticks; nothing is used until approved. Code in
`src/rcm/dictation/` (form, engine, synthetic, store, service), `src/rcm/codes/icd.py` and `search.py`,
`src/rcm/api/dictation_routes.py`, the web page `/dictation` (`web/src/pages/DictationPage.tsx`).

## The flow

1. **Record or paste.** The browser records (MediaRecorder) or a file is uploaded (wav, webm, ogg, mp3, m4a, flac;
   25 MB), or the text is typed. The recording goes to the store (S3 on EC2) as
   `uploads/doctor_audio/<tenant>/<encounter>.<ext>`, encrypted with RCM_DATA_KEY first; the plain copy for the speech
   model is a temporary file deleted as soon as it is read.
2. **Transcribe**: faster-whisper with the CTranslate2 Whisper (`RCM_WHISPER_MODEL`); the language is detected.
   Note: the notebook converts `openai/whisper-large-v3-turbo` without training it, so it is the stock model.
3. **Structure**: the local Qwen (or the configured provider) fills five English sections under a JSON schema passed as
   a grammar: chief complaint, history of present illness, physical examination, investigations and labs, treatment
   plan, plus the diagnoses and services the doctor named. Rules in the prompt: only what was said; a section not
   dictated is exactly "Not documented"; English only; doses and numbers as said. Without a model the form stays empty
   for the doctor and codes are still found for the English terms the doctor said (code-switched speech keeps them).
4. **Verify** (`rcm/dictation/form.verify_form`): stock sentences are removed (the fillers the fine-tuning data taught,
   e.g. "Targeted clinical examination performed"); every number and dose not in the dictation is flagged (Arabic
   digits, the Arabic decimal point and number words such as "ساعتين" are read); text that is not English is flagged.
   Flagged sections are highlighted; the doctor edits and signs.
5. **Gaps**: what a medical-necessity reviewer looks for and the form does not say (duration, examination, the reason
   for an investigation, the diagnosis, the plan), as tasks in English and Arabic. The system never writes them.
6. **Codes**: each diagnosis against ICD-10-AM, each service against SBS V3, every suggestion with `code`, `code_type`,
   `official_english_description`, `confidence` (high / medium / low), `score` and `doctor_approved: false`.
7. **Approve & check** (`/approve-and-predict`): the edited form and the ticked codes are saved; the services become a
   prior-authorization request scored by the same service as `/v1/score` (an SBS code a person mapped to a hospital
   service in the review queue is scored as that service; an unknown one comes back "not assessed"). The answer: the
   risk (highest chance of a cut), each service's light and next steps, and when the risk is 50% or more a **medical
   necessity note** drafted from the approved form only (the model's draft is kept only if it adds no number and is
   English; else a template). The note is stored as `exports/recovery_appeals/<tenant>/<encounter>-necessity.json`.

This is the pre-submission side. The recovery agent stays the post-denial side (it works on denied claims with
evidence ids); both use the same local model.

## Data

* `clinical_dictation_encounters` (alembic 0014): the product spec's columns; `member_id` is the per-tenant HMAC of
  the patient id; transcription, form, suggestions, approvals and the note are `EncryptedJSON`; `check_json` holds the
  check (lights, risk, no clinical text).
* `dictation_samples`: the measuring set. A sandbox tenant gets the 54 synthetic dictations
  (`store.seed_synthetic`); a real tenant's admin uploads real ones (columns in `docs/data_requests.md`, item 8).

## ICD-10-AM

`ml/build_icd10am.py` builds `data/reference/icd10am.json.gz`. The licensed list (IHACPA; Saudi Arabia uses the 10th
edition) comes from the hospital: `--from-file`. Until then a development seed from the public `icd10-am` PyPI package
(39,804 assignable codes, edition not stated; some descriptions are corrupted, e.g. A09.9, and wording of older editions
appears, e.g. E11.90) is marked `unofficial-seed` and shown as such. Search: BM25 with the SBS tokenizer, clinical
abbreviations (HTN, T2DM, UTI, GERD...), preference for the code that adds no unstated detail ("unspecified" before
"other"), external causes and the Australian supplementary U78-U88 codes ranked down. Labelled set
`tests/data/icd_gold.csv` (24 phrases).

## Measuring

`python ml/evaluate_dictation.py [--gguf <model>] [--tenant <id>] [--every-scenario N]` writes
`docs/reports/dictation_eval*.md`. The release rule: the fabrication test first (missing sections stay "Not
documented"), then completeness, facts kept and coding. Results: [local_ai.md](local_ai.md).

## API

| Method & path | Role |
|---|---|
| POST /v1/dictation/process (multipart: file and/or text, payer, department, member_id, provider_id, language) | operator (also an API key) |
| GET /v1/dictation/encounters, GET /v1/dictation/encounters/{id} | viewer |
| POST /v1/dictation/encounters/{id}/approve-and-predict | operator |
| GET /v1/dictation/samples; POST /v1/dictation/samples/upload | operator; admin |
| GET /v1/codes/search?q=&system=icd10am\|sbs; GET /v1/codes/icd/{code} | viewer (also an API key) |


## 2026-10-27: vital signs and known conditions without a model

`rcm.dictation.facts` reads what plain patterns can read for sure, after the model (or without one): the dictated
blood pressure, pulse, temperature, SpO2 and respiratory rate (Arabic or Latin digits, sane ranges) are added to the
examination when it lacks them, so no false "document the examination" gap; the patient's known conditions
(hypertension, diabetes and its type, asthma, dyslipidaemia, hypothyroidism, chronic kidney disease; negations
respected) are offered for ICD-10-AM coding as `source: "history"`, shown as "From the history", and are not the working
diagnosis the gap asks for. The code picker warns under a low-confidence group.
