# The claim-recovery agent

Steps B-D of [claims_and_recovery_architecture.md](claims_and_recovery_architecture.md), built 2026-10-23. Code in
`src/rcm/recovery_agent/`; evaluation in `src/rcm/recovery_agent/evaluation/`; API in `src/rcm/api/recovery_routes.py`.
The world it is measured on: [claims_world.md](claims_world.md). Latest results: [reports/agent_evaluation.md](reports/agent_evaluation.md).

## The idea

Money comes back when the right argument, with the right proof, reaches the payer on the right route before the
deadline, and when nobody wastes effort on denials that were correct. So the agent is built **deterministic first**:

* tools read facts (approvals, contract prices and clauses, coverage, claim history, documents, regulations) and return
  them as evidence with stable ids;
* playbooks hold the RCM know-how per denial reason and decide from those facts;
* every statement sent is an assertion backed by evidence ids the tools returned; a verifier removes anything else;
* a language model is used only where the rules run out (free-text remarks, shorthand in records, letter tone), and its
  output is checked the same way. With no model, or when it fails, the agent still works.

A person approves every package before it goes to a payer.

## The pieces

| Module | What it does |
|---|---|
| `tools.py` | Tenant-scoped reads with evidence ids: `get_case`, `find_approvals`, `approval_used`, `contract_price`, `clauses`, `search_clauses`, `payer_setting`, `policy`, `claim_history`, `paid_items`, `service_stats`, `item_evidence`, document sections, `regulation`, `search_regulations`, `denial_patterns`. Missing knowledge returns None, never a guess. Every call is traced. |
| `intake.py` | Denied items, the amount at stake, the reason code (the payer's, or read from free text by ordered EN/AR rules). |
| `reader.py` | Reads records: a justification needs a sentence naming the service with a statement of need plus a clinical reason nearby; emergencies (CTAS 1-3); new conditions. Quotes are verbatim. |
| `playbooks.py` | One investigation per reason (BE-1-4 approvals and emergencies, BE-1-5 quantity, AD-2-6 validity, BE-1-3 price, AD-2-5 filing, CV-2-1/AD-2-3 coverage, CV-1-4 exclusions, AD-2-4 duplicates, CV-1-9 follow-ups, SE documents, MN necessity) ending in a `Finding`: action, route, assertions, evidence, attachments, corrections, confidence, tasks. |
| `agent.py` | `PlaybookAgent`: round 1 investigates; later rounds negotiate (below). |
| `drafting.py` | The letter in English and Arabic: template sentences filled only from evidence values, each with [n] markers and the evidence list. |
| `verify.py` | Every appeal assertion backed by evidence the tools read; every number, date, code and reference in the letters found in the case or the evidence; anything else is removed and flagged for the reviewer. |
| `llm_assist.py`, `llm_agent.py` | `HybridAgent`: a cheap model reads shorthand and free text when the rules find nothing; a strong model polishes letters. Quotes must be verbatim and name the service; a polished letter must keep every token and marker. |
| `service.py`, API | The work queue, packages, human review (edits re-verified), the payer's answers, patterns, the money summary. |

## Negotiation

* **Order of proof**: the tenant's contract or settings, then the national regulation, then the payer's own practice
  (what it paid on other claims; used only when consistent, so one payer mistake is never presented as a rule).
* **National rules the agent cites** (CHI Executive Regulation, verbatim in the knowledge base as `CHI-EXEC`): emergencies
  need no approval (art. 103, 94); claims within 30 days of the service unless the insurer accepted the delay (90-7,
  97); rejected claims come with their reasons (98); the provider answers rejections with documents within **15 days**
  (90-13); the insurer reviews and pays within 15 days (90-14); without agreement, the **CHI Conciliation and
  Settlement Center** (90-15); a complaint to CHI within 90 days (124).
* **Rounds**: paid -> done; a reason given -> investigate with it; an information request -> send what is new, else a
  task; wrong route -> the same proof on the other route; a complete appeal refused -> escalate one step (resubmission
  -> dispute under the agreement -> CHI settlement center) when the case is strong (confidence >= 0.6) and worth it (>=
  SAR 20, >= SAR 200 for the settlement center), **or when the same payer's same reason adds up to >= SAR 1,000 across
  claims** (a systemic denial is negotiated as one bulk dispute); a late reply -> accept.
* **Tasks instead of guesses**: no approval on file -> the authorization team checks the payer portal; no contract ->
  the admin uploads it; nothing in the record justifies a service -> the clinician (a dated addendum only for what was
  known at the time); a vague documentation remark -> ask the payer which document. After a task the item is looked at
  again.

## The workflow (API, operator role to act, viewer to read)

`GET /v1/recovery/queue` (denied claims, most urgent first: every denial's deadline to answer is computed from the payer
setting, the contract's resubmission clause or the national 15 days; live deadlines first, then sent packages whose payer
is past its 15 days (art. 90-14), then answers awaited, then lapsed deadlines; `limit`/`offset` page it and `total`,
`at_stake`, `payers` describe every match) -> `POST /v1/recovery/claims/{ref}/prepare`
(a draft package) -> `GET /v1/recovery/packages/{id}` -> `POST /v1/recovery/packages/{id}/approve` (letters may be
edited; an edit with a new number or code is refused) | `reject` -> `sent` -> `POST /v1/recovery/claims/{ref}/responses`
(the payer's answer, stored as the next round of decisions) -> `prepare` again for the next round.
`GET /v1/recovery/patterns` (bulk-dispute candidates), `GET /v1/recovery/summary` (packages, expected, recovered).
Packages are stored in `recovery_packages` with the evidence they rest on. Every action note and task exists in English
and Arabic (`note` / `note_ar`, `text` / `text_ar`; a test runs the agent on every world case to keep it so). The
workbench page `/claims` is the human side of this workflow ([claims.md](claims.md)).

## How it is measured (`ml/evaluate_agent.py`)

The harness writes a world to a temporary database, runs the agent round by round against a **simulated payer** that
judges every package against the world's truth (`evaluation/payer.py`): right route, needed assertions made and proved,
no false assertion, no citation the tenant could not have read, in time. It refuses a first complete appeal with some
probability (MN 30%, CV 20%, BE/AD 15%, SE 5%), so persistence and escalation count. Between rounds a **staff
simulator** does 80% of the agent's tasks honestly (portal lookups find only approvals that exist; clinicians restate
only justifications the record already holds). Metrics: money recovered of the recoverable, items won, right route,
rounds, wasted appeals, correct closures, clinician tasks, invented statements, unsupported letter tokens, tool and
model calls. **Release gate: zero invention and more money than the version it replaces.**

Results on the test split (2026-10-23, worlds `v1-s7-n6000-fc569d` and its hard variant):

| | standard world | hard world (30% shorthand, 30% approvals off the hospital system) |
|---|---|---|
| playbook agent, staff do 80% of tasks | 100.0% recovered | 96.5% |
| playbook agent alone | 99.8% | 82.1% |
| old way (one generic appeal per denial) | 2.7% | 3.1% |
| invented statements / wasted appeals (agent) | 0 / 0 | 0 / 0 |

These are synthetic worlds whose denial mechanisms the playbooks were written for: an upper bound and a regression
test, not a forecast. What they do show: the hard world's losses are exactly where a language-model reader (shorthand)
and integration with the payer portal (approvals) pay off, and the tasks the agent hands to people recover most of it.

## Models and cost

No model key is configured yet; the agent runs rule-only. With `RCM_ANTHROPIC_API_KEY` set, the app uses Claude Haiku
5.5 to read records and remarks (USD 0.10 / 0.50 per million tokens, effort low, called only when the rules find
nothing) and Claude Opus 5.5 to polish letters (USD 4 / 20, effort medium, with a server-side fallback to Claude Opus
4.8 on a refusal); with only `RCM_GEMINI_API_KEY`, Gemini 2.5 Flash does both. `RCM_RECOVERY_LLM` picks the provider,
`RCM_RECOVERY_READER_MODEL` / `RCM_RECOVERY_WRITER_MODEL` the models. Once a key is set, run
`python ml/evaluate_agent.py --agents hybrid,playbook,appeal-all` to compare on the same cases; the report shows calls,
tokens and cost. Before real patient documents, the plan is a local model behind the same `LlmClient` interface.

## Limits and next steps

* Real data will differ: free text, messy records, payer behaviour. The evaluation must be re-run on de-identified real
  denials with known appeal outcomes as soon as a client provides them; payer stubbornness and acceptance rates in the
  simulator are assumptions until then.
* Not simulated yet: deemed approval (art. 90-6) needs approval request timestamps; partial reversals; bulk-dispute
  letters as one package across claims (patterns are computed and used for escalation decisions).
* A learned recoverability model replaces the confidence priors once real outcomes exist (`playbooks.CONFIDENCE`).


## 2026-10-27: packages at once, the action sheet, Arabic letters

- The API prepares a package with the rules only (`PlaybookAgent`), so it is ready in seconds. When a model is
  configured, `RecoveryService.refine` runs the model-assisted agent afterwards (FastAPI BackgroundTasks) and replaces
  the package only while it is still a draft nobody reviewed; the reviewer's screen picks up the refined version, or
  offers it when the letters were already edited. A failing model changes nothing.
- `Package.sheet` (`sheet.action_sheet`): what to key, per route, in NPHIES terms: a new Claim related to the original
  with relationship "prior" (NPHIES codes: extend, associated, prior, appealing) carrying ALL the original's services,
  approved ones too (the IG's "Resubmitting Claims"; fixed 2026-10-28, it said "denied items only"), a cancel-request
  first when the claim's content changes, approvals in `Claim.insurance.preAuthRef`,
  documents as `supportingInfo` attachments, the justification in `supportingInfo`; a Communication answering the payer's
  CommunicationRequest with the documents as payload; the letter itself for a dispute, the settlement center and a
  request for the reason. Every value on the sheet comes from the package.
- The Arabic letter is Arabic throughout: the payer's Arabic name (`glossary.arabic_name`) and evidence lines written from
  the same values as the English ones (`drafting.summary_ar`); quoted record and contract text stays as written. A
  reason the agent read from the payer's words is quoted, not stated as a code (`drafting._reason`).

## 2026-10-29: the two-stage intake

Denial Recovery now opens on the agent's investigation read as a specialist's triage: every denied line in ready / one
paper / close / review, with its NPHIES pathway, and the one paper a line needs read on the spot
(docs/recovery_two_stage.md). Two changes inside the agent: a paper a person uploaded and the gate found enough is
evidence for SE and MN denials (`Investigator._uploaded`, `Toolbox.resolution`), and a document found on file answers
with a re-adjudication Communication unless the payer asked for it (ROUTE_JUSTIFIED instead of ROUTE_INFORMATION when
there is no info request; the simulated payer accepts both, so the evaluation is unchanged in kind). The action sheet
follows the NPHIES re-submission guide (sheet.py).

