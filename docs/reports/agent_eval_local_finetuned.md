# Recovery agent evaluation (split test)

Every case of the split is handled for up to 3 rounds against the simulated payer (`rcm/recovery_agent/evaluation/payer.py`), which refuses a first complete appeal with some probability, so persistence and escalation count. Between rounds the hospital team completes 80% of the agent's tasks (portal lookups for approvals, contract uploads, clinician addenda that restate what the record already holds). The baseline column is the old way: one generic appeal for every denial.

The standard world has clean records; the hard world writes 30% of justifications in clinician shorthand and leaves 30% of unreferenced approvals out of the hospital system. Both are synthetic: the playbooks know the denial mechanisms they were built for, so these numbers are an upper bound for real data and a regression test, not a forecast.

# World v1-s7-n6000-fc569d-hard

## playbook-v1 on test (10 cases, 13 denied items, 4.0 s)

| measure | value |
|---|---|
| recovered SAR | 941.06 |
| recovery rate (of the recoverable) | 98.7% |
| winnable items won | 75.0% |
| right route first time | 25.0% |
| mean rounds to win | 2.00 |
| appeals sent | 4 |
| wasted appeals (correct denials appealed) | 0 |
| correct denials closed | 100.0% |
| precision of closing | 72.7% |
| clinician tasks routed right | 100.0% |
| late submissions | 0 |
| invented statements | 0 |
| unsupported numbers / codes in letters | 0 |
| tool calls / LLM calls | 44 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| necessity_documented | 4 | 4 | 3 | 941 | 98.7% | 0 | 0 | 0 |
| necessity_undocumented | 5 | 0 | 0 | 0 |  | 0 | 5 | 0 |
| pa_absent | 1 | 0 | 0 | 0 |  | 0 | 1 | 0 |
| pa_expired | 2 | 0 | 0 | 0 |  | 0 | 2 | 0 |
| pa_quantity_exceeded | 1 | 0 | 0 | 0 |  | 0 | 1 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 1 | 0 | 0 |  |
| hard | 3 | 2 | 139 | 100.0% |
| medium | 9 | 1 | 802 | 98.5% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 8 | 1 | 109 | 90.1% |
| True | 5 | 2 | 832 | 100.0% |

## hybrid-v1 on test (10 cases, 13 denied items, 1112.4 s)

| measure | value |
|---|---|
| recovered SAR | 941.06 |
| recovery rate (of the recoverable) | 98.7% |
| winnable items won | 75.0% |
| right route first time | 25.0% |
| mean rounds to win | 2.00 |
| appeals sent | 4 |
| wasted appeals (correct denials appealed) | 0 |
| correct denials closed | 100.0% |
| precision of closing | 72.7% |
| clinician tasks routed right | 100.0% |
| late submissions | 0 |
| invented statements | 0 |
| unsupported numbers / codes in letters | 0 |
| tool calls / LLM calls | 44 / 17 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| necessity_documented | 4 | 4 | 3 | 941 | 98.7% | 0 | 0 | 0 |
| necessity_undocumented | 5 | 0 | 0 | 0 |  | 0 | 5 | 0 |
| pa_absent | 1 | 0 | 0 | 0 |  | 0 | 1 | 0 |
| pa_expired | 2 | 0 | 0 | 0 |  | 0 | 2 | 0 |
| pa_quantity_exceeded | 1 | 0 | 0 | 0 |  | 0 | 1 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 1 | 0 | 0 |  |
| hard | 3 | 2 | 139 | 100.0% |
| medium | 9 | 1 | 802 | 98.5% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 8 | 1 | 109 | 90.1% |
| True | 5 | 2 | 832 | 100.0% |

## playbook-v1 (agent alone, no staff) on test (10 cases, 13 denied items, 3.7 s)

| measure | value |
|---|---|
| recovered SAR | 29.55 |
| recovery rate (of the recoverable) | 3.1% |
| winnable items won | 25.0% |
| right route first time | 25.0% |
| mean rounds to win | 1.00 |
| appeals sent | 1 |
| wasted appeals (correct denials appealed) | 0 |
| correct denials closed | 100.0% |
| precision of closing | 72.7% |
| clinician tasks routed right | 100.0% |
| late submissions | 0 |
| invented statements | 0 |
| unsupported numbers / codes in letters | 0 |
| tool calls / LLM calls | 28 / 0 |

| mechanism | items | recoverable | won | recovered SAR | recovery rate | wasted appeals | closed right | invented |
|---|---|---|---|---|---|---|---|---|
| necessity_documented | 4 | 4 | 1 | 30 | 3.1% | 0 | 0 | 0 |
| necessity_undocumented | 5 | 0 | 0 | 0 |  | 0 | 5 | 0 |
| pa_absent | 1 | 0 | 0 | 0 |  | 0 | 1 | 0 |
| pa_expired | 2 | 0 | 0 | 0 |  | 0 | 2 | 0 |
| pa_quantity_exceeded | 1 | 0 | 0 | 0 |  | 0 | 1 | 0 |

| difficulty | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| easy | 1 | 0 | 0 |  |
| hard | 3 | 1 | 30 | 21.2% |
| medium | 9 | 0 | 0 | 0.0% |

| contract on file | items | won | recovered SAR | recovery rate |
|---|---|---|---|---|
| False | 8 | 0 | 0 | 0.0% |
| True | 5 | 1 | 30 | 3.5% |
