# Denial Recovery

Denial Recovery sorts every denied claim line the way a denial specialist would, asks for one named paper
where evidence is missing, reads that paper, and prepares the reply. A person approves everything. Teriaq
never sends to NPHIES itself: it prepares the messages and papers for the hospital's own integration or
portal.

Code: `src/rcm/recovery_agent/` (engine), `src/rcm/products/recovery/` (HTTP), `src/rcm/world/` (synthetic
world and knowledge base), `web/src/app/components/claims/` (screens). Words are defined in
[DOMAIN.md](../DOMAIN.md). It runs alone (profile `recovery`) or inside `suite`.

## Flow

1. Intake: the denials file (any layout, through the column mapper) or NPHIES messages; approvals and coverage
   are optional and asked for only when a line needs them.
2. Triage: every denied item gets a finding from the Investigator, then a bucket, pathway, owner, queue,
   deadline and priority.
3. One paper: for lines that need evidence, the router names one paper; the person uploads, pastes or drops
   it.
4. The gate reads the paper: enough means a justification and an NPHIES Communication; not enough means a
   question to the treating doctor.
5. A package (the reply for the claim's lines) is drafted, verified, checked for readiness and approved by the
   right desk; then recorded as sent and followed up until the payer answers.

## Intake

- `POST /v1/claims/upload?kind=claims|approvals|coverage|nphies|responses` with a mapping preview
  (`/v1/claims/upload/preview`) and saved layouts per organization (`upload_profiles`). See
  [claims.md](claims.md) for columns.
- NPHIES JSON (single, Bundle or NDJSON): claim responses, information requests, prior-auth responses with their
  requests, and payment reconciliations; Patient resources are never read, OperationOutcome is skipped
  (`src/rcm/adapters/nphies.py`; [claims.md](claims.md)).
- A late-submission denial (AD-2-5) on a claim with no submission date in the sheet, or with one before the
  service date, goes to a person: the agent never states when a claim was filed from a stand-in date.
- The work list of a large file is kept for 20 times what it took to build (at most 10 minutes) while nothing
  changed; any change to claims, answers, papers or packages rebuilds it at once (measured 2026-11-12: 5,200
  denied lines build in about 12 s on SQLite).
- The payer's code is taken when given; otherwise ordered English and Arabic rules read the remark
  (`intake.REMARK_RULES`). No match means no code, and the action is to ask the payer for the reason (art.
  98).

## Triage

`src/rcm/recovery_agent/triage.py`. The Investigator's finding decides; `classify` only names the bucket,
pathway and paper, so the list and the package always agree.

| Finding | Bucket |
|---|---|
| Appeal | ready, or review when it carries a review or emergency-care task |
| Correction (`ACTION_CORRECT`) | review (work for a qualified reviewer) |
| Not recoverable | close |
| Near-date approval candidate | review (a person confirms the link) |
| Ask for the reason | ready, or document when the payer's words name a paper |
| Missing knowledge | document: the approval notice (BE-1-4, BE-1-5, AD-2-6), else the contract (dispute) |

- An emergency visit with a CV or MN denial is never closed automatically; it goes to review.
- Pathways: re_adjudication, cancel_reissue, information_submission, dispute, settlement, ask_reason,
  fix_resend, patient_collection, none. On a claim with paid items a corrected route becomes re_adjudication.
- Owners (where the denial started): registration, approvals, coding, documentation, billing, coverage,
  integration (numeric NPHIES errors), payer (no code), other.
- Queues: the physician queue holds MN and SE lines in ready, document or review (corrections excluded) and
  lines with an emergency-care task; everything else is the specialist's. Labels: "Administrative and
  technical" and "Clinical".
- Views: specialist ready, document, writeoff, patient, review, done; physician ready, document, review,
  escalation, done. Clinical lines due within 3 days join the escalation bar.
- Deadlines (`deadlines.py`): the payer setting `resubmission_window_days`, then a contract clause on
  resubmission, then a provisional 15-day default marked "estimated" (see art. 90-13 in DOMAIN.md). The start
  is `received_on`, else the decision date. A line waiting on a sent package has no deadline.
- Priority (`priority.py`): expected = amount at stake times chance. The chance has a stated basis: measured
  (Wilson lower bound once a payer and code have at least 10 answered appeals), else agent (playbook
  confidence), else prior (expert tiers). score = expected times urgency (1 with 15 days left, rising to 2;
  0.1 once lapsed; 0 while waiting on the payer). The default order puts lapsed lines after every line in
  time.
- The triage is cached per tenant, branches, day and data revision (15 s, 32 entries).
- The server still has the small-lines batch (`SMALL_SAR` 150, `POST /v1/recovery/batch/{prepare,approve}`);
  the screens do not offer it.

## The one paper

`router.request_for` picks one paper per line: the paper the payer's words name wins, then the code, then for
MN the service kind (SBS chapter or name) and the encounter class (AMB, EMER, IMP).

| Denial | Paper |
|---|---|
| SE-1-x | the matching element (SE-1-6: the result of the service: radiology report, ECG or lab) |
| BE-1-2 | proof the service was done |
| BE-1-4, BE-1-5, AD-2-6 without an approval on file | the prior-authorization response |
| CV-4-3 | the prescription (checked by `pharmacy.check`) |
| CV-3-2, CV-4-8 | a note showing what changed since last time |
| CV-1-5 / CV-1-9 | the ER triage record / this visit's note |
| MN inpatient / procedure / emergency | discharge summary / operative report / ER note with indication |
| MN dental (SBS chapter 6) | dental chart with tooth and finding |
| MN reserve antibiotic | proof of infection (checked before the inpatient branch) |
| MN clinic visit or scan | visit note with indication (and exam or vitals for scans) |
| Denied bed days | daily notes of the denied days only, ICU days needing ICU care (`days.py`) |

- `extract.py` reads PDF text layers, .docx and text (UTF-8, UTF-16, cp1256), at most 15 MB and 60 pages; PDF
  text is NFKC-normalized and wrapped lines are rejoined.
- `ocr.py` reads images and text-less PDFs with Tesseract `ara+eng` (300 dpi, at most 10 pages) and refuses a
  scan below mean confidence 75. Without the engine it says "not available on this server"; `RCM_OCR=off`
  disables it. A scan reading carries `scan`, so the reviewer compares quotes with the image.

## The sufficiency gate

`src/rcm/recovery_agent/sufficiency.py`, rules first and verbatim.

- Each criterion group the router asked for must be evidenced in the text, in English or Arabic. Negation is
  checked over six words back ("but" resets it; "with or without contrast" is not a negation).
- MN needs a statement of need naming this service, with a reason in that sentence or up to two before;
  another service's name is removed first.
- The API path passes no model, and a synthetic tenant never sends a paper to one. Where a model is used its
  quote is kept only word for word.
- Not enough: a CDI query (English and Arabic) to the treating doctor: what the paper records, what it does
  not say, and a request for a dated addendum marked as such, or "not assessed" (then nothing is sent).
- Enough: a four-part justification (the reference with the code's meaning; verbatim quotes with paper and
  section; the payer's note and CHI 90-13 where present; the ask with the amount). Tokens found in neither
  claim nor paper are listed as `unsupported`.
- The Communication: status completed, reasonCode `re-adjudication`, about the Claim, the justification as
  text and the paper as attachment; `basedOn` the CommunicationRequest when the payer asked. The item number
  goes in the text (the ClaimItemSequence extension is not in the IG).
- An approval notice with a number becomes a correction: cancel (WI) and resend with `preAuthRef` when nothing
  was paid, otherwise a re-adjudication Communication with no cancel.
- For a real tenant the paper text is kept as an encrypted `ClaimDocument` (`DOC-<claim>-U<n>`) with a
  `recovery_resolutions` row, and the original file encrypted under `<data_dir>/papers/` for the portal PDF. A
  sandbox keeps nothing.

## The Investigator

`src/rcm/recovery_agent/playbooks.py` turns each denied item into a finding (action, route, assertions with
evidence, corrections, confidence, tasks).

- Order of proof: contract or payer settings, then the CHI regulation, then the payer's own practice (only
  when it paid at least once and payments are at least 80% of its decisions on that service).
- Corrections: numeric NPHIES error codes become `fix_resend`; AD-1-1 to AD-1-4, SE-1-7 and CV-1-3 become a
  coder correction.
- Never cancel a claim with a paid item: `_no_cancel` reroutes a correction to a re-adjudication
  Communication; `verify.py` blocks any corrected route on such a claim; the action sheet says "do not
  cancel".
- Playbooks: BE-1-4 (approvals, near-date candidates, emergencies), BE-1-5 (quantity), AD-2-6 (validity),
  BE-1-3 (price: contract, else the payer's payment history), AD-2-5 (filing), CV-2-1 and AD-2-3
  (eligibility), CV-1-4 (coverage), AD-2-4 (duplicate), CV-1-9 (14-day follow-up), CV-1-8 (patient
  collection), CV-1-1 (not recoverable), BE-1-2, CV-1-5, CV-3-2, CV-4-8 (by paper), SE (document on file, else
  a clinician task), MN (`reader.justifications`, or an uploaded sufficient paper). Anything else goes to
  human review.
- MN floor (`MN_FLOOR`, setting `mn_floor`, 100 SAR): a cheap MN line with nothing on file, or a CV-3-2 or
  CV-4-8 line with no paper, is written off rather than sent to a doctor.
- Confidences (`CONFIDENCE`) are expert priors until real outcomes exist.

## Toolbox and evidence

`tools.py` gives tenant-scoped reads that return `Evidence` with stable ids, trace every call and return None
rather than guess: case, approvals (near-date window 2 days, a person confirms via `approval_links`), contract
price and clauses, payer settings, resubmission windows, policy, claim history, paid items, item evidence,
service statistics, documents, resolutions, regulation sections, denial patterns. Evidence ids look like
`pa:<ref>/<svc>`, `clause:<contract>#<ref>`, `price:<contract>/<svc>@<date>`, `doc:<ref>#<section>`,
`reg:<source>#<ref>` (`src/rcm/world/evidence.py`).

## Letters, verifier and readiness

- `drafting.py` writes English and Arabic letters only from evidence values, with [n] markers and an evidence
  list; the Arabic letter uses the payer's Arabic name. A reason read from the payer's words is quoted, not
  given as their code. `sheet.py` adds the NPHIES action sheet per route.
- `verify.py`: every appeal needs at least one known assertion (`mechanisms.ASSERTIONS`) backed by evidence
  ids the tools returned, else human review. A letter line with a number, date, code or reference not in the
  case or evidence is removed and a review task added. Edited letters are re-checked (`verify.supported`).
- `readiness.py`: one gate before approve or sent. Blockers: stale reply (workflow version or source data
  changed), no sending action, duplicate actions, unresolved verification, missing route, unsupported
  assertion, missing letter. Each correction needs a recorded check (source reference, change, confirmed).

## Packages, desks and approval

- `RecoveryService` (`service.py`): draft, approved, sent, plus rejected and superseded. A new prepare
  supersedes an older draft, and is refused while an approved reply waits or a sent round is unanswered.
  Approve needs a sending action and passes readiness; "sent" needs approved and a date not in the future.
- People work by line: a reply covers the claim's lines; "Denied lines" ends at prepare and approve, and
  "Follow-up" lists later stages (to approve, to send, waiting, answered, closed) by next due date.
- Desks: the physician desk owns packages that appeal MN or SE or carry an emergency-care task; the specialist
  desk (approver) owns the rest (see [ARCHITECTURE.md](../ARCHITECTURE.md), "Recovery desks"). Four eyes is
  optional per organization.
- Line decisions: `POST /v1/recovery/lines/{writeoff|patient|reopen|valid}`; a write-off or patient decision
  on a review line needs a reason; `valid` is the physician confirming a clinical denial.
- The payer's answer becomes the next round (`record_response`), checked against items, amounts and dates.
- Negotiation (`agent.py`): paid ends it; a reason re-investigates; an information request sends what is new;
  a refused complete appeal escalates (resubmission, contract dispute, CHI settlement) when confidence is at
  least 0.6 and the amount is worth it, or the same payer and reason add up to at least 1,000 SAR.

## The claims physician's desk

- Doctor links (`links.py`, `desk.py`): the physician asks; a token and 6-digit PIN are stored as HMACs; 72
  hours, 5 tries, one answer; public `/v1/ask/{token}` and the page `/ask/:token`. Choices are balanced
  (present, absent, not assessed, other). The late entry is built only from the doctor's words and counts only
  after the physician confirms it is in the medical record (`emr_confirmed`). Links are sent by hand.
- Round sheets (`rounds.py`): one A4 per doctor with a QR code per question and tick boxes; OpenCV reads the
  photo; the physician confirms each answer and types any handwriting.
- Criteria cards (`cards.py`): 30 library drafts with no sources. A card is used only after a named clinician
  approves and activates it. Choice order: the organization's card, the library's, then the generic triangle.
  Payer conditions can be added with their source.
- Clinical reviewer (`reviewer.py`): rules crosswalk each criterion (met, not met, not found) and the verdict
  is by rule (appeal ready, ask doctor, valid denial). No model reviews clinical necessity: the design wanted a
  strong hosted model, and the project runs none (owner decision 2026-11-13); a small local model never reviews.
  `TriageService.shadow_review` stays for a reviewer model that runs here, given to the service. Organization
  mode: shadow or supervised with labels.
- Specialty paths: stay days argued day by day (`days.py`); pharmacy arithmetic (dose times frequency times
  days, `pharmacy.py`; SFDA "not checked"); dental chart (tooth and finding); ICU days.

## Team tools

| Tool | Code | What it does |
|---|---|---|
| Bulk papers | `bulk.py` | Up to 200 papers or a zip, matched by claim number, else MRN and date |
| Requests | `needs.py` | At most three packets: approvals sheet, denied codes' prices, records list |
| Chat and style | `chat.py`, `style.py` | Changes as re-verified proposals; the style guide |
| Settlement | `settlement.py` | Joint committee outcomes per line; a dossier approved by an approver |
| Benefits | `benefits.py` | Tables of benefits, asked when coverage denials reach 5,000 SAR |
| Reports | `desk.py` | Scorecard, prevention report, executive page |
| Portal PDF | `pdfout.py` | Cover with justification and quotes, then the paper (`attachment_mb`) |
| Backtest | `backtest.py` | A closed month run blind in memory; reports "actionable" only |

## Outcomes and money

Payer answers come back in bulk (upload kind `responses`) and become the next round for sent claims
(`outcomes.py`). Money states are prepared, submitted, recovered (accepted by the payer, not cash),
written_off, patient_collection and lapsed, and are never added together.

The money at stake on a line is what was claimed from the payer less what it approved, never less than zero
(`intake.denied_items`). What was claimed is not the list price: the column mapper reduces a sheet's gross
amount, discount, patient share, net amount, payer share and rejected amount to that amount and keeps the
parts on the item (`src/rcm/claims/money.py`; [claims.md](claims.md), "Loading claims"). A NPHIES answer is
stored on the same basis: `benefit` (what the payer pays) for an item claimed without the patient's share,
else `eligible`. This amount is the one the work list orders by and the one a letter states as denied.

## Language models

- Reader and writer are the one local model (`RCM_RECOVERY_LLM`: auto follows `RCM_LLM_PROVIDER`; `none` means
  rules only, `factory.py`). There is no external provider.
- The API prepares with the rules (`PlaybookAgent`) at once. `refine` runs the hybrid agent (`llm_agent.py`:
  verbatim quotes, remark reading, polishing that keeps every token) in the background and replaces only an
  untouched, unreviewed draft.
- The rules come first because they recover more than appealing everything on the synthetic test split with no
  invented statement (docs/reports/agent_evaluation.md).

## Synthetic world and test bench

- The claims world (`src/rcm/world/`): contracts, settings, members, approvals, claims, decisions and
  documents built from real payer names, services and prices of the export, with 22 mechanisms, 6 routes and
  14 assertions. Written only to a sandbox tenant (contracts `SYN-...`). The answer key and document facts
  stay in `data/world/<id>/`, never in the database; `checks.check_world` must return no problem.
- Build: `make world [WORLD_ARGS=...]` (`ml/build_world.py`; `--hard` for shorthand records and approvals off
  file, `--post-billing` for an uncalibrated after-billing mix).
- Evaluation: `python ml/evaluate_agent.py [--agents playbook,appeal-all,no-action,hybrid]` with a simulated
  payer and staff. The gate fails on any invented statement or unsupported letter token, or on recovering no
  more than the baseline. The gate compares with the baseline, not with the previous version: regenerate
  docs/reports/agent_evaluation.md with every agent change and read the per-mechanism table (2026-11-12: a
  false duplicate goes to a person's review, so the evaluation, whose staff completes no review, recovers
  none of them).
- Bench (`evaluation/bench.py`): 40 designed cases and 32 sample papers with expected answers. `python -m
  rcm.recovery_agent.evaluation.bench --tenant sandbox --write [--report ...] [--export ...]`; run nightly by
  `ml/reset_demo.py` and in CI by `tests/unit/recovery_agent/test_bench.py`. The bench measures behaviour, not
  real-world accuracy.
- `python -m rcm.recovery_agent.reencrypt --tenant T [--apply]` re-encrypts older reply evidence.

## Routes and screens

- Triage: `GET /v1/recovery/triage` (bucket, payer, owner, q, queue, view, sort, site), `/triage.xlsx`; `POST
  /v1/recovery/claims/{ref}/items/{seq}/evaluate` (file, text or doc_ref); `.../paper`, `.../paper.pdf`,
  `.../approval`.
- Packages: `POST /v1/recovery/claims/{ref}/prepare`; `GET /v1/recovery/packages/{id}` and
  `/approve|reject|sent`; `POST /v1/recovery/claims/{ref}/responses`; `GET /v1/recovery/followup`.
- Desk and tools: `/needs*`, `/settlement*`, `/benefits`, `/eligibility-card`, `/backtest`, `/executive`,
  `/scorecard`, `/prevention`, `/queries.xlsx`, `/cards*`, `/style*`, `/chat*`, `/papers/bulk`, `/rounds*`,
  `/links*`, `/clinicians`; `/v1/me/payers`, `/v1/me/departments`; owner `/v1/owner/tenants/{id}/pilot`.
- Bench (platform admin, synthetic only): `GET /v1/recovery/bench`, `/bench/papers/{key}`.
- Web: `/recovery` (TriagePanel and TriageDrawer with the physician desk), `/recovery/queue` (Follow-up),
  `/recovery/report`, `/recovery/settings/{cards,style,team,privacy}`.

## Change plan index

Code comments cite these item numbers. The owner's decisions on them are in [DECISIONS.md](../DECISIONS.md),
open work in [BACKLOG.md](../BACKLOG.md).

| C | Item | State |
|---|---|---|
| C1 | Post-billing denial mix in the synthetic world | Partly: not calibrated on a real sheet |
| C2 | Column mapper for any rejection sheet, EN/AR headers, saved layouts | Partly: rules only, no model |
| C3 | Free-text payer remark turned into an official code | Partly: model only in background refine |
| C4 | Work boxes and payer desks ("my payers") | Replaced by C22 |
| C5 | Small lines worked and approved in batch | Built on the server; removed from screens |
| C6 | Requests to departments (approvals, eligibility, prices, benefits) | Built as C39, C20 and the card |
| C7 | Approval finder within 2 days, confirmed by a person | Built |
| C8 | Claims physician role; clinical appeals on the physician's desk | Built |
| C9 | Treating doctor answers from a link and PIN, no login | Built; sending by SMS or WhatsApp not built |
| C10 | A folder or zip of papers matched to denied lines | Built |
| C11 | Output per organization: portal copy plus merged PDF, or FHIR | Built |
| C12 | Measures: small lines, time to package, doctors within 48 h | Partly: only in the Recovery report |
| C13 | Multi-client workspace for RCM companies | Not built (see C56) |
| C14 | Priority by expected money; measured chances replace priors | Built |
| C15 | Write-off basket approved by the manager; emergencies never auto | Built |
| C16 | CV-1-8 to patient accounts, not appealed | Built |
| C17 | Playbooks for BE-1-2, CV-3-2, CV-4-8, CV-1-5, CV-1-1, AD-2-5, BE-1-3 | Built |
| C18 | MN floor: a cheap MN line never goes to a doctor | Built |
| C19 | Payer style profiles for the justification | Partly: no per-payer forms or won-appeal learning |
| C20 | Table of benefits asked above a money threshold | Built |
| C21 | Manager measures: SAR per staff hour, overturn per payer and style | Partly: no overturn rates |
| C22 | Two queues; request sheets for other departments | Built |
| C23 | Full vs partial denial; never cancel a claim with a paid item | Built |
| C24 | Settlement file per payer: joint committee, approval, dossier | Built (no separate finance role) |
| C25 | Pharmacy path: days supply, sig arithmetic, reserve antibiotics, SFDA | Partly: no SFDA or packs |
| C26 | Dental path: tooth and finding from the chart or X-ray | Partly: missing tooth not flagged to coder |
| C27 | Inpatient days argued day by day (ward and ICU) | Built |
| C28 | Patient-data scrubber before any model; strong hosted model only | Partly: model not chosen |
| C29 | Fields the mapper must find (approved amount, dates, tooth, supply) | Built |
| C30 | Measures: net recovered per round; zero cancels of paid claims | Partly: no per-round report |
| C31 | Criteria card library, versioned, clinician-approved, sourced | Partly: 30 unsourced drafts |
| C32 | Card choice: organization's, library's, generic triangle | Built |
| C33 | Crosswalk evaluator: verbatim findings, verdict by rule | Built (model off) |
| C34 | Physician split screen: checklist and paper with quotes marked | Built |
| C35 | Doctor's question: one per missing criterion, balanced choices | Built |
| C36 | Payer-specific criteria on a card, with source | Built |
| C37 | Criteria for clinics, imaging and labs, pharmacy, dental, inpatient | Partly: no SFDA match |
| C38 | Reviewer measured on 200 real labelled lines before trusted | Partly: no real labelled set |
| C39 | At most three request packets | Built |
| C40 | MRN and visit number kept encrypted; never names or national ids | Built |
| C41 | Physician workbench: lanes, escalation bar, medical director's report | Built |
| C42 | Printed round sheet with a QR code per question, read from a photo | Built |
| C43 | Treating doctor's phone card: one question, late entry | Built |
| C44 | Doctors' directory filled by the first link | Built |
| C45 | Measures: drop-zone auto-link share, doctor turnaround, review time | Partly: no drop-zone share |
| C46 | Closed-month backtest, blind, "actionable" only | Built |
| C47 | Pilot scorecard per category with baseline and staff time | Built |
| C48 | Payer answers in bulk, matched to what was sent | Built |
| C49 | Validation-month workspace: payers, dates, baseline, purge | Built |
| C50 | Prevention report by team; by doctor for physicians and admins | Built |
| C51 | Supervised reviewer in a pilot; physician verdicts kept as labels | Built |
| C52 | Two-page monthly executive report | Partly: no medical director page |
| C53 | Money states never mixed | Built |
| C54 | Patterns turned into action: bulk dispute or prevention rule | Partly: no prevention-rule candidate |
| C55 | Price-book plan shapes: base plus success fee, flat, per line | Not built |
| C56 | RCM partner workspace over client tenants | Not built |
| C57 | Business measures in the owner console | Not built |
