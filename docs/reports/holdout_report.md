# Hold-out evaluation

Model version: `20261023-034236-02599f7`. Small cells (< 20 lines) are hidden.

## valid
Lines: 319,483. Cut rate: 0.255. Alerted share: 0.151.
| pr_auc | pr_auc_95ci | roc_auc | ece | brier | recall_at_p70 | recall_p70_95ci | lift_top_decile |
|---|---|---|---|---|---|---|---|
| 0.683 | 0.678 to 0.688 | 0.828 | 0.018 | 0.131 | 0.509 | 0.500 to 0.518 | 3.277 |

Baseline (smoothed cut rate per service):

| pr_auc | roc_auc | recall_at_p70 |
|---|---|---|
| 0.490 | 0.715 | 0.130 |

Calibration:

| bin | n | mean_pred | observed |
|---|---|---|---|
| 0 | 130010 | 0.059 | 0.070 |
| 1 | 68368 | 0.141 | 0.164 |
| 2 | 36222 | 0.242 | 0.267 |
| 3 | 20826 | 0.349 | 0.375 |
| 4 | 19399 | 0.447 | 0.480 |
| 5 | 7387 | 0.556 | 0.568 |
| 6 | 10277 | 0.633 | 0.658 |
| 7 | 9495 | 0.759 | 0.765 |
| 8 | 5834 | 0.852 | 0.857 |
| 9 | 11665 | 0.951 | 0.943 |

Alert policy by model:

| model | alerts_per_1000 | precision | recall | money_share | net_benefit_per_1000 | n |
|---|---|---|---|---|---|---|
| full | 146.492 | 0.748 | 0.465 | 0.523 | 35313.759 | 235610 |
| no_clinical | 164.272 | 0.740 | 0.395 | 0.508 | 46821.211 | 83873 |

Reference checks (unseen names, implausible values) against what really happened:

| check | n | share | cut_rate_flagged | cut_rate_unflagged |
|---|---|---|---|---|
| novel_department | 125 | 0.000 | 0.336 | 0.255 |
| novel_service | 2894 | 0.009 | 0.480 | 0.253 |
| implausible_unit_price | 1265 | 0.004 | 0.318 | 0.254 |
| implausible_qty | 319 | 0.001 | 0.545 | 0.254 |
| novel_any | 3000 | 0.009 | 0.476 | 0.252 |
| outlier_any | 1582 | 0.005 | 0.363 | 0.254 |

Partial lines: 6,278. Why they were partial (diagnostic, not a feature):

| quantity_cut | amount_only | unknown |
|---|---|---|
| 0.595 | 0.377 | 0.028 |

By service category (counts):

| service_category | amount_only | quantity_cut | unknown |
|---|---|---|---|
| INVESTIGATIONS | 422 | 35 | 6 |
| OTHER PROCEDURES | 905 | 570 | 30 |
| PHARMACY | 1040 | 3133 | 137 |

PR-AUC by month (stability over time):

| event_month | n | pr_auc |
|---|---|---|
| 2025-11 | 105112 | 0.691 |
| 2025-12 | 107643 | 0.697 |
| 2026-01 | 106728 | 0.663 |

By payer:

| payer | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| AL RAJHI | 22239 | 0.247 | 0.231 | 0.541 | 2.187 | 1570 | 0.708 |
| ARABIAN SHIELD | 7526 | 0.195 | 0.174 | 0.529 | 2.705 | 528 | 0.703 |
| ARAMCO | 20429 | 0.134 | 0.150 | 0.534 | 3.968 | 1282 | 0.704 |
| ASICO | 10138 | 0.176 | 0.147 | 0.554 | 3.142 | 668 | 0.753 |
| AXA | 514 | 0.251 | 0.266 | 0.536 | 2.137 | 78 | 0.538 |
| BUPA | 111040 | 0.228 | 0.218 | 0.651 | 2.853 | 15260 | 0.715 |
| GLOBEMED | 3682 | 0.126 | 0.164 | 0.298 | 2.368 | 41 | 0.439 |
| GOSI | 4986 | 0.034 | 0.035 | 0.113 | 3.301 | 3 | 0.000 |
| GULF INSURANCE GROUP | 649 | 0.210 | 0.206 | 0.488 | 2.330 | 66 | 0.652 |
| GULF UNION | 762 | 0.294 | 0.189 | 0.604 | 2.056 | 50 | 0.800 |
| MEDGULF | 41679 | 0.204 | 0.193 | 0.579 | 2.841 | 4850 | 0.664 |
| MOH | 2777 | 0.027 | 0.084 | 0.451 | 16.703 | 54 | 0.426 |
| SAUDI ARABIAN COOPERATIVE | 220 | 0.495 | 0.373 | 0.766 | 1.547 | 76 | 0.750 |
| SAUDI NEXTCARE | 94 | 0.511 | 0.349 | 0.903 | 1.769 | 28 | 0.964 |
| TAWUNIYA | 82433 | 0.395 | 0.351 | 0.789 | 1.997 | 23507 | 0.789 |
| TOTAL CARE | 9475 | 0.198 | 0.206 | 0.464 | 2.340 | 198 | 0.869 |
| TRADE UNION | 833 | 0.236 | 0.151 | 0.438 | 1.853 | 33 | 0.545 |

By service_category:

| service_category | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| INVESTIGATIONS | 148691 | 0.301 | 0.267 | 0.742 | 2.465 | 28568 | 0.779 |
| OTHER PROCEDURES | 60167 | 0.211 | 0.204 | 0.546 | 2.593 | 6674 | 0.641 |
| PHARMACY | 110625 | 0.216 | 0.216 | 0.630 | 2.917 | 13051 | 0.724 |

By event_month:

| event_month | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| 2025-11 | 105112 | 0.242 | 0.237 | 0.691 | 2.858 | 15707 | 0.740 |
| 2025-12 | 107643 | 0.260 | 0.234 | 0.697 | 2.683 | 15958 | 0.770 |
| 2026-01 | 106728 | 0.262 | 0.242 | 0.663 | 2.531 | 16628 | 0.727 |

By model_used:

| model_used | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| full | 235610 | 0.236 | 0.229 | 0.688 | 2.921 | 34515 | 0.748 |
| no_clinical | 83873 | 0.308 | 0.261 | 0.668 | 2.169 | 13778 | 0.740 |

By clinical_quality:

| clinical_quality | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| missing_fields | 83873 | 0.308 | 0.261 | 0.668 | 2.169 | 13778 | 0.740 |
| ok | 235610 | 0.236 | 0.229 | 0.688 | 2.921 | 34515 | 0.748 |

## test_no_clinical
Lines: 189,162. Cut rate: 0.266. Alerted share: 0.146.
| pr_auc | pr_auc_95ci | roc_auc | ece | brier | recall_at_p70 | recall_p70_95ci | lift_top_decile |
|---|---|---|---|---|---|---|---|
| 0.648 | 0.641 to 0.654 | 0.802 | 0.025 | 0.144 | 0.438 | 0.424 to 0.452 | 3.004 |

Baseline (smoothed cut rate per service):

| pr_auc | roc_auc | recall_at_p70 |
|---|---|---|
| 0.463 | 0.687 | 0.077 |

Calibration:

| bin | n | mean_pred | observed |
|---|---|---|---|
| 0 | 68698 | 0.061 | 0.084 |
| 1 | 44333 | 0.140 | 0.169 |
| 2 | 24267 | 0.245 | 0.274 |
| 3 | 13419 | 0.347 | 0.384 |
| 4 | 11617 | 0.446 | 0.480 |
| 5 | 6059 | 0.561 | 0.559 |
| 6 | 5569 | 0.637 | 0.643 |
| 7 | 6126 | 0.760 | 0.735 |
| 8 | 2607 | 0.847 | 0.842 |
| 9 | 6467 | 0.947 | 0.924 |

Alert policy by model:

| model | alerts_per_1000 | precision | recall | money_share | net_benefit_per_1000 | n |
|---|---|---|---|---|---|---|
| no_clinical | 146.192 | 0.724 | 0.398 | 0.519 | 43977.918 | 189162 |

Reference checks (unseen names, implausible values) against what really happened:

| check | n | share | cut_rate_flagged | cut_rate_unflagged |
|---|---|---|---|---|
| novel_payer | 134 | 0.001 | 0.269 | 0.266 |
| novel_department | 185 | 0.001 | 0.395 | 0.266 |
| novel_service | 2576 | 0.014 | 0.446 | 0.263 |
| implausible_unit_price | 2031 | 0.011 | 0.250 | 0.266 |
| implausible_qty | 214 | 0.001 | 0.598 | 0.265 |
| novel_any | 2847 | 0.015 | 0.434 | 0.263 |
| outlier_any | 2243 | 0.012 | 0.283 | 0.266 |

Partial lines: 4,131. Why they were partial (diagnostic, not a feature):

| quantity_cut | amount_only | unknown |
|---|---|---|
| 0.679 | 0.298 | 0.023 |

By service category (counts):

| service_category | amount_only | quantity_cut | unknown |
|---|---|---|---|
| INVESTIGATIONS | 23 | 18 | 1 |
| OTHER PROCEDURES | 567 | 336 | 19 |
| PHARMACY | 642 | 2452 | 73 |

PR-AUC by month (stability over time):

| event_month | n | pr_auc |
|---|---|---|
| 2026-02 | 100840 | 0.660 |
| 2026-03 | 88322 | 0.635 |

By payer:

| payer | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| AL RAJHI | 13442 | 0.263 | 0.244 | 0.520 | 1.975 | 1062 | 0.657 |
| ARABIAN SHIELD | 4666 | 0.183 | 0.176 | 0.503 | 2.746 | 329 | 0.717 |
| ARAMCO | 10528 | 0.163 | 0.172 | 0.534 | 3.274 | 739 | 0.694 |
| ASICO | 6019 | 0.187 | 0.155 | 0.508 | 2.710 | 427 | 0.644 |
| AXA | 173 | 0.139 | 0.238 | 0.357 | 2.574 | 8 | 0.625 |
| BUPA | 63204 | 0.232 | 0.231 | 0.600 | 2.591 | 8797 | 0.661 |
| GLOBEMED | 2407 | 0.122 | 0.191 | 0.222 | 1.827 | 57 | 0.281 |
| GOSI | 2914 | 0.038 | 0.042 | 0.088 | 2.283 | 2 | 0.500 |
| GULF INSURANCE GROUP | 297 | 0.165 | 0.229 | 0.445 | 2.700 | 23 | 0.565 |
| GULF UNION | 619 | 0.244 | 0.248 | 0.609 | 2.496 | 107 | 0.636 |
| MEDGULF | 24564 | 0.208 | 0.207 | 0.550 | 2.638 | 2798 | 0.641 |
| MOH | 3954 | 0.024 | 0.077 | 0.227 | 9.335 | 69 | 0.319 |
| SAUDI ARABIAN AIRLINES | 128 | 0.281 | 0.254 | 0.446 | 1.584 | 11 | 0.545 |
| SAUDI ARABIAN COOPERATIVE | 193 | 0.358 | 0.348 | 0.659 | 1.843 | 52 | 0.635 |
| SAUDI NEXTCARE | 66 | 0.242 | 0.330 | 0.275 | 1.136 | 17 | 0.176 |
| TAWUNIYA | 45111 | 0.429 | 0.355 | 0.778 | 1.814 | 12724 | 0.799 |
| TOTAL CARE | 10552 | 0.286 | 0.218 | 0.533 | 1.864 | 418 | 0.809 |
| TRADE UNION | 318 | 0.230 | 0.159 | 0.350 | 1.526 | 14 | 0.500 |

By service_category:

| service_category | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| INVESTIGATIONS | 90156 | 0.298 | 0.258 | 0.718 | 2.414 | 15665 | 0.776 |
| OTHER PROCEDURES | 34455 | 0.230 | 0.225 | 0.524 | 2.277 | 4279 | 0.605 |
| PHARMACY | 64551 | 0.241 | 0.235 | 0.581 | 2.414 | 7710 | 0.684 |

By event_month:

| event_month | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| 2026-02 | 100840 | 0.265 | 0.244 | 0.660 | 2.488 | 14841 | 0.737 |
| 2026-03 | 88322 | 0.267 | 0.244 | 0.635 | 2.379 | 12813 | 0.709 |

By model_used:

| model_used | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| no_clinical | 189162 | 0.266 | 0.244 | 0.648 | 2.437 | 27654 | 0.724 |

By clinical_quality:

| clinical_quality | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| defect_month | 189162 | 0.266 | 0.244 | 0.648 | 2.437 | 27654 | 0.724 |

## Reason family model (cut lines the line itself can explain, valid months)

| history_dependent_share_of_coded_cuts | n | accuracy | macro_f1 | log_loss | majority_class | majority_accuracy | reported_share | accuracy_when_reported | code_accuracy | code_reported_share | code_accuracy_when_reported |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.172 | 56634 | 0.696 | 0.470 | 0.817 | MN | 0.701 | 0.736 | 0.839 | 0.680 | 0.755 | 0.816 |

History-dependent codes are 0.172 of the cut lines that carry a CHI code. The model never trains on them (they need the member's earlier visits or spend), so the line-level model can explain at most the rest.

Share of cut lines by reason group:

| medical_necessity | coverage_billing_admin | history_dependent | free_text_only | documentation | no_reason |
|---|---|---|---|---|---|
| 0.488 | 0.154 | 0.145 | 0.135 | 0.054 | 0.024 |

Per family:

| family | precision | recall | f1 | support |
|---|---|---|---|---|
| AD | 0.392 | 0.277 | 0.325 | 1391 |
| BE | 0.403 | 0.585 | 0.477 | 5078 |
| CV | 0.378 | 0.351 | 0.364 | 6079 |
| MN | 0.878 | 0.809 | 0.842 | 39721 |
| SE | 0.297 | 0.408 | 0.344 | 4365 |

Sub-codes: a code gets its own class with at least 300 training lines, the rest of its family is '<FAMILY>-other'. A code is shown to users only when its own probability reaches the reporting threshold (accuracy when shown: 0.816, share of lines where a code is shown: 0.755).

Per sub-code:

| code | precision | recall | f1 | support |
|---|---|---|---|---|
| AD-1-4 | 0.264 | 0.408 | 0.321 | 169 |
| AD-1-5 | 0.355 | 0.241 | 0.287 | 295 |
| AD-2-3 | 0.048 | 0.020 | 0.029 | 98 |
| AD-3-7 | 0.503 | 0.444 | 0.472 | 338 |
| AD-other | 0.210 | 0.108 | 0.143 | 491 |
| BE-1-2 | 0.330 | 0.552 | 0.413 | 766 |
| BE-1-3 | 0.333 | 0.587 | 0.425 | 2924 |
| BE-1-4 | 0.010 | 0.012 | 0.011 | 82 |
| BE-1-6 | 0.579 | 0.390 | 0.466 | 1198 |
| BE-other | 0.343 | 0.111 | 0.168 | 108 |
| CV-1-1 | 0.252 | 0.194 | 0.220 | 1024 |
| CV-1-3 | 0.242 | 0.207 | 0.223 | 435 |
| CV-1-4 | 0.392 | 0.277 | 0.325 | 3261 |
| CV-1-5 | 0.004 | 0.025 | 0.007 | 80 |
| CV-4-1 | 0.436 | 0.296 | 0.353 | 368 |
| CV-4-10 | 0.216 | 0.319 | 0.257 | 138 |
| CV-4-3 | 0.478 | 0.786 | 0.595 | 70 |
| CV-4-5 | 0.077 | 0.129 | 0.096 | 85 |
| CV-4-9 | 0.490 | 0.482 | 0.486 | 421 |
| CV-other | 0.292 | 0.178 | 0.221 | 197 |
| MN-1-1 | 0.861 | 0.836 | 0.849 | 39486 |
| MN-1-2 | 0.000 | 0.000 | 0.000 | 235 |
| SE-1-2 | 0.265 | 0.287 | 0.275 | 2059 |
| SE-1-5 | 0.024 | 0.050 | 0.033 | 441 |
| SE-1-6 | 0.148 | 0.174 | 0.160 | 1060 |
| SE-1-8 | 0.124 | 0.087 | 0.102 | 241 |
| SE-1-9 | 0.238 | 0.041 | 0.070 | 490 |
| SE-other | 0.750 | 0.243 | 0.367 | 74 |
