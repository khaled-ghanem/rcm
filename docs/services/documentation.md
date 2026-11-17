# Documentation and coding

A doctor's recording or typed note becomes a faithful English clinical form, then ICD-10-AM and SBS
suggestions the doctor ticks, then a pre-submission check of the services with a medical-necessity note when
the risk is high. Every code is a suggestion; nothing unapproved is used. Profiles `documentation` (keys; no
prediction, the check answers `not_assessed`) and `suite`.

## Flow

1. Record or upload audio (wav, webm, ogg, mp3, m4a, flac; at most 25 MB) or type text.
2. Transcribe (faster-whisper), structure into the form with the language model, verify, list the gaps.
3. Suggest ICD-10-AM and SBS codes; the doctor edits the form and ticks codes.
4. Approve and predict: save the form and ticked codes, score the services as a PA request through the
   Auditor's ScoringService, and draft a necessity note when the risk is at least 0.5.
5. Optionally link the approved form to a claim as a `clinical_note` document (needs a Claim Check or Recovery
   subscription: 403 `service_not_subscribed`; unapproved: 409 `not_approved`).

## The form and its verifier

- Five English sections (`src/rcm/dictation/form.py`, `SECTIONS`): chief_complaint,
  history_of_present_illness, physical_examination, investigations_and_labs, treatment_plan, plus the
  diagnoses and services named. Anything not dictated is exactly "Not documented".
- The model fills a JSON schema passed as a grammar (`src/rcm/dictation/engine.py`). Without a model the form
  stays empty and codes are still found from the English terms.
- `verify_form` removes stock sentences, flags numbers or doses not in the dictation (Arabic digits and number
  words are read) and non-English text. `documentation_gaps` lists missing duration, examination,
  investigation reason, diagnosis and plan as English and Arabic tasks; it never fills them.
- `src/rcm/dictation/facts.py`: `with_vitals` adds dictated blood pressure, pulse, temperature, SpO2 and
  respiratory rate to the examination; `known_conditions` (negation-aware) are offered for coding marked "from
  the history", never as the working diagnosis.
- The necessity note is drafted from the approved form only; the model's draft is kept only if it adds no
  number and is English, otherwise a template is used.

## Codes

- One suggestion shape (`src/rcm/codes/search.py`): code, code_type, official_english_description,
  block_title, confidence high, medium or low, score, `doctor_approved` false.
- Coding stays at what was said (`src/rcm/codes/icd.py`). A diagnosis said without a detail gets the category's
  "unspecified" code: "acute otitis media" is H66.9, not H66.0 suppurative. A best match that adds a detail the
  doctor did not say gives way to that code. Common phrases have the Alphabetic Index default, for example
  "gastroenteritis" is A09.9 and "upper respiratory tract infection" is J06.9.
- An unspecified first code comes with `specify`: the more specific codes of the same condition. Each one names
  it, adds a detail and is never "Other". The page asks "More specific?" and one click swaps the unspecified code
  for the chosen one. The approved code's official description is the note's diagnosis line, so code and note
  agree. Nothing is picked for the doctor.
- The diagnosis as the doctor said it, after a marker such as "التشخيص" or "impression", is searched beside the
  model's wording (`said_diagnoses`). A code both find is listed once, in the doctor's words.
- The public seed glues the next block's title to some descriptions ("... A15-A19 Tuberculosis", 73 codes). The
  catalogue drops it at load. Measured on 71 phrases: first suggestion right 58 → 69, in the top 3 66 → 71.
- ICD-10-AM: `ml/build_icd10am.py --from-file <licensed list> [--edition 10th]` or `--from-package` writes
  `data/reference/icd10am.json.gz` (git-ignored; pushed with `scripts/aws_sync.py push-s3`). The licence
  belongs to IHACPA and the hospital supplies the licensed list; the file in use is an unofficial development
  seed (origin `unofficial-seed`). Labelled set: `tests/data/icd_gold.csv`.
- SBS: see [claims.md](claims.md), "SBS V3 codes".
- Routes: `GET /v1/codes/search?q&system=icd10am|sbs&category&limit`, `GET /v1/codes/icd/{code}` (viewer, also
  with an API key).

## Speech and the language model

- Speech: faster-whisper with `RCM_WHISPER_MODEL` (default `models/saudi_rcm_whisper_turbo_ct2`,
  whisper-large-v3-turbo in CTranslate2), `RCM_WHISPER_DEVICE` auto, compute type int8. `auto` falls back to
  the CPU once when the CUDA 12 libraries are missing (`engine.CUDA_MISSING`).
- Mixed Arabic and English speech (2026-11-13): the language is never forced. The recognizer gets a short
  bilingual style example and a closed list of Latin abbreviations plus the department's investigation words
  (`src/rcm/dictation/lexicon.py`; no drug names), returns each word's probability, and does not carry one
  segment into the next (no repeating loop after a pause). It keeps faster-whisper's own silence settings: 1 s
  of silence split a word on one test recording. Measured on the owner's three test recordings: without the
  prompt "chest pain" came out "شست بين" and "MRI" "امر اي"; with it both came out right, the prompt holding
  neither word. Three short recordings of one voice are not a test set (BACKLOG).
- After the recognizer (`src/rcm/dictation/review.py`): unsure English terms, numbers and doses are returned
  as `low_confidence` and marked on the page; certain fixes are made and listed in `corrections` (an
  abbreviation's letter case, a tooth said in Arabic words to its FDI number, a tooth said by its place gets
  its number after the words); a number that is no FDI tooth and a drug name in Arabic letters before a dose
  are listed for the doctor. Drug names are never changed. Text the doctor typed is never changed.
- In the background (`RCM_DICTATION_ASYNC`) the transcript is saved as soon as it is heard (stage
  `structuring`), so the page shows it while the form is written. `timings` gives the seconds of each step.
- One local model serves every language task (`src/rcm/services/llm_engine.py`): the base Qwen2.5-7B-Instruct
  Q4_K_M GGUF, in-process through llama.cpp (`RCM_LLM_GGUF_PATH`, context 8192) or an OpenAI-compatible server
  (`RCM_LOCAL_LLM_BASE_URL`). Calls are serialized. `clients(settings)` returns (reader, writer) by
  `RCM_LLM_PROVIDER` (`local_qwen` default, or `none`; no external provider exists). The same reader serves dictation,
  advice, appeal letters and SBS rerank; with no model every task uses rules and templates.
- The base model is served because a fine-tune scored the same after the verifier but needed many removals
  (docs/reports/dictation_eval_base.md, docs/reports/dictation_eval_finetuned.md). A retrained model returns
  only if it beats the base model on this evaluation.
- Newer candidates were measured on 2026-11-17 (docs/reports/llm_candidates_2026-11.md): on CPU Qwen3.5-4B and
  9B kept fewer facts, returned empty forms and were 2 to 3 times slower, so Qwen2.5-7B stays. The server path
  sends `enable_thinking: false` and `RCM_LLM_MODEL_NAME` names the served model; a GPU re-measures Qwen3.5.
- Measure: `python ml/evaluate_dictation.py [--gguf <model>] [--tenant <id>] [--every-scenario N]`. Release
  order: no fabrication, completeness, facts kept, coding.
- Runtime on the servers and its speed: [OPERATIONS.md](../OPERATIONS.md), "Language model runtime". On CPU
  servers set `RCM_DICTATION_ASYNC=1`: process answers 202 with the encounter `processing` and the page polls.

## Storage

- `clinical_dictation_encounters` (`src/rcm/db/dictation_models.py`): member id as an HMAC; transcription,
  form, suggestions and approved codes encrypted; `check_json` plain (lights and risk only).
- Audio at `uploads/doctor_audio/<tenant>/<encounter>.<ext>` and the necessity note at
  `exports/recovery_appeals/<tenant>/<encounter>-necessity.json`, sealed with the data key (S3 when a bucket
  is set).
- `dictation_samples` is the measuring set: the 54 synthetic samples only in a sandbox, uploads only in a real
  tenant (see [DATA_REQUESTS.md](../DATA_REQUESTS.md)).

## Routes and screens

- `POST /v1/dictation/process` (multipart: file and/or text, payer, department, member_id, provider_id,
  language; operator, 201 or 202; `RCM_DICTATION_PER_MINUTE` 10). The encounter carries `stage`, `timings`,
  `low_confidence` and `corrections` (all in the encrypted transcription column; only the stage is plain).
- `GET /v1/dictation/encounters[?limit]`, `GET /v1/dictation/encounters/{id}`, `POST
  /v1/dictation/encounters/{id}/approve-and-predict`, `GET .../{id}/claims`, `POST .../{id}/link`.
- `GET /v1/dictation/samples` (operator), `POST /v1/dictation/samples/upload` (admin, 20 MB).
- Web: `/documentation` (DictationPage), `/documentation/codes` (CodesPanel), `/admin/samples`.
