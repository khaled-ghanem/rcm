# Audit and fix report, 2026-11-12 and 13

An audit of the whole repository against a technical and a Saudi revenue-cycle checklist, followed by a trial
run of every service the way an outside RCM company would use a demo key: its own files, not our template.
Everything below was checked against the code or measured; nothing is quoted from memory. Line numbers are of
the working tree after the fixes.

## 1. Summary

**The brief did not describe this repository.** It expected five services on five ports under `services/`,
`shared/` and `frontend/`, a Pipecat streaming voice pipeline, a `shared/coding_tree/` with level-by-level
model traversal, six specialty pathways and `scripts/evaluate_coding_quality.py`. None of these exist, and
most contradict decisions in MASTER_PLAN.md and DECISIONS.md (one image and profiles; no model inside a
request; codes come from the catalogues and a doctor ticks them; criteria cards stay drafts until a named
clinician approves). They were not built. Section 6 lists each one with the reason.

**What works, verified.** The service split (5 import contracts kept, 29 profile tests), tenant scoping, one
error envelope with a catch-all (`src/rcm/api/app.py:295-308`), `/healthz` and `/readyz` with compose health
checks, the hard and soft triage of denials, the NPHIES pathway per line, the never-cancel-a-paid-claim rule,
verbatim evidence with a verifier, and a release gate that still reports zero invented statements. No route
answered 500 in the trial run except one I introduced and fixed in the same hour.

**What was wrong.** Fourteen defects, all fixed with tests. The serious ones were about money and about real
files:

1. Denied money was measured against the list price. A fully paid line looked partly denied.
2. A hospital's real sheet did not load: a title row, a total row, merged cells, a cover sheet or an Arabic
   Windows CSV each refused the whole file.
3. Loading a sheet twice was refused, and "replace" deleted the claim's answers and uploaded papers.
4. Insights and the Auditor accepted one hospital's export layout only.
5. A late-submission denial was appealed with "submitted 0 days after the service" when the sheet had no
   submission date at all.
6. The committed agent evaluation said 100% recovery; the code recovers 93.6%.

**What is still open** is in section 5. The three that matter before a paying customer: dictation takes 90 to
135 s per recording on CPU; drug, bundling and ICD edit rules have no loadable source; the branch is `main`
with nothing committed.

## 2. Revenue-cycle and NPHIES findings

| # | Finding | Where | State |
|---|---|---|---|
| R1 | The mapper took "Gross Amount" as the claimed amount and had no field for discount, patient share, net or rejected amount. `at_stake = amount - approved` then included both, and the figure is the one a letter states as denied (`drafting.py:148`) | `claims/mapping.py`, `recovery_agent/intake.py:100` | Fixed: `claims/money.py` |
| R2 | An "approved" line paid below a gross amount became a partial approval, so paid lines entered the work list | `claims/mapping.py` `outcome` | Fixed when the sheet carries the split or a rejected amount; the bare case is an open decision |
| R3 | A NPHIES answer stored `eligible` (patient share included) against an amount that may exclude it | `adapters/nphies.py:240` | Fixed: `benefit` when the item's amount is payer only |
| R4 | The tooth pattern accepted numbers that name no tooth (56 to 58, 66 to 68, 76 to 78, 86 to 88) | `recovery_agent/sufficiency.py:110` | Fixed |
| R5 | Claim Check read `tooth` and `surface` from the sheet and checked nothing | `claims/context.py:176`, `claims/scrubber.py:22` | Fixed: `codes/dental.py` |
| R6 | A status of pending, under process or submitted with approved 0 became a denial, and the agent drafted a request for the reason | `claims/mapping.py` `PENDING` | Fixed |
| R7 | AD-2-5 was appealed as "submitted in time" from a submission date that was only the service date standing in, or from one before the service | `recovery_agent/playbooks.py:432` | Fixed: column `claims.submission_known`, alembic 0034 |
| R8 | "Please attach x-ray" did not name a paper (the pattern needed "x-ray report") | `recovery_agent/router.py:142` | Fixed |
| R9 | A letter quoted the same sentence twice when it answered two criteria | `recovery_agent/drafting.py:271` | Fixed |
| R10 | "Lumbar disc prolapse" was offered S33.0 (traumatic rupture, an injury) instead of M51.2 | `codes/icd.py` | Fixed |
| R11 | `docs/reports/agent_evaluation.md` dated 2026-10-27 recorded 115,614 SAR recovered (100%); 20 agent commits later the code recovers 108,188 (93.6%), hard world 96.5% to 90.5% | `docs/reports/` | Report regenerated; cause below |

R11 in detail. The gate still passes because it compares with the appeal-everything baseline, not with the
previous version. The whole drop is one mechanism: a false duplicate (AD-2-4 with the other claim on another
date) went from 18 of 18 won to 0, because the duplicate playbook now sends it to a person's review
(`playbooks.py:543`) and the evaluation's simulated staff completes no review. That is a safety choice, not a
bug, but it was never recorded against the invariant "no less money recovered than the version it replaces".
It is now an open question in DECISIONS.md.

Checked and found right, with nothing to change:

- Hard denials close without a letter and from evidence, not from the code alone: limit exhausted to patient
  accounts (`playbooks.py:150`), out of network (`:124`), late filing against the contract and the regulation
  (`:432`), eligibility against the policy dates (`:477`), exclusions against the contract clause (`:492`). An
  emergency visit is never written off by a rule (`triage.py:284`).
- The pathway per line: re-adjudication Communication, cancel and new claim, information submission, dispute,
  settlement, ask the reason, fix and resend (`triage.py:108`, `sheet.py:88`). A claim with a paid item is
  never cancelled (`sheet.py:100`, `triage.py:210`).
- Denied lines of one claim go in one package: in the trial a claim with two denied lines produced one
  package with two actions.
- A short-paid line (500 claimed, 300 approved) is at stake for 200 and enters the work list with its reason;
  a price reason (BE-1-3) is compared with the contract price, not appealed as medical.
- No code comes from a model's memory: suggestions come from the catalogues (`dictation/engine.py:150`), the
  reranker may only pick among candidates (`codes/matcher.py:324`), and an approved code is validated again
  (`dictation/service.py:280`, `:293`).

## 3. Technical findings

| # | Finding | Where | State |
|---|---|---|---|
| T1 | An empty amount cell became NaN and was stored as an amount, which poisons every sum | `claims/mapping.py` `apply`, `claims/ingest.py:191` | Fixed |
| T2 | The sheet reader took the first row of the first sheet as the header. A title row, a cover sheet, a total row or a blank row refused the file | `claims/ingest.py:134` `read_table` | Fixed |
| T3 | CSV was UTF-8 and comma only: an Arabic CSV from Excel on Windows (cp1256), UTF-16, semicolons or a title line failed | `claims/ingest.py` `_decode`, `_csv` | Fixed |
| T4 | Merged cells: a line with no claim number was refused; nothing carried the claim's header down | `claims/mapping.py` `_tidy` | Fixed |
| T5 | Amounts: "(500)", "500-", Persian digits, "S.R", "﷼" were not numbers; the canonical loader stripped commas only | `claims/mapping.py` `number` | Fixed |
| T6 | A claim already on file refused the whole upload; `replace=true` deleted its answers and papers | `claims/ingest.py` `_merge` | Fixed: merge by default |
| T7 | `IN (...)` with every claim number of the sheet: above SQLite's bind limit on a large file | `claims/ingest.py` `_chunks` | Fixed |
| T8 | A patient's history was read with one query per line, quadratic for a frequent patient | `recovery_agent/tools.py:338` | Fixed |
| T9 | The work list was rebuilt every 15 s: 12 s per page view at 5,200 denied lines | `recovery_agent/triage.py` | Fixed: kept 20 times its build time, 10 minutes at most, rebuilt at once on any change |
| T10 | Insights and the Auditor read one export layout; an outside sheet failed, Insights with "no payer answers" although it had them | `adapters/sheet.py`, `api/app.py` upload | Fixed |

Observed and left: `platform/accounts.py:124` logs a user name inside an error message (the bootstrap admin
only). The NPHIES import and the triage read claim by claim (backlog).

## 4. Web and API alignment

- The triage row and the web's `TriageLine` interface were compared field by field: `lapsed` and `work_kind`
  are sent and not declared (unused), `hours_left` is added at display time. Nothing breaks.
- New fields have labels in both languages: six mapper fields, the merged-upload message, the left-out
  message and the `layout_not_recognized` error. `ClaimInput` items carry `tooth` and `surface`.
- The brief's screens (a hamburger sidebar, KPI pills, a pipeline graph with specialty tabs, a coding tree
  visualizer) are not this product's design. MASTER_PLAN phase 4 puts a UX spec the owner approves before
  any rebuild, so none was built.

## 5. What is open, in order

1. **Nothing is committed and the branch is `main`.** The changes are in the working tree. They need a
   branch and a pull request; CI has not run on them.
2. **The demo server does not have these fixes** until it is deployed. The trial company would meet every
   defect in section 3 today. The deploy also runs migration 0034 (one column, default true).
3. **Dictation is slow.** 78, 93 and 135 s for three recordings' worth of text with the local model on a
   laptop CPU. The forms were faithful and the verifier raised no flag, but one form added the patient's sex
   from Arabic grammar and listed past physiotherapy as a procedure to code.
4. **Rules with no source were not written**: unbundling, drug to diagnosis, dose and duration, duplicate
   active ingredient, ICD sex and age edits, dagger and asterisk pairs, external cause sequencing. The ICD
   catalogue here is an unofficial seed with code, description and parent only; the SFDA list is not loaded
   (`recovery_agent/pharmacy.py:116`). Each is in BACKLOG.md with what it needs.
5. **Two decisions for the owner** (DECISIONS.md, open questions): the false-duplicate review against the
   recovery invariant; whether an "approved" line paid below the claimed amount with no reason is a partial
   approval (Recovery) or co-pay (Insights).
6. **Insights counts the patient's co-payment as denied** on a rejected line of the export layout
   (`outcomes/ingest.py:57`). Changing it changes every published total, so it was left for a decision.
7. **Not tested here**: audio transcription (text was used), OCR of scanned papers, the nightly demo reset,
   Postgres, and anything on the server.

Decided by the owner on 2026-11-13 (DECISIONS.md): the false-duplicate review stays and 93.6% is the accepted
figure; a line marked approved and paid below the claimed amount, with the gap not in a patient-share column,
is a short payment in Recovery and Insights alike (`tests/api/test_outcome_routes.py`: the same 320 SAR in
both). Points 1, 2 and 5 above are closed by that decision and the release that follows it.

## 6. What the brief asked for and was not built

| Asked | Why not |
|---|---|
| Five services on ports 8001 to 8005 | One image and profiles, a gateway by path (MASTER_PLAN, "Target architecture") |
| Pipecat streaming voice, interruption frames, provider switch | No such pipeline exists or is planned; dictation is a recording to a form (DECISIONS 2026-10-27) |
| Constrained tree traversal by a model over four code systems | Rejected 2026-10-29 ("a model guessing codes"); codes come from the catalogues by a matcher |
| Six specialty pathways with clinical thresholds | Cards are drafts until a named clinician approves (D17); no MCG or InterQual content; thresholds from memory would be invented |
| Async SQLAlchemy audit | The code is synchronous by design; sessions are scoped and closed |
| `scripts/evaluate_coding_quality.py`, "Zero Hallucination Rate == 100%" | Does not exist. The equivalent gate here is `ml/evaluate_agent.py`: 0 invented statements, 0 unsupported letter tokens, PASS on both worlds |

## 7. What changed

New: `src/rcm/claims/money.py`, `src/rcm/codes/dental.py`, `src/rcm/adapters/sheet.py`,
`alembic/versions/0034_claim_submission_known.py`, and tests `test_money.py`, `test_dental.py`,
`test_sheet_layout.py`.

| File | Before | After |
|---|---|---|
| `claims/mapping.py` | One amount; first row is the header; any blank claim number is an error | The money split reduced to the claimed amount; header found under a title; blank, total and credit rows left out and counted; lines under merged cells inherit their claim; pending statuses; fuller number parser |
| `claims/ingest.py` | UTF-8 comma CSV, first sheet; re-upload refused; NaN stored | Three encodings, any separator, best sheet; merge with `updated` and `unchanged`; chunked queries; NaN and inf refused; row numbers as the sheet shows them |
| `adapters/nphies.py` | `eligible` always | `benefit` for an item claimed without the patient's share |
| `recovery_agent/intake.py` | Denied money could be negative | Never below zero |
| `recovery_agent/playbooks.py`, `tools.py`, `db/world_models.py`, `db/session.py` | Filing appeal from a stand-in date | Review when the date is missing or before the service; `submission_known` |
| `recovery_agent/router.py`, `sufficiency.py`, `drafting.py`, `triage.py` | See R4, R8, R9, T9 | Fixed |
| `claims/context.py`, `scrubber.py`, `service.py`, `products/claims/api.py` | No dental check | Five charting checks, in both languages, on the sheet and the JSON API |
| `codes/icd.py` | Disc prolapse read as a traumatic rupture | Read as a disc displacement; injury codes rank lower unless the phrase says trauma |
| `api/app.py` | Batch upload stored any file | An outside sheet is rewritten in the export layout or refused with what is missing |
| `web/` | | Labels and messages for the above in English and Arabic |
| `docs/` | | claims.md, recovery.md, insights.md, DOMAIN.md, BACKLOG.md, DECISIONS.md, AGENTS.md, README.md; the agent evaluation regenerated |

Behaviour that changed for an existing user: re-uploading a sheet now merges instead of answering "already
loaded"; a file that is not a spreadsheet is refused at the batch upload (422) instead of failing later.

## 8. Verification

| Check | Result |
|---|---|
| `make lint` (ruff, import contracts) | Clean; 5 contracts kept |
| `make typecheck` | 0 errors in 312 files |
| `make test` | 1,734 passed, 3 skipped, on the final tree |
| `cd web && npm run lint`, `npm test` | Clean; 325 passed in 33 files |
| `ml/evaluate_agent.py`, both worlds | Identical to the unmodified code: 0 invented, PASS, 108,188 of 115,614 and 82,284 of 90,873 SAR |
| Trial run, trial tenant, operator role | Recovery: 26 read routes, upload, paper, package, approve, sent: no 500. Twelve messy file shapes: ten load, two are refused with a clear reason (.xls; one row per claim with no service) |
| Volume | 5,200 lines: upload 6.3 s, work list 11.9 s then 0.7 s, the same sheet again 4.0 s with 4,800 unchanged |
| Outside sheet in Insights | 3 lines: denied money 920 = 720 + 200, the paid line not a denial, no patient name kept |
| Dictation, local Qwen 2.5 7B | 3 texts: forms faithful, no flag; 78 to 135 s each |

The trial scripts were throwaway and are not in the repository; the cases worth keeping became tests.
