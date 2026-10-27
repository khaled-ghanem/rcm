# Claims prediction and the claim-recovery agent — architecture

Status: agreed with the user 2026-10-23 (agent first, a person approves every submission). **Steps A-H are built
(2026-10-23)**: the world, case bank and knowledge base ([claims_world.md](claims_world.md)); the evaluation harness,
tools and agent ([recovery_agent.md](recovery_agent.md)); the claims data, check, risk model and workbench
([claims.md](claims.md)). Step E (iterating with a language model) waits for an API key; the readiness gate waits for a
client's answered claims.

Decisions from the user (2026-10-23):
- Build the claims-denial model now, with the right architecture. Denial types that cannot appear in prior-authorization
  (PA) data are taught with synthetic data of good volume; the model is retrained when a client's real data arrives.
- Recovery is an **agent** with tools, contracts, regulations and per-claim document review. Reversing a claim denial is
  different from reversing a PA denial (PA re-requests mostly clarify the complaint; claim appeals argue from documents,
  contracts and law). Its negotiation is tested and improved on synthetic contracts and reports.
- **The claim-recovery agent is the most important component: it is what actually returns money.**
- The architecture is not bent to today's data: synthetic data fills the gaps, real data replaces it at run time.
- (2026-10-23) The world uses **real payer names**, not fictional ones. The admin uploads the real data (contracts,
  price lists, payer settings, regulations) through the knowledge-base API; when nothing is uploaded the agent decides
  and negotiates with what is available. Synthetic contracts live only in a sandbox tenant (reference `SYN-...`, first
  clause says it is not the payer's real contract), so no synthetic term is ever attributed to a real company outside it.
- (2026-10-23) Model provider: an external LLM API now, with everything sent to it (there is no patient data yet); a
  local model later, before real patient documents arrive.

## 1. Principles

1. **One synthetic world, many uses.** Contracts, policies, prior authorizations, claims, documents and payer decisions are
   generated together by one simulator, so a "price above contract" denial really contradicts (or matches) the synthetic
   contract. Separate random generators would teach nothing coherent.
2. **Provenance everywhere.** Every model part, rule and agent playbook says what it was learned from: `real`,
   `transferred` (from PA data) or `synthetic`. The UI shows it. Synthetic parts are replaced part by part, each behind a
   measured readiness gate.
3. **The agent never invents.** Every factual sentence it writes cites an evidence id returned by a tool. A sentence
   without a valid citation is removed or the draft is rejected. Fabricated evidence in an appeal is fraud risk.
4. **A person approves every submission.** The agent prepares; staff send.
5. **Measured before released.** Rules already follow draft -> measured -> approved -> active. Model heads and agent
   versions follow the same idea: nothing reaches users without beating the current version on held-out cases.

## 2. How recovery works in NPHIES (facts from the NPHIES IG, version 1.0.0, STU)

Source pages: [claims use case](https://portal.nphies.sa/ig/usecase-claims.html), [use cases overview](https://portal.nphies.sa/ig/usecases.html),
[information request](https://portal.nphies.sa/ig/usecase-information-request.html), [information submission](https://portal.nphies.sa/ig/usecase-information-submission.html),
[reissue extension](https://portal.nphies.sa/ig/StructureDefinition-extension-adjudication-reissue.html), [claim batch](https://portal.nphies.sa/ig/usecase-claim-batch.html).

| Route | NPHIES mechanics | Typical use |
|---|---|---|
| **Resubmission** | A new claim with `Claim.related.claim` = original business identifier and `Claim.related.relationship = prior`; it must include **all** services (even approved ones) and "any additional supporting information to justify medical necessity"; the full set is re-evaluated | medical necessity / documentation arguments, corrected details |
| **Information submission** | The payer sends a `CommunicationRequest` (in a ClaimResponse with outcome queued/partial, or standalone); the provider SHALL answer with a `Communication` (documents such as radiology reports, lab results, prescriptions). The payer may then issue a new ClaimResponse with a **reissue-reason** extension | missing documents (SE), payer asks for more information |
| **Cancel and resubmit** | Claims are immutable: to change content the provider SHALL first cancel, then submit a new claim | wrong code / side / product / quantity |
| **Contract dispute** | Not an NPHIES transaction (no appeal or reconsideration use case exists in the IG) | price or coverage disagreements under the provider-payer contract, escalation |

Other facts the design relies on: adjudication outcome exists at header and **item** level (approved / partially approved /
denied); reason categories AD, BE, CV, MN, SE; every item carries an invoice number used for de-duplication; a batch holds at
most 200 claims to one payer and each claim is adjudicated independently.
Unknown (to confirm with the hospital or payers): resubmission count and time windows, attachment types and sizes, the
contractual dispute process and its deadlines. The simulator keeps them as parameters.

Consequence: **the unit of recovery is the claim** (resubmission is claim-level), with issues per denied item and reason,
and a case can take several **rounds** (resubmit -> new decision -> information request -> ...). That multi-round exchange
is the "negotiation".

## 3. The synthetic world (`rcm/world/`, built: [claims_world.md](claims_world.md))

A seeded, versioned simulator of a Saudi provider and its payers. Same seed, same world.

| Entity | How it is generated | Ground truth it carries |
|---|---|---|
| Payers | Real names (the largest commercial payers of the export); behaviour drawn from their real distributions; synthetic contracts only in a sandbox tenant | payer policy parameters |
| Contracts | Per payer: price list (from real approved unit prices of the SGH data x payer factor), covered / excluded services, PA-required list (CHI framework + payer additions), filing window, resubmission window, required documents per service type, bundling clauses. Stored structured AND rendered as clause text (Arabic and English) with clause ids | which clause decides each case |
| Regulations | **Real**, not synthetic: CHI unified policy / tiers benefit package, NPHIES reason definitions (in the repo), SBS coding standards, CHI regulation of claims management companies | section ids |
| Members and policies | Class, start/end dates, benefit limits (real CHI tier values where public) | eligibility on each date |
| Prior authorizations | For PA-required services: approved / partial / rejected with approved quantity and validity | the PA facts |
| Encounters and documents | Structured clinical facts -> notes, reports, lab results (template + language-model paraphrase, PHI-free by construction); key facts (e.g. prior conservative treatment) present, absent, ambiguous or contradictory on purpose | which document section proves what |
| Claims | Built from real service / diagnosis / amount combinations of the SGH data, grouped into claims; defects injected at configurable rates: PA missing or not linked, quantity above approval, price above contract, late submission, member not eligible, duplicate, invalid or inactive code, missing attachment | the injected defects |
| Payer decisions | A stochastic payer: rules from the contract and policy, a medical-necessity reviewer driven by the **real** MN signal of the PA model, and **payer errors** at a configurable rate (outdated price list, missed document, PA not linked, false duplicate). Item-level outcome, NPHIES reason code and free-text remark in mixed language | correct or wrong denial |
| Recovery truth | Per denial: winnable or not, the correct route, the minimal evidence set (document sections, clause ids, PA ids), statements that would be false | the answer key |

Calibration targets (the world must reproduce what we know is real): reason mix of cuts, cut rates by payer type and
service category, amount distributions, MN behaviour of the PA model. A world validation report is generated with every
version. Splits: `dev` (iterate), `test` (release decisions), `sealed` (rarely opened) — stratified by reason, payer and
difficulty, so prompts and playbooks are never tuned on the cases that judge them.

## 4. Claims denial prediction

### Data model
A canonical claim close to NPHIES: claim (id, member key HMAC, payer, encounter type, dates, PA references, attachment
list) -> items (service code, quantity, unit price, amount, diagnosis pointers) -> outcome (item outcome, approved amount,
reason codes, remark). Adapters convert client exports (Excel, CSV) and, later, NPHIES ClaimResponse messages.

### Claim context builder
Joins each item with what decides it: the contract (price at the service date, coverage, PA requirement, filing window),
the PA record (approved quantity, validity), the policy (eligible on the date, limits used), history (same service before,
paid duplicates) and the document list. It produces **mechanism columns**, e.g. `pa_required`, `pa_linked`,
`qty_over_approved`, `price_vs_contract`, `days_to_filing_deadline`, `eligible_on_date`, `duplicate_of_paid`,
`code_valid_on_date`, `required_docs_missing`. Synthetic-trained parts read only these, never payer or service identity,
so what they learn is a mechanism that transfers to a client's real contracts.

### Reason-decomposed model (competing risks)
One head per reason family, each with its own features, data source and calibration:

| Head | Reasons | Signal today | Main inputs |
|---|---|---|---|
| Technical validity | invalid / inactive codes, missing fields, bad dates | rules (deterministic) | codes, dates, fields |
| Authorization | BE-1-4 PA missing, BE-1-5 claim differs from PA | rules + synthetic head | pa_required, pa_linked, qty / service vs approval |
| Contract and billing | price above contract, bundling, co-pay | rules + synthetic head | price_vs_contract, bundling flags |
| Coverage and eligibility | CV-*: excluded, not eligible, limit exceeded | rules + synthetic head | eligible_on_date, exclusions, limits used |
| Administrative | AD-2-4 duplicate, AD-2-5 late filing | rules + synthetic head | duplicate_of_paid, days_to_filing_deadline |
| Medical necessity | MN-* | **transferred from real PA data** (+ synthetic for document presence) | payer x service x diagnosis risk, documents attached |
| Documentation | SE-* | partly transferred + synthetic | required_docs_missing, document types |

Combination: P(item paid in full) = product of (1 - p_head); P(cut) = 1 - that product; the head with the largest
contribution names the reason (and the sub-code where the head has one). A learned combiner replaces the product once real
claims data exists. Every prediction returns the per-head risks with provenance, which is also what the recovery agent and
the explanation use.

### Training, readiness and retraining
- Now: MN head on SGH PA data (transfer, calibrated on PA); the other heads on the synthetic world; rules from the store.
- A client's answered claims arrive -> per head: real denials counted; when a head has enough real denials (start: 200) and
  beats its synthetic version on the client's held-out months, it switches to `real`. Until then pooled training with a
  source column and sample weights. Calibration is always on the client's real data once it exists.
- Same registry, metrics and release gate as today's models; the rules engine v2 measures claim rules on claim history.

## 5. The claim-recovery agent (`rcm/recovery_agent/`)

### What it produces for each denied claim
- **Route**: resubmission, information submission, cancel and resubmit, contract dispute, or "not recoverable" (with the
  reason: not eligible, past the window, correct denial) and, where the contract allows, bill the patient.
- **Priority**: amount at stake x probability of success - effort, and the deadline.
- **Evidence pack**: document sections, contract clauses, regulation sections, PA records, each with its id.
- **Artifacts**: the corrected claim as a field-level diff, the justification or dispute letter (Arabic / English) with
  citations, the attachment checklist (what to attach; what is missing and who must produce it, e.g. "the treating doctor
  must document the conservative treatment"), draft NPHIES payloads (Claim with `related prior`, or Communication).
- **Risks**: what could make it fail, stated plainly.

### A staged workflow with a bounded agent inside, not a free-roaming agent
Auditability, cost and the zero-invention rule favour fixed stages with a language model inside each:

```
intake -> triage -> investigate (tool loop, bounded) -> choose route (playbook + checks) -> draft -> verify -> human review
   ^                                                                                                         |
   +--------------------------- next round (new decision / information request) <--- submit & track <-------+
```

1. **Intake** (deterministic): parse the decision per item; map payer free text to NPHIES reasons (rules, then a classifier
   with confidence); group into one case per claim with issues per item and reason.
2. **Triage**: deadline from the contract, recoverability prior per playbook, amount -> priority queue.
3. **Investigate**: the model calls tools until the playbook's evidence questions are answered or the budget is spent.
4. **Choose the route**: the playbook proposes, deterministic checks confirm (e.g. a PA found -> corrected resubmission is
   certain; no justification in any document -> a task for the clinician instead of a weak letter).
5. **Draft**: letter, diff, checklist, payloads; every factual sentence carries `[E7]`-style evidence markers.
6. **Verify**: each sentence -> its evidence -> entailment check (does the evidence say this?); numbers, dates and codes only
   from evidence (the existing advice verifier, extended); required attachments listed; language and tone. One revision
   attempt, then fallback to the template letter and a person.
7. **Human review**: approve, edit or reject. Edits are kept as training signal.
8. **Submit and track**: outcome per round (reissued decision, payment) closes or reopens the case. Each round keeps the
   memory of the previous ones.

### Tools (deterministic, tested, tenant-scoped; each returns evidence objects with stable ids)

| Tool | Returns |
|---|---|
| `get_case(case_id)` | claim, items, decisions, reasons, amounts, round history |
| `get_pa_records(member, service, date)` | PA ids, approved quantity, validity |
| `get_contract_price(payer, service, date)`, `is_pa_required(payer, service, date)`, `get_filing_window(payer)` | contract facts with clause ids |
| `search_contract(payer, query)`, `get_contract_clause(clause_id)` | clause text |
| `get_policy(member, date)` | class, eligibility, benefits, limits used |
| `search_regulation(query)`, `get_regulation_section(section_id)` | CHI policy, NPHIES codes, SBS standards |
| `search_documents(case_id, query)`, `get_document_section(doc_id, section)` | clinical documents (through the document-reading service) |
| `get_claim_history(member, service, window)` | earlier claims and payments (duplicates, frequency) |
| `get_reason_definition(code)` | official NPHIES meaning (exists) |
| `similar_cases(payer, reason, service)` | outcomes of earlier cases (memory) |

### Playbooks: the know-how, as versioned data
One playbook per reason code / family: the questions to answer, the tools to call, the evidence that wins, the route and the
attachments. Examples: BE-1-4 (find the PA; emergency exemption with emergency documentation; else not recoverable),
BE-1-5 (align quantity or service with the approval, or justify the difference), price disputes (contract price on the
service date vs paid), MN-1-1 (indications, failed conservative treatment, red flags in the notes; else a clinician task),
SE (the document type requested -> information submission), CV (benefit and exclusion terms), AD-2-4 (prove the services
differ: date, side, time), AD-2-5 (dates vs the contract window). Playbooks follow the rules lifecycle (draft -> evaluated on
the case bank -> approved -> active) and carry their measured win rate.

### Learning loop ("teaching it to reverse denials")
1. Now: playbooks + prompts + tools, improved on the `dev` cases, judged on `test`.
2. With use: successful real cases (de-identified) become retrievable examples for similar cases; human edits and outcomes
   become preference data.
3. With volume: a learned recoverability model from real outcomes replaces the playbook priors for triage; fine-tuning only
   when data and privacy rules allow.

### Privacy and the model provider (decided 2026-10-23: external API now, local model later)
Unlike the current advice layer (which sends no patient data), the agent reads clinical documents. Sending them to an
external model API raises Saudi data-protection and health-data residency questions (PDPL and sector rules; to be checked
with legal). The design keeps the provider behind the existing `LlmClient` interface with a per-tenant setting, and adds a
de-identification step before any external call. Options: a model hosted in the Kingdom, or de-identified prompts to an
external model. Synthetic development has no such issue. The candidate models are compared on the case bank, so the choice
is measured, not guessed.

## 6. How we prove the agent improves (evaluation harness)

- **Case bank** from the synthetic world, with the answer key (section 3).
- **Simulated payer**: reverses only when the route is admissible for the reason, the submission cites the required evidence
  (or an equivalent set), contains no false statement and respects the deadline; otherwise it upholds, partially pays, or
  asks for more information, so multi-round negotiation is tested. A language-model judge scores letter quality as a
  secondary measure only; it never decides a reversal.
- **Metrics**: recovered amount and recovery rate on winnable cases; wasted appeals on unwinnable cases; correct "not
  recoverable" calls; citation precision and recall; **invented-statement rate (must be 0; any case blocks a release)**;
  rounds to win; cost and time per case.
- **Baselines**: the current template letter, a single model call without tools, the full agent. The gap between them is the
  measured improvement.
- **Release gate**: an agent version = prompts + playbooks + model + tool versions. It goes live only if it beats the active
  version on `test` with zero invented statements. Versions and scores are stored like rule versions.

## 7. Build plan (proposed order; the agent first because it returns the money)

| Step | Deliverable |
|---|---|
| A | Synthetic world v1 + case bank + world validation report — **done 2026-10-23** (plus the knowledge-base tables and admin uploads planned for C) |
| B | Evaluation harness (simulated payer, metrics, baselines, release gate) — **done 2026-10-23** |
| C | Knowledge stores (contracts structured + clause text, real CHI / NPHIES documents with section ids) and the tools layer with tests — **done** (CHI Executive Regulation verbatim as `CHI-EXEC`) |
| D | Agent workflow v1: intake, triage, investigation loop, playbooks for the top reasons, drafting, verifier, human-review API, case rounds — **done** ([recovery_agent.md](recovery_agent.md)) |
| E | Iterate on `dev`, report on `test`; compare candidate models — playbook agent done (100% / 96.5% recovered on the standard / hard world); the hybrid agent is wired and waits for an API key |
| F | Claims data model, adapters and the claim context builder — **done** (uploads, encryption at rest, context, check API; [claims.md](claims.md)) |
| G | Reason-decomposed claims model (MN transferred, others synthetic) + provenance + readiness gates — model and serving **done**; the readiness gate needs a client's answered claims |
| H | Claims workbench UI: prediction before submission and the recovery queue with the agent's packages — **done** (`/claims`, Arabic and English) |

The prior-authorization service (both channels) and the code mapping stay as planned in docs/roadmap.md; Insights stays last.

## 8. Decisions needed

1. ~~Model provider~~: external API now, local model before real patient documents (user, 2026-10-23).
2. ~~Human approval~~: always (agreed 2026-10-23).
3. ~~Order~~: agent first (A-E), then claims prediction (F-H) (agreed 2026-10-23).
4. Still open: real inputs, even small: one real contract (any payer), a few denied claims with their documents and the
   outcome of their appeal (de-identified). The user will send them when available; they replace the assumptions listed
   in the world validation report.
