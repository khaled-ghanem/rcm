# Backlog

Open work, one item each, grouped by area. Each item is checked against the code: it is not done today. Change
plan numbers (Cn) refer to the index in [services/recovery.md](services/recovery.md); D-numbers are the open
questions in [DECISIONS.md](DECISIONS.md). The current refactor steps are in
[MASTER_PLAN.md](../MASTER_PLAN.md).

## Denial Recovery

- Ask for a reason when a package is rejected, store it per playbook and code, report rejections by playbook,
  and offer the person's alternative on "prepare again" (today only a note is stored).
- For "a person decides" lines with no playbook, let the model propose an action with evidence, as a
  suggestion only.
- Show "read by: rules / rules + model" on every paper reading and package (today only the physician checklist
  shows it).
- Let a model find extra verbatim quotes in a paper, shown as "found by the model", measured on the bench
  before it is turned on.
- CV-2-1 and AD-2-3 with no coverage on file: ask for the visit's eligibility response as the one paper, and
  accept CoverageEligibilityResponse uploads.
- Fetch the paper from the EMR (FHIR DocumentReference or DiagnosticReport, or a folder drop); needs a first
  hospital.
- A whole line denied while an approval covers part of it: split into a correction (approved quantity) and a
  close (the excess).
- Group the clinical work list by treating doctor or department.
- Rename the specialist view "Needs one paper" to "Needs an administrative paper".
- Remove the server leftovers of the small-lines batch: `POST /v1/recovery/batch/{prepare,approve}`, the
  `small_sar` setting, web `batchLines`.
- Align the Excel workbook's queue labels (`triage.WORDS`) with the screens ("Administrative and technical",
  "Clinical"); drop "finance role" wording from the settlement docstring.
- Send doctor links automatically (SMS, mail, WhatsApp) with a daily digest, reminders and SMS one-time codes
  (C9).
- Read handwriting on round sheets (today the physician types it).
- Talk-to-the-payer kit: contact log (date, person, reference, outcome), peer-to-peer brief, next follow-up
  date.
- Expert notes per payer that the agent can cite with an evidence id (the kb payer `notes` setting is not
  read).
- Before approving a clinical package the physician ticks the two or three facts it rests on.
- A morning list ("my work today"): overnight arrivals by deadline bucket, with the day's count done.
- Separation of duties: a denial is not worked by the person who entered the claim.
- Bulk dispute as one package across claims (`/patterns/act` makes one draft per claim).
- Import NPHIES OperationOutcome and error responses (today numeric errors arrive only as reason codes).
- Payer style learned from won appeals; per-payer justification forms; an unspecified-ICD warning (C19).
- Measures: first-round overturn per payer, style and round; net recovered per round; drop-zone auto-link
  share; show them in Insights and the owner console (C12, C21, C30, C45).
- The medical director's page of the executive report and per-payer contract disputes (C52).
- Patterns turned into prevention-rule candidates through the rules engine (C54).
- Pharmacy: load an SFDA product list (CV-4-10), pack-size appeals, indication matching (C25, C37).
- Dental: a missing tooth or surface on a line flagged as a coder fix (C26).
- Column mapper: a model proposing headers (C2); remark reading by a model in the triage with a labelled set
  (C3).
- Calibrate the post-billing world mix on a real rejection sheet with appeal outcomes (C1).
- Show a line's amount basis and warn when it is unproven (`billed`, `gross`, `net_unproven`): today it is
  kept on the item and counted in the upload's answer only.
- Tax: an amount that includes VAT is not separated from the claimed amount.
- Evaluation: let the simulated staff complete review tasks. Since a false duplicate goes to review the agent
  recovers none of them there (18 issues, SAR 7,426 on the standard world), and nothing measures the review.
- NPHIES import reads items and decisions one claim at a time; batch it before a large hospital's files.
- The triage reads each claim with its own queries (about 2.5 ms a denied line on SQLite): batch the reads
  before files above 20,000 denied lines.
- A rejections sheet with one row per claim and no service line is refused (`service_code` missing): decide
  whether a claim-level line is worth loading.
- Old Excel files (.xls) are refused with a clear message; reading them needs another library.
- Simulate partial reversals in the agent evaluation.
- Regenerate docs/reports/intake_evaluation.md with the bench `--report` (it shows an older case count).
- Clinical reviewer: choose the model and hosting (D18, C28); measure it on 200 labelled real lines (C38).
- Criteria cards: a named clinician cites, approves and activates them (D17, C31); legal check of each source.
- Multi-client workspace for RCM companies (C13, C56), plan shapes with a success fee (C55), business measures
  in the owner console (C57).

## Denial Insights

- Lines from an outside sheet show a running request number when the claim number is not all digits; the
  outcomes table has no column for the hospital's own claim reference.
- The answers upload has no screen to confirm columns: an unsure layout is confirmed in Recovery first.

- `amount_denied` of a rejected line is the whole request amount, the patient's co-payment included. The
  Grade column gives the percentage and a cap per visit: a payer-share figure needs a rule for the cap, and it
  changes every published total.

- Read answer files in any layout through the column mapper (today the export layout only).
- Flag "this month against usual" spikes per payer and service for contracting.
- Scheduled drops (SFTP) of payer answers and statements.

## Prior-auth prediction

- An approvals-desk panel inside the hospital system on `/v1/score`.
- Diagnosis and service consistency, and the payer's required documents, in the explanations.
- Deemed approval (art. 90-6): needs PA request timestamps (DATA_REQUESTS item 12).
- A policy-limits national pack, once policy data exists.
- Re-measure the repeat rules (AD-REPEAT-SAME-DAY, CV-REPEAT-14D) once files carry patient ids.
- Measure rules on each tenant's own answered history (today one history file serves every tenant).
- Re-run `make mine-rules` (docs/reports/rule_mining.md shows rule states that changed); update sections A and
  C of docs/reports/rule_coverage.md (two national rules missing; the member history is now stored as HMACs).
- Align `CostConfig`'s default `min_precision_yellow` (0.6) with `ml/configs/costs.yaml` (0.7).

## Claim Check and codes

- Scrub all unbilled drafts at once (today one claim at a time).
- Import NPHIES Claim and prior-authorization responses.
- Retrain the risk model on a client's answered claims, with a readiness gate per head, before any number is
  shown.
- Underpayment detection: the patient share is kept per item when the sheet has it (`details`); compare
  what the payer paid with the contract price less that share.
- Unbundling (a component billed beside its comprehensive SBS code on one encounter): needs CHI's bundling
  rules in a loadable form; no rule is written from memory.
- ICD-10-AM edits before sending: sex and age conflicts, dagger and asterisk pairs, an external cause with an
  injury code, an external cause as the principal diagnosis. The catalogue holds code, description and parent
  only (DATA_REQUESTS item 9 brings the licensed list).
- Medicines before sending: the indication against the claim's diagnoses, dose x days against the quantity,
  the same active ingredient twice. They need the SFDA product list (DECISIONS, open questions).
- Dental: which procedures need an X-ray comes only from the contract's `required_documents`.
- A whole-item BE-1-5 variant in the synthetic world.
- SBS age and sex edits (not public) and drug codes (SFDA, GTIN).
- Review of the SBS labelled sets by a certified coder.

## Documentation and coding

- One dictation takes 90 to 135 s on a laptop CPU with the local model (measured 2026-11-13), most of it the
  language model writing the form; the speech step took 8 to 20 s for a 12 to 15 s recording. A GPU, or a
  smaller form model that passes `ml/evaluate_dictation.py`, before a doctor waits for it live.
- Record 20 or more real clinic dictations (several voices, mixed speech, with drugs and doses) and their
  exact words, to measure the speech step: today's evidence is three short recordings of one voice.
- Suggest a drug's English name for one said in Arabic letters, from the SFDA list once it is loaded (never a
  replacement).
- The form may add what the dictation did not say (a patient's sex from Arabic grammar) and list a treatment
  already tried as a procedure to code; the verifier checks numbers and doses, not these.

- A coder and CDI mode on existing notes: gaps, a query to the physician, codes to confirm.
- A Gulf Arabic and English speech test set before any dictation claim; 50 or more real dictations with
  coder-written forms (DATA_REQUESTS item 8).
- Load the licensed ICD-10-AM list (DATA_REQUESTS item 9).

## Platform, security and Control

- Control pages for organizations, subscriptions and keys (step 2.3b); per-key usage in the heartbeat;
  reporter mode supports SQLite only.
- Postgres row-level security for tenant isolation.
- Privacy: retention-based clinical erasure (claims and documents after N months), model unlearning,
  third-party erasure integrations; older unlinked prediction scores are a coverage gap.
- A content-security policy for the web pages (PayPal and the microphone need a tested list).
- The six acceptance checks before real customer data: cross-tenant keys, the Recovery flow, prediction
  failures, a restore drill, monitoring, a release security review.
- Technical proof of source authenticity for reseller input.
- A signed licence for a dedicated copy.
- Remove unused code: settings `llm_enabled`, `llm_base_url`, `advise_timeout_ms`, `alert_webhook_url`,
  `redis_url`; the API key cache in `src/rcm/platform/identity.py` (lookups are live) (MASTER_PLAN step 1.5).
- A deployment that rejects every snapshot (a rotated signing key, a wrong RCM_CONTROL_PUBLIC_KEY) still counts as
  pulled in Control, so no alert fires. Report the last pull outcome in the heartbeat and alert on rejections.
- The demo's API holds the reporter's agent key to pull demo keys; give pulls their own pull-only key.
- Control's service deploy moves to its next step only when the page or the action list is read; let Control's
  maintenance worker drive provision, routes and deploy so a closed page never stalls a deploy.
- The APIs behind the gateway ignore X-Forwarded-Prefix: set FastAPI's root_path from it so OpenAPI paths are
  right under /prior-auth/, /claims/, /documentation/.
- The gateway's files come from the clone's current checkout at provision time; take them from the release tag.

## Web

- Separate Recovery and Prediction builds, a partner portal and a Recovery-themed UI; owner screens that still
  describe the whole suite.
- The UX pass for the prior-authorization screens.

## Operations

- Scheduled encrypted backups for the suite stacks (check S3 scope: models share the prefix) and an off-host
  replica; Control's schedule is observed once only.
- Automated restore reconciliation and quarantine release; a rehearsed full recovery; RTO and RPO.
- The subscriber disk is close to full: larger disk, swap and per-container limits (MASTER_PLAN "Hosting").
- A webhook receiver for Control alerts and an independent uptime monitor.
- Make targets for Control and the reporters; set `RCM_MONITORED_RELEASE` on each product release.
- Record the operator's two-step enrollment in Control.
- Check where Control's checkout lives on the host: `make server-deploy` rsyncs with `--delete`.
- Enforce deploying from a clean worktree; pin the llama.cpp image tag.
- Reconcile the Makefile's public-link targets (Tailscale Funnel) with the Cloudflare Tunnel hostnames.
- `make backup REMOTE=` (`scripts/backup_to_github.sh`) adds everything and pushes `main`: remove or fix it.
- CI runs no mypy and no Compose config check.
- Fix stale comments: `docker/iam/README.md` (the role is applied). Delete `docker/demo/` and `docker/ec2/`
  (retired stacks) with their volumes after 2026-11-18: `docker/demo/deploy.sh` still writes a Gemini provider
  line, which the settings now refuse.
- The product template starts no reminder worker; review the outer proxy's logging of doctor-link URLs.
- Booking: a live USD 1 PayPal test from outside Egypt; Paymob live is untested.
- Kingdom hosting and a DPA before the first validation month (D19); trademark check at SAIP before launch.
- With the first customer: the validation month, shadowing two denial specialists on 50 real denials, the
  reviewer gate on 200 labelled lines, and the data in [DATA_REQUESTS.md](DATA_REQUESTS.md).
- The demo's nightly reset rebuilds the synthetic world but fails to post its two sample files (401 on
  /v1/batches): ml/reset_demo.py signs a token for a principal "demo-reset" that has no user account. Seen on
  the old demo server and on the main server (2026-11-11). Give the reset a real operator account in the demo
  tenant, or a service principal the API accepts, with a test.
- Remove what the retired stacks left: the `rcm.booking` package and its routes, `docker/set_env.py`, the
  `local-booking-google` target, `docker/ec2/` and `docker/demo/` (after their volumes go on 2026-11-18).

