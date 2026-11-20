# Data we need from a hospital, and where the admin loads it

Until a hospital's real data is loaded, each product runs on what exists: the SGH prior-authorization export (the
prediction model), the synthetic claims world and the synthetic dictations (sandbox tenant). Every item below has an
upload in the app (or a build command for reference lists); synthetic and real data never mix in one tenant.

| # | Data | Why | Where it is loaded | Columns / format | Status |
|---|---|---|---|---|---|
| 1 | Answered PA / claim files (with the payer's decision) | Insights, the back-test, retraining the model on the hospital | Insights → "Add answered files" (`POST /v1/batches?kind=adjudicated`) | the export layout (`docs/services/prior_auth.md`, `RAW_COLUMNS`) | SGH export only |
| 2 | Claims, approvals, coverage | Claims check, recovery agent | Claims → Load data (`POST /v1/claims/upload?kind=claims\|approvals\|coverage`) | `docs/services/claims.md`, "Loading claims" | synthetic world |
| 3 | Denied claims with their appeal outcome | Measuring the recovery agent on real denials (release gate) | Claims → Load data (claims with outcome, reason codes, decided_on) | as 2, with the answer columns | missing |
| 4 | Contracts, price lists, clauses | Price checks, deadlines, contract disputes | Admin API `/v1/admin/kb/contracts` (+ prices upload, clauses) | `docs/ARCHITECTURE.md`, "Data model: claims and recovery" | synthetic contracts |
| 5 | Payer settings: PA threshold, filing / resubmission windows | "Does not need PA", deadlines | Admin → Payers and thresholds (`PUT /v1/admin/kb/payers/{payer}`) | per payer | not set |
| 6 | Payer regulations / circulars | The agent's legal basis beyond the CHI regulation | `POST /v1/admin/kb/regulations` | source, ref, text (+ Arabic) | CHI regulation only |
| 7 | Internal service codes -> SBS V3 | Claim check, scoring dictated services | Claims → Service codes (review queue) | internal code, name, category | suggested, not confirmed |
| 8 | **Doctor dictations with the form and codes a coder wrote (50 or more)** | Measuring and improving dictation (`ml/evaluate_dictation.py`) | Documentation & coding → Measuring samples (`POST /v1/dictation/samples/upload`, admin) | `ref, transcript, chief_complaint, history_of_present_illness, physical_examination, investigations_and_labs, treatment_plan, icd_codes, procedures` (CSV or Excel; an empty section means "not dictated") | 54 synthetic |
| 9 | The licensed ICD-10-AM list (10th edition) | Diagnosis codes in dictation and checks | `python ml/build_icd10am.py --from-file <file> --edition 10th` (then `scripts/aws_sync.py push-s3`) | code, description (+ chapter) | development seed (unofficial) |
| 10 | Drug formulary with SFDA / GTIN codes | Coding and checking pharmacy lines | not built yet | internal code, name, SFDA code | missing |
| 11 | A patient id (MRN) column in uploads and API calls | Cross-request rules (repeats) with a real key | the same uploads (`PatientID`/`MRN` column) and `patient_id` on API lines | stored as a per-tenant HMAC only | missing |
| 12 | PA request timestamps (sent / answered) | Deemed approval (CHI art. 90-6) | answered files (1) with the two times | | missing |
| 13 | Meaning of `SubRequestFollowupFrequency` | May be a resubmission counter (a direct recovery label) | a question to the hospital | | open |
| 14 | **The NPHIES messages the hospital sends and receives, as JSON** (claim responses, information requests, prior-auth requests with their responses, payment reconciliations) | The same feed from any HIS: answers, approvals and the money actually paid, with no sheet to fill | Claims → Load data, NPHIES messages (`POST /v1/claims/upload?kind=nphies`) | FHIR JSON as exchanged (Bundle, poll-response or NDJSON); a day's export holds a prior-auth request and its answer | asked: can the HIS export them? |

After the free Denial X-ray, a prospect who does not subscribe has its data purged from the deployment from
Control (Main server, Purge an organization); the receipt keeps counts only, and older backups still hold it
until they age out (docs/OPERATIONS.md, "Server actions (from Control)").
