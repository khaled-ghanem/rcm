# Alert threshold trade-off: no_clinical

Cost settings: alert cost 5.0 SAR, recovery rate 0.5, alert-share cap 25%. Thresholds are chosen on calibration data, then measured on data they never saw.

A stricter target gives fewer, more reliable alerts and catches less. Net benefit is the expected money recovered minus the cost of the reviews, per 1000 lines.

| target precision | partition | lines | p_cut_min | precision | recall | alerts / 1000 | money share | net benefit / 1000 (SAR) |
|---|---|---|---|---|---|---|---|---|
| 0.65 | valid | 83,873 | 0.43 | 69.0% | 47.6% | 212.46 | 59.6% | 53,997.58 |
| 0.65 | test_no_clinical | 189,162 | 0.43 | 67.2% | 47.5% | 187.82 | 60.4% | 50,255.86 |
| 0.70 | valid | 83,873 | 0.46 | 73.5% | 40.5% | 169.69 | 51.6% | 47,637.23 |
| 0.70 | test_no_clinical | 189,162 | 0.46 | 72.0% | 40.5% | 149.46 | 52.4% | 44,336.67 |
| 0.75 | valid | 83,873 | 0.58 | 77.1% | 35.3% | 140.98 | 46.6% | 43,241.52 |
| 0.75 | test_no_clinical | 189,162 | 0.58 | 75.7% | 35.3% | 123.95 | 46.9% | 39,990.55 |

A p_cut_min of 1.01 means the calibration data never reached that precision: nothing would be alerted.
