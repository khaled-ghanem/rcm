# Supervised text model experiment

- valid lines with the text scores: 73.7%
- PR-AUC 0.6855 -> 0.6880 (delta +0.0025, 95% CI +0.0015 to +0.0034)
- recall at precision 0.7: 0.503 -> 0.506 (delta +0.004)
- recall inside `key_available` (n=55,513): 0.497 -> 0.504 (delta +0.007)
- recall inside `history_dependent` (n=11,782): 0.281 -> 0.282 (delta +0.000)
- recall inside `mn_cuts` (n=39,721): 0.606 -> 0.610 (delta +0.004)

Text scores alone (no other feature):
- valid_rows_with_text: 0.7375
- base_rate_cut: 0.2546
- pr_auc_cut_score_alone: 0.4888
- base_rate_cut_where_text: 0.2356
- pr_auc_mn_score_on_mn: 0.3368
- base_rate_mn: 0.1255

**Verdict: statistically positive but too small to justify the extra model**

Scores of the fit rows are out-of-fold (time blocks, requests kept whole); calib and valid rows are scored by a model fitted on all fit rows. Rules: accept on overall PR-AUC gain >= 0.003, or on medical-necessity recall gain >= 0.02 with the overall PR-AUC not lower by more than 0.002.