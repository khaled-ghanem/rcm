# Teriaq | ترياق — product roadmap

Living document. Decisions are dated; change them here, not only in chat.

## What Teriaq is (decided 2026-10-22)

Teriaq is a healthcare AI company that ships a **suite of independent products**. Each product is sold and used on its
own: embedded in the customer's system (API) or as a standalone web app. Products can work together, but none depends
on another, and they are never marketed as one pipeline: in a real hospital the documentation comes from many systems
(EMR, LIS, RIS) and arrives attached to the claim.

The current data (one hospital, Saudi German Hospital, patient fields removed) is **prior-authorization data**: median
23 min from service to payer decision, 67.5% within 1 h, file named `approval_data_sent_to_cand.csv`. So everything we
ship now works on approval requests / claims **after they are formed**.

## Services (corrected by the user 2026-10-23)

| Service | What it does | Channels | Status |
|---|---|---|---|
| **Prior authorization** | Before a PA request is sent: rejection probability, expected reason code, corrections from the model + rules; flags requests that do not need PA | **one service, two channels**: real-time API inside the hospital system (`POST /v1/score`) or file upload (Excel / CSV); a test console UI for the API | model + batch flow ready; API keys, console and the not-required alert to build |
| **Claims (no prior auth)** | Claims that go straight to the payer after the service (often through third parties / RCM companies such as Selat): denial prediction before submission, and **recovery** of what was denied | file upload; JSON check API (`POST /v1/claims/check`) | built 2026-10-23 on the synthetic world: uploads, check before sending, risk model, recovery agent and the `/claims` workbench ([claims.md](claims.md)); real-data validation waits for a client's claims |
| **Documentation & coding** | A doctor's dictation (voice or text, Arabic/English) -> a faithful English clinical form -> ICD-10-AM and SBS suggestions the doctor ticks -> the pre-submission check and a necessity note | web (record/paste) and API (`/v1/dictation/...`) | built 2026-10-23 ([dictation.md](dictation.md)); synthetic measuring set until real dictations are uploaded; ICD-10-AM seed until the licensed list |
| **Insights** | From payer answers: where money is lost, why, who fixes it | upload of answered files | interactive 2026-10-23 ([app.md](app.md), Insights): every chart filters the view (month, reason, payer / department / service / category), filters in the URL, where the money is lost by dimension, the denied lines behind the view |

Names are open (earlier mockup used ترياق تنبؤ / ترياق لحظي / ترياق استرداد / ترياق رؤى).

Claims prediction and the claim-recovery agent (the most important component): design in
[docs/claims_and_recovery_architecture.md](claims_and_recovery_architecture.md), agreed 2026-10-23 (agent first, a
person approves every submission). Build steps there (A-H); **A is done** (2026-10-23): the synthetic claims world with
real payer names, its answer key and validation report, the knowledge base (payer settings, contracts, price lists,
regulations) and its admin upload API — [docs/claims_world.md](claims_world.md). **B-H are done too** (2026-10-23): the
evaluation harness, tools and agent ([recovery_agent.md](recovery_agent.md)) and the claims data, check, model and
workbench ([claims.md](claims.md)).

## Claims without claims data (findings 2026-10-23, SGH export)

- Same actors and vocabulary as PA (payers, services, diagnoses, NPHIES reason codes) and the same payer clinical logic
  (MN-1-1), so the **medical-necessity part transfers**; billing / contract / admin / eligibility / filing reasons do not.
- Closest proxy for the claims-only population: requests under the PA threshold, 22.2% of requests (10.0% of lines) under
  300 SAR, 78% pharmacy, cut 31.8% vs 24.9% above.
- Recovery signal: 29,711 lines were denied with a CHI code and approved later (8.1% of coded denials; decided in 73 min
  median vs 33 for those that stayed denied). Reversal rate by reason: MN 6.2%, coverage/billing/admin 8.9%,
  documentation 11.6%, history-dependent 11.8%; by payer MedGulf 11.6% ... Tawuniya 7.0%. Caveat: we do not know which
  denials were appealed, so this measures how often payers reverse, not the chance an appeal succeeds.
- `SubRequestFollowupFrequency` (not parsed yet): 96.5% = 1, 1.0% = 2 (cut 55.5%, decided 2x slower), 2.5% = 0. Meaning to
  confirm with the hospital; if it counts re-submissions it is a direct recovery label.

Not built and NOT shown anywhere (website or app) until ready: dictation -> clinical report, medical coding (ICD-10-AM /
SBS), document reading, X-ray AI, DRG readiness. No UI is designed for them now.
Out of scope: charge capture (pricing the invoice from contracts).

## Rules that follow from this

- The website shows only ready products. Current product line: «اعرف قرار شركة التأمين قبل أن ترسل».
- The invariant "the system never suggests ICD codes" stays until a coding model exists.
- Corrections come from the model (reason family / code + actionable factors: diagnosis or complaint missing, price far
  from usual, duplicate) plus the rules; the LLM only rewords them (existing advice layer).
- National prior-auth framework (CHI categories, supplied by the user) is used to flag **requests that do not need
  prior authorization** (e.g. routine consultation under the payer's threshold), not "missing approval number" (the
  line already is the PA request). Payer thresholds (typically 300-500 SAR) are set per payer in Admin.

## Brand (decided 2026-10-22)

- Name **ترياق | Teriaq** (English = transliteration). Static mark / app icon: teal tile with «يا».
- Motion (chosen option B): the «يا» / «IA» tile swaps to «AI»; website and splash only, static inside the app.
- Company line: «ذكاء هادئ للرعاية الصحية» / "Calm intelligence for healthcare".
- Look: calm, clear, honest. Teal #0E7C7B, ink #0F1E2B, ground #F5F8F7, deep blue #0B2A4A for brand moments only,
  IBM Plex Sans Arabic, Latin digits for numbers and codes.
- Before launch: trademark check at SAIP and domain check (web search found no health/AI company named Teriaq).

## UX decisions (2026-10-22)

- Task-first app: a "Today" screen and a correction worklist; services are presented on the website, not inside the app.
- Worklist is request-centric, grouped by the action the user must take (documentation, price, duplicate, does not need
  PA, missing data). Each issue shows source + measured precision, the fix, "done" and "not a problem?" (feedback).
- Product switcher in the top bar: a tenant sees only the products it bought.
- Rules studio: visual logic (if / and / then), scope, test-on-history with a what-if simulation before activation.
- Mockup canvas: https://claude.ai/artifact/PvYq8mLgGdkt5epzRkqN9B (brand, website, Predict Today, Predict worklist,
  Live test console, rules studio). Sample data on it is labelled; rule numbers are real.

## Data facts

- Medical necessity causes 48% of cut lines; MN-1-1 is 57.5% of coded cuts. Most are fixed by documenting the diagnosis
  and the complaint in the request itself.
- Service mix: Investigations 50% of lines (1,470 codes), Pharmacy 33% (4,747), Procedures 17% (1,679). Internal codes
  map to SBS (labs, imaging, procedures, dental), SFDA-GTIN (drugs) and GMDN (devices) per the CHI mapping guideline.
- Everything learned from SGH is that tenant's layer; a new client needs 6-12 months of answered files for its own model.

## Official sources (for rules)

SBS V3 (effective 2026-01-01; 9,937 active, 412 inactivated codes; Tabular List and Alphabetic Index as PDF); CHI
"Guidelines for mapping provider service lists to standard code sets" (2023); SFDA registered drugs list; CHI unified
policy / tiers benefit package; NPHIES adjudication reason codes (71, in the repo); CHI prior-authorization categories.

## Patient key (decided 2026-10-22)

HMAC with a per-tenant secret: PatientID/MRN when present, else the pseudo key (company, grade, age, department), HMAC'd
and marked approximate. Only (key, service, date) is kept, for cross-request rules. **Built 2026-10-23** (phase 6).

## Model provider (decided 2026-10-23)

External LLM API now, and everything may be sent to it: there is no patient data yet (the world is synthetic, the export
has no patient fields). A local model replaces it before real patient documents arrive; the agent keeps the provider
behind the `LlmClient` interface so the switch is a setting.

## Privacy gap to close before any claim about storage

The API kept every upload as `data/batches/<id>.input.{csv,xlsx}` (the full file, including any patient id and clinical
text). **Done 2026-10-23** (`rcm/batch/storage.py`): the upload is deleted when its batch ends (done or failed), and with
`RCM_DATA_KEY` set the upload (while it waits) and the result workbook (which repeats the original columns) are
encrypted at rest and decrypted in memory only; a missing key on an encrypted file is 503 `data_key`. The summary, lines
and outcomes files hold no patient fields. (`/v1/score` already stores only HMAC hashes, flags and probabilities.)
Without a key the result workbook stays plain: set the key in every real deployment.
The claims tables (`claims`, `claim_documents`) are a new class of data: with a real client they will hold diagnoses and
clinical text. **Done 2026-10-23**: diagnoses and document sections are encrypted at rest with `RCM_DATA_KEY` (Fernet,
rotatable), prod refuses to load claims without the key, patient ids are HMAC'd per tenant, and an admin can delete a
claim with its documents. Still open: a retention period (delete or archive after N months) and access rules per role
for document text.

## Decisions of 2026-10-23 (local AI, dictation, AWS)

- One local model (Qwen2.5-7B GGUF) for every language task; an external API only when named (`LLM_PROVIDER`).
- Dictation and coding are built: ICD-10-AM codes are suggested, always ticked by a doctor (the old "never suggest ICD"
  rule is replaced by this).
- All storage in S3, the services on EC2, the database on RDS ([aws.md](aws.md)).
- The 50+ real dictations join the data requested from hospitals, uploaded by the admin ([data_requests.md](data_requests.md));
  synthetic until then.

## Phases

| # | Scope | Status |
|---|---|---|
| 0 | Brand, website, mockups of Predict, Live console, rules studio | draft 2026-10-22, awaiting feedback |
| 1 | Rule engine v2: rules in the database, packs (national / payer / learned / custom), versions, effective dates, test-on-history and what-if simulation, draft -> measured -> approved -> active, audit | done 2026-10-23 (API; UI in phase 5) — see docs/rules_engine.md |
| 2 | Code mapping: SBS V3 + SFDA extraction, internal code -> standard code matcher with confidence, review queue | SBS done 2026-10-23 ([codes.md](codes.md)): official catalogue (9,937 codes), validity on the service date, matcher (untouched test: top-1 70%, top-5 91%), review queue API + UI, checks in the claim check. SFDA/GTIN waits for a formulary file (SFDA publishes no downloadable list) |
| 3 | First national pack: PA-not-required (with payer thresholds), code validity (SBS V3), policy limits | done 2026-10-23 for PA-not-required (CHI categories + the payer threshold set in the knowledge base; info) and SBS V3 validity (soft) — docs/rules_engine.md; policy limits wait for policy data |
| 4 | Teriaq Live: API hardening (keys, latency, per-tenant model) + test console UI | done 2026-10-23 ([live_api.md](live_api.md)): API keys (HMAC only, machine endpoints only, never admin, per-key rate limit), `X-Response-Time-Ms`, `/v1/score` 1 line 1.1 s -> 0.25 s p50 and 100 lines 0.5 s with identical answers, Live console (keys + request tester). Per-tenant models designed, built when a second hospital's history exists |
| 5 | Front end rebuilt on the design system (Predict, Insights, Recover, Live console, Admin) | done 2026-10-23 ([app.md](app.md)): brand tokens, shell with product switcher (products per tenant) and side navigation, Today, the request-centric correction list (issues by action with source and measured precision, done / not a problem), rules studio on the phase 1 API, payers and thresholds, Live console with sample cases; Insights made interactive (the last step) |
| 6 | Cross-request rules with HMAC patient keys | done 2026-10-23 ([rules_engine.md](rules_engine.md), "Cross-request rules"): per-tenant HMAC member keys, `member_events` (key, service, date, request HMAC) with a retention, repeat fields across files and API calls, `patient_id` on API lines, admin summary and delete. Repeat rules wait for files with patient ids to be measured again |

## Open questions

- Confirm with the hospital that the file is prior-authorization data.
- Official SBS V3 Excel (only PDFs found; a third-party V2 dataset exists on Hugging Face).
- Shared login / admin across products, or fully separate accounts per product.
