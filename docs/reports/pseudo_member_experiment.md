# Pseudo member key experiment


## proposed (company, grade, age, department)

- key coverage: 66.4%; keys: 164,542; requests per key median 1.0, p95 6.0
- valid rows that have the feature: 46.6%
- PR-AUC 0.6855 -> 0.6868 (delta +0.0013, 95% CI +0.0005 to +0.0019)
- recall at precision 0.7: 0.503 -> 0.504 (delta +0.001)
- recall at the precision-0.7 operating point, key_available lines (n=31,093): 0.465 -> 0.474 (delta +0.009)
- recall at the precision-0.7 operating point, history_dependent lines (n=11,782): 0.281 -> 0.286 (delta +0.004)
- WARNING: the key cannot be built in 2026-02, 2026-03 (key coverage under 5%). Age is empty in those months, so the feature would not work on current data.
- verdict: statistically positive but too small to justify a history store

Key coverage by month:

| month | lines | key coverage |
|---|---|---|
| 2025-01 | 122,194 | 76.8% |
| 2025-02 | 119,862 | 76.2% |
| 2025-03 | 93,422 | 73.9% |
| 2025-04 | 128,041 | 76.6% |
| 2025-05 | 133,347 | 77.4% |
| 2025-06 | 110,223 | 78.4% |
| 2025-07 | 138,931 | 76.9% |
| 2025-08 | 128,071 | 76.8% |
| 2025-09 | 125,847 | 74.4% |
| 2025-10 | 127,274 | 75.0% |
| 2025-11 | 124,329 | 73.8% |
| 2025-12 | 130,066 | 73.3% |
| 2026-01 | 128,072 | 73.7% |
| 2026-02 | 119,929 | 0.0% |
| 2026-03 | 102,965 | 0.0% |
| 2026-04 | 559 | 0.0% |
| 2026-05 | 9 | 11.1% |

## plus policy id

- key coverage: 47.6%; keys: 124,365; requests per key median 1.0, p95 6.0
- valid rows that have the feature: 30.6%
- PR-AUC 0.6855 -> 0.6861 (delta +0.0005, 95% CI -0.0001 to +0.0011)
- recall at precision 0.7: 0.503 -> 0.503 (delta +0.001)
- recall at the precision-0.7 operating point, key_available lines (n=21,250): 0.468 -> 0.479 (delta +0.011)
- recall at the precision-0.7 operating point, history_dependent lines (n=11,782): 0.281 -> 0.284 (delta +0.003)
- WARNING: the key cannot be built in 2026-02, 2026-03 (key coverage under 5%). Age is empty in those months, so the feature would not work on current data.
- verdict: not shown to help on the later months

Key coverage by month:

| month | lines | key coverage |
|---|---|---|
| 2025-01 | 122,194 | 54.8% |
| 2025-02 | 119,862 | 55.7% |
| 2025-03 | 93,422 | 53.1% |
| 2025-04 | 128,041 | 55.6% |
| 2025-05 | 133,347 | 55.3% |
| 2025-06 | 110,223 | 56.7% |
| 2025-07 | 138,931 | 57.0% |
| 2025-08 | 128,071 | 56.6% |
| 2025-09 | 125,847 | 55.2% |
| 2025-10 | 127,274 | 52.7% |
| 2025-11 | 124,329 | 50.7% |
| 2025-12 | 130,066 | 50.3% |
| 2026-01 | 128,072 | 50.6% |
| 2026-02 | 119,929 | 0.0% |
| 2026-03 | 102,965 | 0.0% |
| 2026-04 | 559 | 0.0% |
| 2026-05 | 9 | 0.0% |
