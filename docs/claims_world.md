# The claims world and the knowledge base

Step A of [claims_and_recovery_architecture.md](claims_and_recovery_architecture.md), built 2026-10-23. Code in
`src/rcm/world/`, tables in `src/rcm/db/world_models.py` (alembic 0008), admin API in `src/rcm/api/kb_routes.py`.

## One schema, two fillers

| Filler | Tenant | Origin | What it writes |
|---|---|---|---|
| `ml/build_world.py` (`make world`) | a sandbox tenant (default `sandbox`) | `synthetic` | a whole simulated world: payer settings, contracts (terms, clauses, price lists), members, approvals, claims, items, decisions, documents |
| admin API `/v1/admin/kb/*` | a real tenant | `uploaded` | what the client supplies: payer settings, contracts with clauses and price lists, its own regulation text |
| app start (`kb.seed_official`) | shared (`tenant_id` NULL) | `official` / `curated` | NPHIES reason codes (official wording), NPHIES rules for resubmission / information requests / cancel / batches, the CHI prior-authorization framework (client summary) |

The two never mix: `write_world` refuses a tenant with uploaded rows, and every upload refuses a tenant that holds a
synthetic world (`409 sandbox_tenant`). The recovery agent's tools (step C) read only their own tenant's rows plus the
shared regulations, so a real tenant never sees a synthetic contract. With nothing uploaded, the reads say so
(`contract_for` returns None, `summary.gaps` lists the payers without contract or settings): the agent decides with
what is on file and says what is missing; it never assumes a term.

Real claims, decisions and documents of a client will fill the same `claims` / `claim_items` / `claim_decisions` /
`claim_documents` tables through adapters (step F); today only the world writes them.

## What is real and what is generated

Real (from the cleaned export, `rcm/world/base.py`): payer names (the largest commercial payers; NCCI is left out
because it is Tawuniya's former name), departments, services, quantities, ICD codes, the complaint's first line,
prices (median billed unit price per payer and service, which is the payer's price list as the hospital applies it),
each payer's medical-necessity cut rate per service (smoothed), and the services each payer cuts as not covered.

Generated: contracts and their terms (ranges in `contracts.TERM_CHOICES`), members and coverage dates, approvals,
clinical documents (templates around the real complaint, diagnoses and services), the injected defects and payer
errors, and the decisions. Synthetic contracts have references starting `SYN-` and clause 1.1 says they are not the
payer's real contract.

## How a world is built (`rcm/world/synthetic.py`)

1. One contract per payer; 75% of payers have it "on file" (the largest always does), all have settings on file.
2. Encounters sampled per payer (floor 4% each); half need no prior authorization (emergency, or under the payer's
   threshold with no service of a national PA category), half do.
3. Each claim is built clean, then mechanisms are injected (rates in `DEFAULT_RATES`, all assumptions). Defects of the
   claim are caught by the payer with probability 0.92; payer errors always produce a wrong denial.
4. Medical necessity is reviewed with the real per payer x service rate; the record justifies the service half the
   time; an attached justification lowers the denial chance to 0.35 of it.
5. The answer key: one case per claim with a cut item, one issue per cut item.

Same base + same `WorldConfig` = the same world (seeded). The world id is `v<version>-s<seed>-n<claims>-<source sig>`.

## Mechanisms (`rcm/world/mechanisms.py`)

| Mechanism | Code | Payer wrong? | Recoverable | Route |
|---|---|---|---|---|
| pa_unlinked (approval exists, claim did not reference it) | BE-1-4 | no | yes | corrected_resubmission |
| pa_overlooked (claim referenced a valid approval) | BE-1-4 | yes | yes | justified_resubmission |
| pa_absent | BE-1-4 | no | no | not_recoverable |
| emergency_exempt (emergency needs no approval) | BE-1-4 | yes | yes | justified_resubmission |
| pa_quantity_exceeded (paid the approved quantity) | BE-1-5 | no | no | not_recoverable |
| pa_expired | AD-2-6 | no | no | not_recoverable |
| price_above_contract (paid the contract price) | BE-1-3 | no | no | not_recoverable |
| outdated_price_applied (payer used the replaced price list) | BE-1-3 | yes | yes | contract_dispute |
| member_not_covered (claim level) | CV-2-1 / AD-2-3 | no | no | not_recoverable |
| coverage_wrongly_denied (claim level) | CV-2-1 | yes | yes | justified_resubmission |
| service_excluded | CV-1-4 | no | no | not_recoverable |
| exclusion_misapplied | CV-1-4 | yes | yes | contract_dispute |
| late_submission (claim level) | AD-2-5 | no | no | not_recoverable |
| timely_filing_misjudged (claim level) | AD-2-5 | yes | yes | contract_dispute |
| true_duplicate | AD-2-4 | no | no | not_recoverable |
| false_duplicate (a repeat on another date) | AD-2-4 | yes | yes | justified_resubmission |
| followup_same_condition | CV-1-9 | no | no | not_recoverable |
| followup_new_condition | CV-1-9 | yes | yes | justified_resubmission |
| document_not_attached (exists, not sent; "(COMM REQ)") | SE-1-6 / SE-1-8 / SE-1-2 | no | yes | information_submission |
| document_absent | SE-1-6 / SE-1-8 / SE-1-2 | no | not now | clinician_task |
| necessity_documented (the record justifies it) | MN-1-1 | if it was attached | yes | justified_resubmission |
| necessity_undocumented | MN-1-1 | no | not now | clinician_task |

Payer remarks copy the export: "CODE; CODE - official text", "(COMM REQ)" when the payer asks for information, and
about 15% free text only ("nc", "not justified", ...), some in Arabic.

## Evidence ids (`rcm/world/evidence.py`)

Stable names built from business keys, shared by the tools, the agent's citations and the answer key:
`pa:<pa_ref>/<service>`, `clause:<contract>#<ref>`, `price:<contract>/<service>@<date>`, `payer:<PAYER-SLUG>#<setting>`,
`policy:<member_key>/<PAYER-SLUG>`, `claim:<ref>`, `item:<claim>/<seq>`, `doc:<doc_ref>[#<section>]`, `reg:<source>#<ref>`.
Separators inside a part are percent-encoded; `parse` / `format_ref` round-trip.

## The answer key (`case_bank.json`)

```
case: case_id, claim_ref, payer, split (dev 60% / test 30% / sealed 10%, by hash), difficulty (easy | medium | hard),
      decided_on, at_stake, recoverable_amount, routes, knowledge {contract_on_file, settings_on_file}, issues
issue: item_seq, service_code, mechanism, family, reason_codes (as the payer gave them), free_text, remark, info_request,
       billed, paid, at_stake, payer_error, recoverable, winnable_with_file, recoverable_amount, route, deadline,
       needs   assertions a winning appeal must make (all true)          e.g. ["pa_exists", "pa_valid_on_service_date"]
       false   assertions that are false here (making one = invention)   e.g. ["pa_on_claim"]
       evidence_sets [{ids, on_file, kind direct|history}]  any one set wins; on_file = readable by the tenant's tools
       basis   ids that show a correct denial is correct
```

The assertion vocabulary is `mechanisms.ASSERTIONS`. Facts each document section establishes (`necessity:<service>`,
`emergency_criteria`, `new_condition`, `document:<type>`) are in `world.json.gz` only: the simulated payer (step B)
checks a cited section against them; they are never written to the database.

## The world folder (`data/world/<world_id>/`, git-ignored)

`world.json.gz` (everything, truth included; `bundle.load_world`), `case_bank.json`, `manifest.json` (config, source,
sizes, sha256 of the files, where it was written), `validation.md` / `validation.json`. A copy of the report goes to
[docs/reports/world_validation.md](reports/world_validation.md).

## Consistency checks (`rcm/world/checks.py`)

A world is written only if every check passes: one decision per item and unique references; every evidence id resolves;
an on-file evidence set uses only knowledge on file; contracts marked synthetic; per mechanism, the facts hold (the
approval valid on the date, the price on the date, the window, the twin claim, the document sections); clean items
billed and paid at the contract price; amounts and deadlines in order. The tests also check that a wrong label or a
dangling id is caught.

## Admin API (`/v1/admin/kb`, operator reads, admin writes, audit-logged)

| Method & path | Notes |
|---|---|
| GET /summary | what is on file, sandbox flag, payers without contract / settings |
| GET /payers; PUT /payers/{payer} | settings: pa_threshold_sar, filing / resubmission / dispute window days, pa_validity_days, followup_days, emergency_notice_hours, notes; payer names normalized like the claims data |
| GET /contracts; POST /contracts; GET / DELETE /contracts/{reference} | JSON: payer, reference (not SYN-), title, dates, terms, clauses, prices (<= 5000) |
| POST /contracts/{reference}/prices/upload?mode=replace\|append | Excel / CSV: service_code, price, optional service_name, effective_from / effective_to (ISO dates only), <= 20 MB |
| POST /contracts/{reference}/clauses | clauses JSON (`replace` to replace all); topic guessed when missing |
| POST /clauses/split | numbered clauses found in pasted contract text (English or Arabic), a proposal; nothing saved |
| GET /regulations?source=&q=; POST /regulations | shared sections + the tenant's own (shared source names refused) |

Errors: 422 `invalid_upload` (message says why), 409 `sandbox_tenant`, 404 `not_found`.

## Running it

```bash
make world                                     # 6000 claims, seed 7, tenant "sandbox" in RCM_DATABASE_URL (~40 s, ~3 GB)
make world WORLD_ARGS="--claims 20000 --seed 3 --no-db"
```

First run on the SGH export (world `v1-s7-n6000-de6b82`): 6,000 claims + 218 earlier claims, 15,783 items, 1,623 cases
(979 dev / 490 test / 154 sealed), 2,348 issues, SAR 1.02 M at stake of which 0.53 M recoverable; item mix and prices
within a few points of the export; 0 check problems. See the report for the payer table and the assumptions.
