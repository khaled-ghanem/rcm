# Hold-out evaluation

Model version: `20261012-184656-5382762`. Small cells (< 20 lines) are hidden.

## valid
Lines: 319,483. Cut rate: 0.255. Alerted share: 0.148.
| pr_auc | pr_auc_95ci | roc_auc | ece | brier | recall_at_p70 | recall_p70_95ci | lift_top_decile |
|---|---|---|---|---|---|---|---|
| 0.683 | 0.679 to 0.689 | 0.828 | 0.018 | 0.130 | 0.508 | 0.499 to 0.518 | 3.275 |

Baseline (smoothed cut rate per service):

| pr_auc | roc_auc | recall_at_p70 |
|---|---|---|
| 0.490 | 0.715 | 0.130 |

Calibration:

| bin | n | mean_pred | observed |
|---|---|---|---|
| 0 | 132833 | 0.059 | 0.071 |
| 1 | 66246 | 0.144 | 0.168 |
| 2 | 35335 | 0.241 | 0.265 |
| 3 | 19889 | 0.345 | 0.379 |
| 4 | 20380 | 0.442 | 0.471 |
| 5 | 8914 | 0.565 | 0.577 |
| 6 | 10255 | 0.655 | 0.670 |
| 7 | 7420 | 0.757 | 0.773 |
| 8 | 6258 | 0.844 | 0.851 |
| 9 | 11953 | 0.950 | 0.943 |

Alert policy by model:

| model | alerts_per_1000 | precision | recall | money_share | net_benefit_per_1000 | n |
|---|---|---|---|---|---|---|
| full | 142.180 | 0.757 | 0.457 | 0.505 | 34045.473 | 235610 |
| no_clinical | 163.986 | 0.740 | 0.394 | 0.508 | 46966.548 | 83873 |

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
| 2026-01 | 106728 | 0.664 |

By payer:

| payer | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| AL RAJHI | 22239 | 0.247 | 0.230 | 0.543 | 2.193 | 1577 | 0.707 |
| ARABIAN SHIELD | 7526 | 0.195 | 0.174 | 0.529 | 2.705 | 518 | 0.710 |
| ARAMCO | 20429 | 0.134 | 0.149 | 0.533 | 3.968 | 1181 | 0.725 |
| ASICO | 10138 | 0.176 | 0.146 | 0.552 | 3.132 | 685 | 0.736 |
| AXA | 514 | 0.251 | 0.265 | 0.529 | 2.108 | 62 | 0.597 |
| BUPA | 111040 | 0.228 | 0.219 | 0.652 | 2.858 | 14526 | 0.728 |
| GLOBEMED | 3682 | 0.126 | 0.162 | 0.298 | 2.365 | 184 | 0.435 |
| GOSI | 4986 | 0.034 | 0.036 | 0.108 | 3.174 | 9 | 0.333 |
| GULF INSURANCE GROUP | 649 | 0.210 | 0.203 | 0.507 | 2.418 | 56 | 0.732 |
| GULF UNION | 762 | 0.294 | 0.187 | 0.613 | 2.086 | 48 | 0.833 |
| MEDGULF | 41679 | 0.204 | 0.192 | 0.580 | 2.845 | 4436 | 0.685 |
| MOH | 2777 | 0.027 | 0.083 | 0.446 | 16.528 | 51 | 0.451 |
| NCCI | 166 | 0.289 | 0.255 | 0.864 | 2.989 | 31 | 0.903 |
| SAUDI ARABIAN COOPERATIVE | 220 | 0.495 | 0.370 | 0.757 | 1.528 | 73 | 0.740 |
| SAUDI NEXTCARE | 94 | 0.511 | 0.354 | 0.912 | 1.785 | 28 | 0.964 |
| TAWUNIYA | 82267 | 0.395 | 0.351 | 0.788 | 1.995 | 23563 | 0.787 |
| TOTAL CARE | 9475 | 0.198 | 0.206 | 0.464 | 2.339 | 196 | 0.867 |
| TRADE UNION | 833 | 0.236 | 0.151 | 0.440 | 1.860 | 28 | 0.607 |

By service_category:

| service_category | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| INVESTIGATIONS | 148691 | 0.301 | 0.267 | 0.743 | 2.467 | 28487 | 0.781 |
| OTHER PROCEDURES | 60167 | 0.211 | 0.203 | 0.547 | 2.595 | 6318 | 0.649 |
| PHARMACY | 110625 | 0.216 | 0.215 | 0.630 | 2.916 | 12448 | 0.737 |

By event_month:

| event_month | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| 2025-11 | 105112 | 0.242 | 0.237 | 0.691 | 2.859 | 15449 | 0.744 |
| 2025-12 | 107643 | 0.260 | 0.233 | 0.697 | 2.685 | 15587 | 0.778 |
| 2026-01 | 106728 | 0.262 | 0.241 | 0.664 | 2.532 | 16217 | 0.734 |

By model_used:

| model_used | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| full | 235610 | 0.236 | 0.229 | 0.688 | 2.922 | 33499 | 0.757 |
| no_clinical | 83873 | 0.308 | 0.261 | 0.668 | 2.170 | 13754 | 0.740 |

By clinical_quality:

| clinical_quality | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| missing_fields | 83873 | 0.308 | 0.261 | 0.668 | 2.170 | 13754 | 0.740 |
| ok | 235610 | 0.236 | 0.229 | 0.688 | 2.922 | 33499 | 0.757 |

## test_no_clinical
Lines: 189,162. Cut rate: 0.266. Alerted share: 0.145.
| pr_auc | pr_auc_95ci | roc_auc | ece | brier | recall_at_p70 | recall_p70_95ci | lift_top_decile |
|---|---|---|---|---|---|---|---|
| 0.648 | 0.641 to 0.654 | 0.802 | 0.025 | 0.144 | 0.438 | 0.424 to 0.452 | 3.006 |

Baseline (smoothed cut rate per service):

| pr_auc | roc_auc | recall_at_p70 |
|---|---|---|
| 0.463 | 0.687 | 0.077 |

Calibration:

| bin | n | mean_pred | observed |
|---|---|---|---|
| 0 | 66910 | 0.060 | 0.083 |
| 1 | 47265 | 0.141 | 0.170 |
| 2 | 20492 | 0.240 | 0.267 |
| 3 | 16522 | 0.340 | 0.377 |
| 4 | 11011 | 0.447 | 0.482 |
| 5 | 6332 | 0.564 | 0.561 |
| 6 | 6161 | 0.648 | 0.646 |
| 7 | 5386 | 0.761 | 0.741 |
| 8 | 2741 | 0.857 | 0.835 |
| 9 | 6342 | 0.946 | 0.928 |

Alert policy by model:

| model | alerts_per_1000 | precision | recall | money_share | net_benefit_per_1000 | n |
|---|---|---|---|---|---|---|
| no_clinical | 145.484 | 0.724 | 0.396 | 0.519 | 43988.876 | 189162 |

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
| 2026-02 | 100840 | 0.659 |
| 2026-03 | 88322 | 0.635 |

By payer:

| payer | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| AL RAJHI | 13442 | 0.263 | 0.242 | 0.518 | 1.970 | 1081 | 0.657 |
| ARABIAN SHIELD | 4666 | 0.183 | 0.176 | 0.508 | 2.771 | 314 | 0.729 |
| ARAMCO | 10528 | 0.163 | 0.172 | 0.532 | 3.260 | 723 | 0.690 |
| ASICO | 6019 | 0.187 | 0.154 | 0.509 | 2.715 | 402 | 0.662 |
| AXA | 173 | 0.139 | 0.243 | 0.353 | 2.543 | 10 | 0.600 |
| BUPA | 63204 | 0.232 | 0.231 | 0.600 | 2.590 | 8677 | 0.664 |
| GLOBEMED | 2407 | 0.122 | 0.188 | 0.215 | 1.769 | 167 | 0.228 |
| GOSI | 2914 | 0.038 | 0.042 | 0.095 | 2.478 | 7 | 0.143 |
| GULF INSURANCE GROUP | 297 | 0.165 | 0.231 | 0.440 | 2.666 | 26 | 0.577 |
| GULF UNION | 619 | 0.244 | 0.250 | 0.611 | 2.504 | 110 | 0.627 |
| MEDGULF | 24564 | 0.208 | 0.207 | 0.549 | 2.634 | 2860 | 0.640 |
| MOH | 3954 | 0.024 | 0.077 | 0.232 | 9.536 | 69 | 0.319 |
| SAUDI ARABIAN AIRLINES | 128 | 0.281 | 0.240 | 0.472 | 1.679 | 13 | 0.538 |
| SAUDI ARABIAN COOPERATIVE | 193 | 0.358 | 0.339 | 0.647 | 1.809 | 49 | 0.633 |
| SAUDI NEXTCARE | 66 | 0.242 | 0.331 | 0.279 | 1.152 | 17 | 0.176 |
| TAWUNIYA | 45111 | 0.429 | 0.354 | 0.778 | 1.815 | 12563 | 0.804 |
| TOTAL CARE | 10552 | 0.286 | 0.218 | 0.533 | 1.864 | 418 | 0.816 |
| TRADE UNION | 318 | 0.230 | 0.160 | 0.345 | 1.503 | 14 | 0.500 |

By service_category:

| service_category | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| INVESTIGATIONS | 90156 | 0.298 | 0.258 | 0.718 | 2.415 | 15636 | 0.775 |
| OTHER PROCEDURES | 34455 | 0.230 | 0.225 | 0.524 | 2.275 | 4212 | 0.606 |
| PHARMACY | 64551 | 0.241 | 0.234 | 0.580 | 2.412 | 7672 | 0.686 |

By event_month:

| event_month | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| 2026-02 | 100840 | 0.265 | 0.244 | 0.659 | 2.488 | 14783 | 0.736 |
| 2026-03 | 88322 | 0.267 | 0.244 | 0.635 | 2.380 | 12737 | 0.711 |

By model_used:

| model_used | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| no_clinical | 189162 | 0.266 | 0.244 | 0.648 | 2.437 | 27520 | 0.724 |

By clinical_quality:

| clinical_quality | n | cut_rate | mean_pred | pr_auc | lift | alerts | alert_precision |
|---|---|---|---|---|---|---|---|
| defect_month | 189162 | 0.266 | 0.244 | 0.648 | 2.437 | 27520 | 0.724 |

## Reason family model (cut lines the line itself can explain, valid months)

| history_dependent_share_of_coded_cuts | n | accuracy | macro_f1 | log_loss | majority_class | majority_accuracy | reported_share | accuracy_when_reported | code_accuracy | code_reported_share | code_accuracy_when_reported |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.172 | 56634 | 0.695 | 0.468 | 0.818 | MN | 0.701 | 0.732 | 0.840 | 0.679 | 0.891 | 0.727 |

History-dependent codes are 0.172 of the cut lines that carry a CHI code. The model never trains on them (they need the member's earlier visits or spend), so the line-level model can explain at most the rest.

Share of cut lines by reason group:

| medical_necessity | coverage_billing_admin | history_dependent | free_text_only | documentation | no_reason |
|---|---|---|---|---|---|
| 0.488 | 0.154 | 0.145 | 0.135 | 0.054 | 0.024 |

Per family:

| family | precision | recall | f1 | support |
|---|---|---|---|---|
| AD | 0.378 | 0.266 | 0.312 | 1391 |
| BE | 0.399 | 0.575 | 0.471 | 5078 |
| CV | 0.378 | 0.356 | 0.367 | 6079 |
| MN | 0.879 | 0.808 | 0.842 | 39721 |
| SE | 0.297 | 0.414 | 0.346 | 4365 |

Sub-codes: a code gets its own class with at least 300 training lines, the rest of its family is '<FAMILY>-other'. A code is shown to users only when its own probability reaches the reporting threshold (accuracy when shown: 0.727, share of lines where a code is shown: 0.891).

Per sub-code:

| code | precision | recall | f1 | support |
|---|---|---|---|---|
| AD-1-4 | 0.257 | 0.396 | 0.312 | 169 |
| AD-1-5 | 0.351 | 0.241 | 0.286 | 295 |
| AD-2-3 | 0.049 | 0.020 | 0.029 | 98 |
| AD-3-7 | 0.485 | 0.438 | 0.460 | 338 |
| AD-other | 0.199 | 0.096 | 0.129 | 491 |
| BE-1-2 | 0.330 | 0.550 | 0.412 | 766 |
| BE-1-3 | 0.329 | 0.580 | 0.420 | 2924 |
| BE-1-4 | 0.009 | 0.012 | 0.011 | 82 |
| BE-1-6 | 0.580 | 0.391 | 0.468 | 1198 |
| BE-other | 0.182 | 0.056 | 0.085 | 108 |
| CV-1-1 | 0.258 | 0.205 | 0.229 | 1024 |
| CV-1-3 | 0.255 | 0.223 | 0.238 | 435 |
| CV-1-4 | 0.390 | 0.271 | 0.320 | 3261 |
| CV-1-5 | 0.006 | 0.037 | 0.011 | 80 |
| CV-4-1 | 0.448 | 0.302 | 0.360 | 368 |
| CV-4-10 | 0.214 | 0.326 | 0.259 | 138 |
| CV-4-3 | 0.448 | 0.800 | 0.574 | 70 |
| CV-4-5 | 0.087 | 0.153 | 0.111 | 85 |
| CV-4-9 | 0.500 | 0.482 | 0.491 | 421 |
| CV-other | 0.291 | 0.173 | 0.217 | 197 |
| MN-1-1 | 0.862 | 0.836 | 0.849 | 39486 |
| MN-1-2 | 0.000 | 0.000 | 0.000 | 235 |
| SE-1-2 | 0.265 | 0.295 | 0.279 | 2059 |
| SE-1-5 | 0.024 | 0.050 | 0.032 | 441 |
| SE-1-6 | 0.149 | 0.173 | 0.160 | 1060 |
| SE-1-8 | 0.132 | 0.100 | 0.113 | 241 |
| SE-1-9 | 0.215 | 0.035 | 0.060 | 490 |
| SE-other | 0.760 | 0.257 | 0.384 | 74 |
