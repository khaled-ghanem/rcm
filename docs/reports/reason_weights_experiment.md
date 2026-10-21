# Reason model class weights

| weight power | accuracy | macro-F1 | shown share | accuracy when shown | verdict vs none |
|---|---|---|---|---|---|
| 0.0 | 0.751 | 0.443 | 0.908 | 0.790 | - |
| 0.5 | 0.695 | 0.468 | 0.732 | 0.840 | accept |
| 1.0 | 0.661 | 0.452 | 0.684 | 0.842 | reject |

Per family recall (all lines, not only shown ones):

| family | power 0.0 | power 0.5 | power 1.0 |
|---|---|---|---|
| AD | P 0.52 / R 0.20 | P 0.38 / R 0.27 | P 0.35 / R 0.27 |
| BE | P 0.50 / R 0.47 | P 0.40 / R 0.58 | P 0.36 / R 0.60 |
| CV | P 0.46 / R 0.20 | P 0.38 / R 0.36 | P 0.37 / R 0.37 |
| MN | P 0.81 / R 0.95 | P 0.88 / R 0.81 | P 0.88 / R 0.75 |
| SE | P 0.44 / R 0.22 | P 0.30 / R 0.41 | P 0.26 / R 0.42 |
