# Synthetic world v1-s7-n6000-fc569d

Generated 2026-10-23 by `ml/build_world.py` (world version 1). Source: `data/processed/claims_clean.parquet` (1501672 eligible lines of 1833141, 2025-01-01 to 2026-05-19, signature fc569db10ca8).

**What is real:** payer names, departments, services, quantities, ICD codes, complaint lines, prices (median billed unit price per payer and service) and each payer's medical-necessity behaviour per service. **What is generated:** contracts and their terms, members, approvals, documents, injected defects and payer errors, and the decisions. Everything generated lives only in the sandbox tenant.

## Size

| | |
|---|---|
| claims | 5996 |
| companion claims | 202 |
| items | 15964 |
| members | 4260 |
| approvals | 9171 |
| documents | 8745 |
| cases | 1638 |
| issues | 2385 |
| cases by split | {'sealed': 153, 'test': 478, 'dev': 1007} |
| cases by difficulty | {'medium': 969, 'hard': 329, 'easy': 340} |
| undetected defects | 79 |
| billed SAR | 6,481,709 |
| at stake SAR | 879,841 |
| recoverable SAR | 417,514 |

## Payers (real names, generated contracts)

| payer | Arabic | real share of requests | world claims | contract on file | PA threshold | filing / resubmission / dispute days | approval valid days | exclusions | amended prices | real MN rate | world MN rate (no approval) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| BUPA | بوبا العربية | 36.0% | 2058 | yes | 500 | 45 / 15 / 90 | 30 | 17 | 298 | 11.8% | 9.0% |
| TAWUNIYA | التعاونية | 35.6% | 2040 | no | 500 | 45 / 30 / 30 | 14 | 9 | 299 | 22.2% | 16.5% |
| MEDGULF | ميدغلف | 10.2% | 582 | no | 300 | 30 / 15 / 60 | 14 | 6 | 148 | 5.1% | 3.1% |
| AL RAJHI | الراجحي | 5.8% | 334 | yes | 500 | 60 / 15 / 90 | 14 | 0 | 109 | 0.6% | 2.6% |
| ARAMCO | أرامكو | 5.2% | 298 | yes | 400 | 30 / 30 / 30 | 30 | 3 | 103 | 8.0% | 6.7% |
| ASICO | أسيكو | 3.1% | 228 | yes | 400 | 30 / 30 / 60 | 14 | 6 | 52 | 4.9% | 6.6% |
| TOTAL CARE | توتال كير | 2.2% | 228 | yes | 500 | 30 / 30 / 60 | 30 | 0 | 40 | 2.8% | 1.3% |
| ARABIAN SHIELD | الدرع العربي | 1.8% | 228 | yes | 300 | 30 / 15 / 30 | 14 | 7 | 34 | 6.9% | 8.2% |

## Compared with the export

| measure | world | real |
|---|---|---|
| share of items: INVESTIGATIONS | 46.5% | 46.4% |
| share of items: PHARMACY | 35.4% | 35.1% |
| share of items: OTHER PROCEDURES | 18.1% | 18.5% |
| unit price PHARMACY, median / p90 SAR | 50.0 / 219.3 | 60.6 / 240.0 |
| unit price INVESTIGATIONS, median / p90 SAR | 202.0 / 818.2 | 206.0 / 872.0 |
| unit price OTHER PROCEDURES, median / p90 SAR | 231.53 / 765.0 | 269.8 / 821.6 |
| items per claim, median / p90 | 2.0 / 7.0 | 2.0 / 7.0 |
| claim total SAR, median / p90 | 600.0 / 2340.0 | 900.0 / 2,808.5 |
| share of items cut | 14.9% | 26.2% (prior authorization, not comparable) |
| denials with free text only | 14.3% | 14.4% |
| claims with no service under approval | 49.1% | configured 50.0% (the export cannot tell) |

Items per claim are capped at the configured maximum and duplicate codes are merged, so they run lower than the export's requests.

First reason code of coded denials (the world's mix follows the mechanism rates; only MN follows real data):

| code | world | real (prior authorization) |
|---|---|---|
| MN-1-1 | 30.4% | 57.9% |
| BE-1-4 | 17.5% |  |
| BE-1-3 | 11.2% | 4.3% |
| BE-1-5 | 6.2% |  |
| AD-2-5 | 6.0% |  |
| CV-2-1 | 5.7% |  |
| AD-2-4 | 5.6% | 5.2% |
| SE-1-6 | 5.0% | 1.7% |
| CV-1-4 | 4.7% | 3.9% |
| AD-2-6 | 3.5% |  |
| CV-1-9 | 2.5% | 1.3% |
| SE-1-8 | 1.0% |  |
| AD-2-3 | 0.9% |  |
| SE-1-2 | 0.1% | 3.4% |

## Mechanisms (the answer key)

| mechanism | family | codes | route | issues | cases | at stake SAR | recoverable | winnable with what is on file | payer error | free text |
|---|---|---|---|---|---|---|---|---|---|---|
| pa_unlinked | BE | BE-1-4 | corrected_resubmission | 196 | 60 | 96,300 | 100.0% | 100.0% | 0.0% | 10.2% |
| pa_overlooked | BE | BE-1-4 | justified_resubmission | 70 | 68 | 29,422 | 100.0% | 100.0% | 100.0% | 10.0% |
| pa_absent | BE | BE-1-4 | not_recoverable | 115 | 113 | 56,422 | 0.0% | 0.0% | 0.0% | 12.2% |
| emergency_exempt | BE | BE-1-4 | justified_resubmission | 22 | 20 | 20,430 | 100.0% | 100.0% | 100.0% | 18.2% |
| pa_quantity_exceeded | BE | BE-1-5 | not_recoverable | 154 | 118 | 71,465 | 0.0% | 0.0% | 0.0% | 18.2% |
| pa_expired | AD | AD-2-6 | not_recoverable | 79 | 29 | 40,980 | 0.0% | 0.0% | 0.0% | 8.9% |
| price_above_contract | BE | BE-1-3 | not_recoverable | 130 | 128 | 19,825 | 0.0% | 0.0% | 0.0% | 14.6% |
| outdated_price_applied | BE | BE-1-3 | contract_dispute | 137 | 132 | 5,439 | 100.0% | 91.2% | 100.0% | 13.9% |
| member_not_covered | CV | CV-2-1, AD-2-3 | not_recoverable | 79 | 39 | 40,216 | 0.0% | 0.0% | 0.0% | 13.9% |
| coverage_wrongly_denied | CV | CV-2-1 | justified_resubmission | 89 | 35 | 35,408 | 100.0% | 100.0% | 100.0% | 25.8% |
| service_excluded | CV | CV-1-4 | not_recoverable | 22 | 22 | 4,397 | 0.0% | 0.0% | 0.0% | 18.2% |
| exclusion_misapplied | CV | CV-1-4 | contract_dispute | 92 | 91 | 26,116 | 100.0% | 92.4% | 100.0% | 16.3% |
| late_submission | AD | AD-2-5 | not_recoverable | 81 | 48 | 38,225 | 0.0% | 0.0% | 0.0% | 7.4% |
| timely_filing_misjudged | AD | AD-2-5 | contract_dispute | 56 | 25 | 29,012 | 100.0% | 100.0% | 100.0% | 16.1% |
| true_duplicate | AD | AD-2-4 | not_recoverable | 61 | 58 | 18,197 | 0.0% | 0.0% | 0.0% | 13.1% |
| false_duplicate | AD | AD-2-4 | justified_resubmission | 79 | 77 | 25,898 | 100.0% | 100.0% | 100.0% | 22.8% |
| followup_same_condition | CV | CV-1-9 | not_recoverable | 37 | 37 | 5,708 | 0.0% | 0.0% | 0.0% | 21.6% |
| followup_new_condition | CV | CV-1-9 | justified_resubmission | 22 | 22 | 4,250 | 100.0% | 100.0% | 100.0% | 0.0% |
| document_not_attached | SE | SE-1-6, SE-1-8, SE-1-2 | information_submission | 103 | 62 | 72,297 | 100.0% | 100.0% | 0.0% | 17.5% |
| document_absent | SE | SE-1-6, SE-1-8, SE-1-2 | clinician_task | 41 | 22 | 35,814 | 0.0% | 0.0% | 0.0% | 7.3% |
| necessity_documented | MN | MN-1-1 | justified_resubmission | 263 | 238 | 72,941 | 100.0% | 100.0% | 32.7% | 15.2% |
| necessity_undocumented | MN | MN-1-1 | clinician_task | 457 | 400 | 131,079 | 0.0% | 0.0% | 0.0% | 12.9% |

Routes: not_recoverable 758, justified_resubmission 545, clinician_task 498, contract_dispute 285, corrected_resubmission 196, information_submission 103

Knowledge on file: cases with contract on file 852, cases without contract on file 786, recoverable issues 1129, recoverable but not winnable with file 19

## Assumptions (no real data yet)

| setting | value | meaning |
|---|---|---|
| claims_only_share | 0.5 | share of claims with no service under prior authorization |
| payer_detection | 0.92 | chance the payer catches a defect of the claim |
| mn_scale | 1.0 | MN denial rate of a claim service relative to the payer's real MN cut rate (prior authorization) |
| mn_documented_share | 0.5 | share of MN-reviewed services whose record documents the need |
| mn_attached_factor | 0.35 | MN denial chance when the justification was sent, relative to not sent |
| mn_with_approval_factor | 0.15 | MN denial chance of a service already approved, relative to one not approved |
| attach_rate | 0.6 | chance a document nobody required is sent with the claim |
| free_text_share | 0.15 | share of denials with free text and no code (real export: about 14.5%) |
| arabic_remark_share | 0.1 | share of free-text remarks written in Arabic |
| contracts_on_file | 0.75 | share of payers whose contract the admin uploaded |

Mechanism rates (chance per eligible unit, see `rcm/world/synthetic.py`): member_not_covered 0.007, coverage_wrongly_denied 0.005, late_submission 0.008, timely_filing_misjudged 0.005, pa_unlinked 0.02, pa_expired 0.01, pa_absent 0.015, pa_overlooked 0.01, pa_quantity_exceeded 0.015, emergency_exempt 0.15, exclusion_misapplied 0.05, outdated_price_applied 0.12, price_above_contract 0.008, true_duplicate 0.012, false_duplicate 0.012, followup_same_condition 0.06, followup_new_condition 0.04, document_not_attached 0.08, document_absent 0.03.

Contract terms are drawn per payer from the ranges in `rcm/world/contracts.py` (`TERM_CHOICES`).

## Checks

Run: structure, evidence resolves, evidence on file, synthetic contracts, mechanism facts, clean items, amounts, deadlines. Problems: **0**.

## Limitations

- Outpatient and emergency encounters only; inpatient claims (DRG) are not simulated.
- Contracts are generated: terms come from assumed ranges, prices from the real export. Their reference starts with SYN- and their first clause says they are not the payer's real contract; they exist only in the sandbox tenant.
- Clinical documents are English templates around the real complaint line, diagnoses and services; the facts that decide an appeal are written by template so the answer key is exact.
- One round of adjudication. Later rounds (the payer's answer to a resubmission or a dispute) belong to the simulated payer of the evaluation harness.
- Mechanism rates other than medical necessity are assumptions; replace them with a client's real denial mix.
