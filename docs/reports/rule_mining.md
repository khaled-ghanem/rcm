# Rule mining report (target: y_cut)

## Shipped rules, measured on the validation split

| rule | action | on | lines | precision | lift | claimed |
|---|---|---|---|---|---|---|
| AD-DUP-SERVICE-IN-REQUEST | soft | yes | 2,809 | 0.525 | 2.06 | - |
| SE-NO-CLINICAL-DOCUMENTATION | soft | yes | 0 | 0.000 | 0.00 | - |
| AD-MISSING-FIELD | soft | yes | 382 | 0.277 | 1.09 | - |
| BE-INVALID-QUANTITY | soft | yes | 0 | 0.000 | 0.00 | - |
| BE-INVALID-AMOUNT | soft | yes | 0 | 0.000 | 0.00 | - |
| AD-DATE-INCONSISTENT | soft | yes | 0 | 0.000 | 0.00 | - |
| AD-ICD-FORMAT-INVALID | soft | yes | 14,592 | 0.181 | 0.71 | - |
| AD-REPEAT-SAME-DAY | soft | yes | 824 | 0.271 | 1.06 | - |
| CV-REPEAT-14D | soft | no | 9,289 | 0.203 | 0.80 | - |
| MN-PALLIATIVE-CARE | soft | yes | 0 | 0.000 | 0.00 | - |

## Candidates (803 found, 0 clear the hard bar)

Mined on fit+calib, measured on valid. Hard needs valid precision >= 0.98, support >= 200 and your approval.

| id | conditions | fit n | fit prec | valid n | valid prec | valid lower95 | hard? |
|---|---|---|---|---|---|---|---|
| CAND-001 | service_key=EFFERVIT C PLUS ZINC TABLET X 20 | 60 | 0.967 | 61 | 1.000 | 0.941 | soft |
| CAND-002 | payer=TAWUNIYA & department=INTERNAL MEDICINE & service_key=VITAMIN B12 CYANOCOBALAMINE | 541 | 0.957 | 183 | 0.967 | 0.930 | soft |
| CAND-003 | service_key=SEPTOFORT LOZENGES HONEY LEMON X 24 | 185 | 1.000 | 75 | 0.987 | 0.928 | soft |
| CAND-004 | payer=BUPA & service_key=MOUNJARO 2 5MG 0 5ML PREFILLED PEN X 4 TIRZEPATIDE | 149 | 0.993 | 49 | 1.000 | 0.927 | soft |
| CAND-005 | service_key=STROMEGA CAP X 30 | 143 | 0.664 | 46 | 1.000 | 0.923 | soft |
| CAND-006 | service_key=MOUNJARO 2 5MG 0 5ML PREFILLED PEN X 4 TIRZEPATIDE | 267 | 0.989 | 90 | 0.978 | 0.923 | soft |
| CAND-007 | payer=BUPA & service_key=JP OMEGA 3 SOFTGEL CAPSULES X 30 | 166 | 0.886 | 68 | 0.985 | 0.921 | soft |
| CAND-008 | payer=TAWUNIYA & department=INTERNAL MEDICINE & service_key=VITAMIN D 25 HYDROXY CHOLECALCIFEROL | 1,249 | 0.932 | 341 | 0.944 | 0.915 | soft |
| CAND-009 | payer=TOTAL CARE & department=EMERGENCY & service_key=ADOL 500MG CAPLETS X 24 | 56 | 0.946 | 38 | 1.000 | 0.908 | soft |
| CAND-010 | payer=BUPA & department=INTERNAL MEDICINE & service_key=MOUNJARO 2 5MG 0 5ML PREFILLED PEN X 4 TIRZEPATIDE | 113 | 0.991 | 34 | 1.000 | 0.898 | soft |
| CAND-011 | payer=TAWUNIYA & service_key=VITAMIN B12 CYANOCOBALAMINE | 1,582 | 0.922 | 488 | 0.922 | 0.895 | soft |
| CAND-012 | service_key=UREA L CREAM 10 5 100GM X 1 UREA LACTIC ACID | 120 | 0.933 | 32 | 1.000 | 0.893 | soft |
| CAND-013 | payer=BUPA & department=INTERNAL MEDICINE & service_key=FREE STYLE LIBRE GLUCOSE MONITORING SYSTEM SENSOR X 1 | 146 | 0.973 | 32 | 1.000 | 0.893 | soft |
| CAND-014 | payer=TAWUNIYA & department=DERMATOLOGY & service_key=VITAMIN D 25 HYDROXY CHOLECALCIFEROL | 127 | 0.976 | 47 | 0.979 | 0.889 | soft |
| CAND-015 | payer=BUPA & service_key=THERMOMETER PIC VERDO FAMILY | 54 | 1.000 | 30 | 1.000 | 0.886 | soft |
| CAND-016 | service_key=URECARE 20 CREAM 50 ML | 117 | 0.949 | 30 | 1.000 | 0.886 | soft |
| CAND-017 | payer=TAWUNIYA & department=FAMILY MEDICINE & service_key=VITAMIN B12 CYANOCOBALAMINE | 217 | 0.972 | 60 | 0.967 | 0.886 | soft |
| CAND-018 | service_key=LACTOSAT COCAO POWDER 2GM SACHET X 30 | 157 | 0.866 | 59 | 0.966 | 0.885 | soft |
| CAND-019 | service_key=EFFERVIT C TABLET X 20 | 182 | 0.962 | 58 | 0.966 | 0.883 | soft |
| CAND-020 | payer=TAWUNIYA & service_key=ZINC SERUM | 278 | 0.932 | 106 | 0.943 | 0.882 | soft |
| CAND-021 | service_key=BIOGAIA PROBIOTIC ORAL DROPS 5ML X 1 | 62 | 0.968 | 28 | 1.000 | 0.879 | soft |
| CAND-022 | payer=BUPA & service_key=OSELTA 75MG CAPSULE X 10 | 108 | 0.954 | 80 | 0.950 | 0.878 | soft |
| CAND-023 | payer=TAWUNIYA & service_key=ORTHOSIS | 178 | 0.848 | 55 | 0.964 | 0.877 | soft |
| CAND-024 | payer=TAWUNIYA & service_key=VITAMIN D 1 25 DIHYDROXYCHOLICALCIFEROL | 109 | 0.853 | 27 | 1.000 | 0.875 | soft |
| CAND-025 | payer=TAWUNIYA & department=FAMILY MEDICINE DEPT & service_key=VITAMIN D 25 HYDROXY CHOLECALCIFEROL | 300 | 0.937 | 88 | 0.943 | 0.874 | soft |
| CAND-026 | payer=BUPA & service_key=MOUNJARO 5MG 0 5ML PREFILLED PEN X 4 TIRZEPATIDE | 92 | 1.000 | 26 | 1.000 | 0.871 | soft |
| CAND-027 | service_key=PRIORIN N CAP X 90 | 76 | 0.934 | 26 | 1.000 | 0.871 | soft |
| CAND-028 | payer=BUPA & service_key=FREE STYLE LIBRE GLUCOSE MONITORING SYSTEM SENSOR X 1 | 208 | 0.957 | 52 | 0.962 | 0.870 | soft |
| CAND-029 | payer=TAWUNIYA & department=JEDDAH ENDOCRAINOLOGY & service_key=VITAMIN B12 CYANOCOBALAMINE | 131 | 0.931 | 52 | 0.962 | 0.870 | soft |
| CAND-030 | payer=TAWUNIYA & service_key=VITAMIN D 25 HYDROXY CHOLECALCIFEROL | 3,790 | 0.903 | 1,114 | 0.890 | 0.870 | soft |
