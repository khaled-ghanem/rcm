# Recovery agent evaluation (split test)

Every case of the split is handled for up to 3 rounds against the simulated payer (`rcm/recovery_agent/evaluation/payer.py`), which refuses a first complete appeal with some probability, so persistence and escalation count. Between rounds the hospital team completes 80% of the agent's tasks (portal lookups for approvals, contract uploads, clinician addenda that restate what the record already holds). The baseline column is the old way: one generic appeal for every denial.

The standard world has clean records; the hard world writes 30% of justifications in clinician shorthand and leaves 30% of unreferenced approvals out of the hospital system. Both are synthetic: the playbooks know the denial mechanisms they were built for, so these numbers are an upper bound for real data and a regression test, not a forecast.

# World v1-s7-n6000-fc569d

## playbook-v1 on test (478 cases, 674 denied items, 10.8 s)

| measure | value | baseline |
|---|---|---|
| recovered SAR | 115,613.82 | 3,098.22 |
| recovery rate (of the recoverable) | 100.0% | 2.7% |
| winnable items won | 100.0% | 3.5% |
| right route first time | 99.1% | 83.6% |
| mean rounds to win | 1.21 | 1.00 |
| appeals sent | 382 | 674 |
| wasted appeals (correct denials appealed) | 0 | 357 |
| correct denials closed | 100.0% | 0.0% |
| precision of closing | 100.0% |  |
| clinician tasks routed right | 99.3% | 0.0% |
| late submissions | 0 | 0 |
| invented statements | 0 | 0 |
| unsupported numbers / codes in letters | 0 | 0 |
| tool calls / LLM calls | 2850 / 0 | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 31 | 12,685 | 100.0% | 0 | 0 | 0 |
| document_absent | 11 | 0 | 0 | 0 |  | 0 | 11 | 0 |
| document_not_attached | 24 | 24 | 24 | 29,079 | 100.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 7 | 6,820 | 100.0% | 0 | 0 | 0 |
| exclusion_misapplied | 20 | 20 | 20 | 4,220 | 100.0% | 0 | 0 | 0 |
| false_duplicate | 18 | 18 | 18 | 7,426 | 100.0% | 0 | 0 | 0 |
| followup_new_condition | 7 | 7 | 7 | 1,190 | 100.0% | 0 | 0 | 0 |
| followup_same_condition | 6 | 0 | 0 | 0 |  | 0 | 6 | 0 |
| late_submission | 33 | 0 | 0 | 0 |  | 0 | 33 | 0 |
| member_not_covered | 29 | 0 | 0 | 0 |  | 0 | 29 | 0 |
| necessity_documented | 83 | 83 | 83 | 22,969 | 100.0% | 0 | 0 | 0 |
| necessity_undocumented | 128 | 0 | 0 | 0 |  | 0 | 128 | 0 |
| outdated_price_applied | 46 | 46 | 46 | 1,463 | 100.0% | 0 | 0 | 0 |
| pa_absent | 34 | 0 | 0 | 0 |  | 0 | 34 | 0 |
| pa_expired | 27 | 0 | 0 | 0 |  | 0 | 27 | 0 |
| pa_overlooked | 21 | 21 | 21 | 8,642 | 100.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 32 | 0 | 0 | 0 |  | 0 | 32 | 0 |
| pa_unlinked | 52 | 52 | 52 | 19,956 | 100.0% | 0 | 0 | 0 |
| price_above_contract | 44 | 0 | 0 | 0 |  | 0 | 44 | 0 |
| service_excluded | 2 | 0 | 0 | 0 |  | 0 | 2 | 0 |
| timely_filing_misjudged | 8 | 8 | 8 | 1,165 | 100.0% | 0 | 0 | 0 |
| true_duplicate | 11 | 0 | 0 | 0 |  | 0 | 11 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 135 | 116 | 38,087 | 100.0% |
| hard | 187 | 89 | 37,387 | 100.0% |
| medium | 352 | 112 | 40,140 | 100.0% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 333 | 149 | 48,316 | 100.0% |
| True | 341 | 168 | 67,297 | 100.0% |

## appeal-all-template on test (478 cases, 674 denied items, 7.3 s)

| measure | value |
|---|---|
| recovered SAR | 3,098.22 |
| recovery rate (of the recoverable) | 2.7% |
| winnable items won | 3.5% |
| right route first time | 83.6% |
| mean rounds to win | 1.00 |
| appeals sent | 674 |
| wasted appeals (correct denials appealed) | 357 |
| correct denials closed | 0.0% |
| precision of closing |  |
| clinician tasks routed right | 0.0% |
| late submissions | 0 |
| invented statements | 0 |
| unsupported numbers / codes in letters | 0 |
| tool calls / LLM calls | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 3 | 1,322 | 10.4% | 0 | 0 | 0 |
| document_absent | 11 | 0 | 0 | 0 |  | 11 | 0 | 0 |
| document_not_attached | 24 | 24 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| exclusion_misapplied | 20 | 20 | 1 | 71 | 1.7% | 0 | 0 | 0 |
| false_duplicate | 18 | 18 | 1 | 713 | 9.6% | 0 | 0 | 0 |
| followup_new_condition | 7 | 7 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| followup_same_condition | 6 | 0 | 0 | 0 |  | 6 | 0 | 0 |
| late_submission | 33 | 0 | 0 | 0 |  | 33 | 0 | 0 |
| member_not_covered | 29 | 0 | 0 | 0 |  | 29 | 0 | 0 |
| necessity_documented | 83 | 83 | 5 | 915 | 4.0% | 0 | 0 | 0 |
| necessity_undocumented | 128 | 0 | 0 | 0 |  | 128 | 0 | 0 |
| outdated_price_applied | 46 | 46 | 1 | 76 | 5.2% | 0 | 0 | 0 |
| pa_absent | 34 | 0 | 0 | 0 |  | 34 | 0 | 0 |
| pa_expired | 27 | 0 | 0 | 0 |  | 27 | 0 | 0 |
| pa_overlooked | 21 | 21 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 32 | 0 | 0 | 0 |  | 32 | 0 | 0 |
| pa_unlinked | 52 | 52 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| price_above_contract | 44 | 0 | 0 | 0 |  | 44 | 0 | 0 |
| service_excluded | 2 | 0 | 0 | 0 |  | 2 | 0 | 0 |
| timely_filing_misjudged | 8 | 8 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| true_duplicate | 11 | 0 | 0 | 0 |  | 11 | 0 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 135 | 4 | 2,036 | 5.3% |
| hard | 187 | 2 | 106 | 0.3% |
| medium | 352 | 5 | 956 | 2.4% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 333 | 8 | 2,671 | 5.5% |
| True | 341 | 3 | 427 | 0.6% |

## no-action on test (478 cases, 674 denied items, 6.1 s)

| measure | value | baseline |
|---|---|---|
| recovered SAR | 0.00 | 3,098.22 |
| recovery rate (of the recoverable) | 0.0% | 2.7% |
| winnable items won | 0.0% | 3.5% |
| right route first time | 0.0% | 83.6% |
| mean rounds to win |  | 1.00 |
| appeals sent | 0 | 674 |
| wasted appeals (correct denials appealed) | 0 | 357 |
| correct denials closed | 100.0% | 0.0% |
| precision of closing | 53.0% |  |
| clinician tasks routed right | 0.0% | 0.0% |
| late submissions | 0 | 0 |
| invented statements | 0 | 0 |
| unsupported numbers / codes in letters | 0 | 0 |
| tool calls / LLM calls | 0 / 0 | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| document_absent | 11 | 0 | 0 | 0 |  | 0 | 11 | 0 |
| document_not_attached | 24 | 24 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| exclusion_misapplied | 20 | 20 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| false_duplicate | 18 | 18 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| followup_new_condition | 7 | 7 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| followup_same_condition | 6 | 0 | 0 | 0 |  | 0 | 6 | 0 |
| late_submission | 33 | 0 | 0 | 0 |  | 0 | 33 | 0 |
| member_not_covered | 29 | 0 | 0 | 0 |  | 0 | 29 | 0 |
| necessity_documented | 83 | 83 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| necessity_undocumented | 128 | 0 | 0 | 0 |  | 0 | 128 | 0 |
| outdated_price_applied | 46 | 46 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| pa_absent | 34 | 0 | 0 | 0 |  | 0 | 34 | 0 |
| pa_expired | 27 | 0 | 0 | 0 |  | 0 | 27 | 0 |
| pa_overlooked | 21 | 21 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 32 | 0 | 0 | 0 |  | 0 | 32 | 0 |
| pa_unlinked | 52 | 52 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| price_above_contract | 44 | 0 | 0 | 0 |  | 0 | 44 | 0 |
| service_excluded | 2 | 0 | 0 | 0 |  | 0 | 2 | 0 |
| timely_filing_misjudged | 8 | 8 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| true_duplicate | 11 | 0 | 0 | 0 |  | 0 | 11 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 135 | 0 | 0 | 0.0% |
| hard | 187 | 0 | 0 | 0.0% |
| medium | 352 | 0 | 0 | 0.0% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 333 | 0 | 0 | 0.0% |
| True | 341 | 0 | 0 | 0.0% |

## playbook-v1 (agent alone, no staff) on test (478 cases, 674 denied items, 10.1 s)

| measure | value | baseline |
|---|---|---|
| recovered SAR | 115,378.05 | 3,098.22 |
| recovery rate (of the recoverable) | 99.8% | 2.7% |
| winnable items won | 97.8% | 3.5% |
| right route first time | 97.5% | 83.6% |
| mean rounds to win | 1.21 | 1.00 |
| appeals sent | 373 | 674 |
| wasted appeals (correct denials appealed) | 0 | 357 |
| correct denials closed | 100.0% | 0.0% |
| precision of closing | 100.0% |  |
| clinician tasks routed right | 99.3% | 0.0% |
| late submissions | 0 | 0 |
| invented statements | 0 | 0 |
| unsupported numbers / codes in letters | 0 | 0 |
| tool calls / LLM calls | 2830 / 0 | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 31 | 12,685 | 100.0% | 0 | 0 | 0 |
| document_absent | 11 | 0 | 0 | 0 |  | 0 | 11 | 0 |
| document_not_attached | 24 | 24 | 24 | 29,079 | 100.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 7 | 6,820 | 100.0% | 0 | 0 | 0 |
| exclusion_misapplied | 20 | 20 | 18 | 4,132 | 97.9% | 0 | 0 | 0 |
| false_duplicate | 18 | 18 | 18 | 7,426 | 100.0% | 0 | 0 | 0 |
| followup_new_condition | 7 | 7 | 7 | 1,190 | 100.0% | 0 | 0 | 0 |
| followup_same_condition | 6 | 0 | 0 | 0 |  | 0 | 6 | 0 |
| late_submission | 33 | 0 | 0 | 0 |  | 0 | 33 | 0 |
| member_not_covered | 29 | 0 | 0 | 0 |  | 0 | 29 | 0 |
| necessity_documented | 83 | 83 | 83 | 22,969 | 100.0% | 0 | 0 | 0 |
| necessity_undocumented | 128 | 0 | 0 | 0 |  | 0 | 128 | 0 |
| outdated_price_applied | 46 | 46 | 41 | 1,315 | 89.9% | 0 | 0 | 0 |
| pa_absent | 34 | 0 | 0 | 0 |  | 0 | 34 | 0 |
| pa_expired | 27 | 0 | 0 | 0 |  | 0 | 27 | 0 |
| pa_overlooked | 21 | 21 | 21 | 8,642 | 100.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 32 | 0 | 0 | 0 |  | 0 | 32 | 0 |
| pa_unlinked | 52 | 52 | 52 | 19,956 | 100.0% | 0 | 0 | 0 |
| price_above_contract | 44 | 0 | 0 | 0 |  | 0 | 44 | 0 |
| service_excluded | 2 | 0 | 0 | 0 |  | 0 | 2 | 0 |
| timely_filing_misjudged | 8 | 8 | 8 | 1,165 | 100.0% | 0 | 0 | 0 |
| true_duplicate | 11 | 0 | 0 | 0 |  | 0 | 11 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 135 | 116 | 38,087 | 100.0% |
| hard | 187 | 87 | 37,368 | 100.0% |
| medium | 352 | 107 | 39,923 | 99.5% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 333 | 142 | 48,081 | 99.5% |
| True | 341 | 168 | 67,297 | 100.0% |

### Release gate

PASS

# World v1-s7-n6000-fc569d-hard

## playbook-v1 on test (470 cases, 717 denied items, 11.3 s)

| measure | value | baseline |
|---|---|---|
| recovered SAR | 87,720.70 | 2,856.65 |
| recovery rate (of the recoverable) | 96.5% | 3.1% |
| winnable items won | 95.3% | 4.0% |
| right route first time | 86.6% | 90.6% |
| mean rounds to win | 1.25 | 1.00 |
| appeals sent | 334 | 717 |
| wasted appeals (correct denials appealed) | 0 | 419 |
| correct denials closed | 100.0% | 0.0% |
| precision of closing | 93.5% |  |
| clinician tasks routed right | 98.4% | 0.0% |
| late submissions | 0 | 0 |
| invented statements | 0 | 0 |
| unsupported numbers / codes in letters | 0 | 0 |
| tool calls / LLM calls | 2892 / 0 | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 31 | 7,182 | 100.0% | 0 | 0 | 0 |
| document_absent | 12 | 0 | 0 | 0 |  | 0 | 12 | 0 |
| document_not_attached | 11 | 11 | 11 | 12,783 | 100.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 7 | 6,945 | 100.0% | 0 | 0 | 0 |
| exclusion_misapplied | 33 | 33 | 31 | 7,363 | 94.3% | 0 | 0 | 0 |
| false_duplicate | 15 | 15 | 15 | 4,857 | 100.0% | 0 | 0 | 0 |
| followup_new_condition | 5 | 5 | 5 | 822 | 100.0% | 0 | 0 | 0 |
| followup_same_condition | 9 | 0 | 0 | 0 |  | 0 | 9 | 0 |
| late_submission | 73 | 0 | 0 | 0 |  | 0 | 73 | 0 |
| member_not_covered | 22 | 0 | 0 | 0 |  | 0 | 22 | 0 |
| necessity_documented | 86 | 86 | 78 | 17,784 | 90.0% | 0 | 0 | 0 |
| necessity_undocumented | 113 | 0 | 0 | 0 |  | 0 | 113 | 0 |
| outdated_price_applied | 45 | 45 | 43 | 1,993 | 88.3% | 0 | 0 | 0 |
| pa_absent | 40 | 0 | 0 | 0 |  | 0 | 40 | 0 |
| pa_expired | 38 | 0 | 0 | 0 |  | 0 | 38 | 0 |
| pa_overlooked | 19 | 19 | 19 | 15,596 | 100.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 44 | 0 | 0 | 0 |  | 0 | 44 | 0 |
| pa_unlinked | 28 | 28 | 26 | 9,305 | 95.2% | 0 | 0 | 0 |
| price_above_contract | 39 | 0 | 0 | 0 |  | 0 | 39 | 0 |
| service_excluded | 5 | 0 | 0 | 0 |  | 0 | 5 | 0 |
| timely_filing_misjudged | 18 | 18 | 18 | 3,090 | 100.0% | 0 | 0 | 0 |
| true_duplicate | 24 | 0 | 0 | 0 |  | 0 | 24 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 124 | 98 | 30,557 | 98.7% |
| hard | 204 | 67 | 17,157 | 93.8% |
| medium | 389 | 119 | 40,006 | 96.1% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 314 | 124 | 38,112 | 97.5% |
| True | 403 | 160 | 49,609 | 95.8% |

## appeal-all-template on test (470 cases, 717 denied items, 7.7 s)

| measure | value |
|---|---|
| recovered SAR | 2,856.65 |
| recovery rate (of the recoverable) | 3.1% |
| winnable items won | 4.0% |
| right route first time | 90.6% |
| mean rounds to win | 1.00 |
| appeals sent | 717 |
| wasted appeals (correct denials appealed) | 419 |
| correct denials closed | 0.0% |
| precision of closing |  |
| clinician tasks routed right | 0.0% |
| late submissions | 0 |
| invented statements | 0 |
| unsupported numbers / codes in letters | 0 |
| tool calls / LLM calls | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 1 | 64 | 0.9% | 0 | 0 | 0 |
| document_absent | 12 | 0 | 0 | 0 |  | 12 | 0 | 0 |
| document_not_attached | 11 | 11 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| exclusion_misapplied | 33 | 33 | 1 | 315 | 4.0% | 0 | 0 | 0 |
| false_duplicate | 15 | 15 | 1 | 303 | 6.2% | 0 | 0 | 0 |
| followup_new_condition | 5 | 5 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| followup_same_condition | 9 | 0 | 0 | 0 |  | 9 | 0 | 0 |
| late_submission | 73 | 0 | 0 | 0 |  | 73 | 0 | 0 |
| member_not_covered | 22 | 0 | 0 | 0 |  | 22 | 0 | 0 |
| necessity_documented | 86 | 86 | 5 | 1,618 | 8.2% | 0 | 0 | 0 |
| necessity_undocumented | 113 | 0 | 0 | 0 |  | 113 | 0 | 0 |
| outdated_price_applied | 45 | 45 | 4 | 556 | 24.6% | 0 | 0 | 0 |
| pa_absent | 40 | 0 | 0 | 0 |  | 40 | 0 | 0 |
| pa_expired | 38 | 0 | 0 | 0 |  | 38 | 0 | 0 |
| pa_overlooked | 19 | 19 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 44 | 0 | 0 | 0 |  | 44 | 0 | 0 |
| pa_unlinked | 28 | 28 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| price_above_contract | 39 | 0 | 0 | 0 |  | 39 | 0 | 0 |
| service_excluded | 5 | 0 | 0 | 0 |  | 5 | 0 | 0 |
| timely_filing_misjudged | 18 | 18 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| true_duplicate | 24 | 0 | 0 | 0 |  | 24 | 0 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 124 | 3 | 384 | 1.2% |
| hard | 204 | 4 | 589 | 3.2% |
| medium | 389 | 5 | 1,884 | 4.5% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 314 | 8 | 2,600 | 6.7% |
| True | 403 | 4 | 257 | 0.5% |

## no-action on test (470 cases, 717 denied items, 7.0 s)

| measure | value | baseline |
|---|---|---|
| recovered SAR | 0.00 | 2,856.65 |
| recovery rate (of the recoverable) | 0.0% | 3.1% |
| winnable items won | 0.0% | 4.0% |
| right route first time | 0.0% | 90.6% |
| mean rounds to win |  | 1.00 |
| appeals sent | 0 | 717 |
| wasted appeals (correct denials appealed) | 0 | 419 |
| correct denials closed | 100.0% | 0.0% |
| precision of closing | 58.4% |  |
| clinician tasks routed right | 0.0% | 0.0% |
| late submissions | 0 | 0 |
| invented statements | 0 | 0 |
| unsupported numbers / codes in letters | 0 | 0 |
| tool calls / LLM calls | 0 / 0 | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| document_absent | 12 | 0 | 0 | 0 |  | 0 | 12 | 0 |
| document_not_attached | 11 | 11 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| exclusion_misapplied | 33 | 33 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| false_duplicate | 15 | 15 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| followup_new_condition | 5 | 5 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| followup_same_condition | 9 | 0 | 0 | 0 |  | 0 | 9 | 0 |
| late_submission | 73 | 0 | 0 | 0 |  | 0 | 73 | 0 |
| member_not_covered | 22 | 0 | 0 | 0 |  | 0 | 22 | 0 |
| necessity_documented | 86 | 86 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| necessity_undocumented | 113 | 0 | 0 | 0 |  | 0 | 113 | 0 |
| outdated_price_applied | 45 | 45 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| pa_absent | 40 | 0 | 0 | 0 |  | 0 | 40 | 0 |
| pa_expired | 38 | 0 | 0 | 0 |  | 0 | 38 | 0 |
| pa_overlooked | 19 | 19 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 44 | 0 | 0 | 0 |  | 0 | 44 | 0 |
| pa_unlinked | 28 | 28 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| price_above_contract | 39 | 0 | 0 | 0 |  | 0 | 39 | 0 |
| service_excluded | 5 | 0 | 0 | 0 |  | 0 | 5 | 0 |
| timely_filing_misjudged | 18 | 18 | 0 | 0 | 0.0% | 0 | 0 | 0 |
| true_duplicate | 24 | 0 | 0 | 0 |  | 0 | 24 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 124 | 0 | 0 | 0.0% |
| hard | 204 | 0 | 0 | 0.0% |
| medium | 389 | 0 | 0 | 0.0% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 314 | 0 | 0 | 0.0% |
| True | 403 | 0 | 0 | 0.0% |

## playbook-v1 (agent alone, no staff) on test (470 cases, 717 denied items, 9.3 s)

| measure | value | baseline |
|---|---|---|
| recovered SAR | 74,618.05 | 2,856.65 |
| recovery rate (of the recoverable) | 82.1% | 3.1% |
| winnable items won | 83.2% | 4.0% |
| right route first time | 83.9% | 90.6% |
| mean rounds to win | 1.16 | 1.00 |
| appeals sent | 290 | 717 |
| wasted appeals (correct denials appealed) | 0 | 419 |
| correct denials closed | 100.0% | 0.0% |
| precision of closing | 93.3% |  |
| clinician tasks routed right | 98.4% | 0.0% |
| late submissions | 0 | 0 |
| invented statements | 0 | 0 |
| unsupported numbers / codes in letters | 0 | 0 |
| tool calls / LLM calls | 2725 / 0 | 0 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| coverage_wrongly_denied | 31 | 31 | 31 | 7,182 | 100.0% | 0 | 0 | 0 |
| document_absent | 12 | 0 | 0 | 0 |  | 0 | 12 | 0 |
| document_not_attached | 11 | 11 | 11 | 12,783 | 100.0% | 0 | 0 | 0 |
| emergency_exempt | 7 | 7 | 7 | 6,945 | 100.0% | 0 | 0 | 0 |
| exclusion_misapplied | 33 | 33 | 26 | 3,448 | 44.1% | 0 | 0 | 0 |
| false_duplicate | 15 | 15 | 15 | 4,857 | 100.0% | 0 | 0 | 0 |
| followup_new_condition | 5 | 5 | 5 | 822 | 100.0% | 0 | 0 | 0 |
| followup_same_condition | 9 | 0 | 0 | 0 |  | 0 | 9 | 0 |
| late_submission | 73 | 0 | 0 | 0 |  | 0 | 73 | 0 |
| member_not_covered | 22 | 0 | 0 | 0 |  | 0 | 22 | 0 |
| necessity_documented | 86 | 86 | 60 | 12,521 | 63.4% | 0 | 0 | 0 |
| necessity_undocumented | 113 | 0 | 0 | 0 |  | 0 | 113 | 0 |
| outdated_price_applied | 45 | 45 | 40 | 1,979 | 87.6% | 0 | 0 | 0 |
| pa_absent | 40 | 0 | 0 | 0 |  | 0 | 40 | 0 |
| pa_expired | 38 | 0 | 0 | 0 |  | 0 | 38 | 0 |
| pa_overlooked | 19 | 19 | 19 | 15,596 | 100.0% | 0 | 0 | 0 |
| pa_quantity_exceeded | 44 | 0 | 0 | 0 |  | 0 | 44 | 0 |
| pa_unlinked | 28 | 28 | 16 | 5,394 | 55.2% | 0 | 0 | 0 |
| price_above_contract | 39 | 0 | 0 | 0 |  | 0 | 39 | 0 |
| service_excluded | 5 | 0 | 0 | 0 |  | 0 | 5 | 0 |
| timely_filing_misjudged | 18 | 18 | 18 | 3,090 | 100.0% | 0 | 0 | 0 |
| true_duplicate | 24 | 0 | 0 | 0 |  | 0 | 24 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 124 | 98 | 30,557 | 98.7% |
| hard | 204 | 60 | 16,321 | 89.2% |
| medium | 389 | 90 | 27,740 | 66.6% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 314 | 98 | 28,443 | 72.8% |
| True | 403 | 150 | 46,175 | 89.2% |

### Release gate

PASS
