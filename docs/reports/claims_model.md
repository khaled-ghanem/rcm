# Claims denial model 20261023-042719

Trained on world `v1-s7-n6000-fc569d` (16166 items; test split 4804 items, cut rate 14.0%). Heads see only mechanism columns (claims/context.py); P(cut) = 1 - product of (1 - head risk). Synthetic labels: these numbers show the architecture learns the mechanisms, not how well it will do on a client's claims; retrain on the client's answered claims.

| head | columns | provenance | train denials | test denials | test ROC-AUC | test PR-AUC |
|---|---|---|---|---|---|---|
| authorization | pa_needed, pa_linked, pa_unlinked, pa_expired, pa_qty_short, emergency, has_pa_category | synthetic | 463 | 173 | 0.9646 | 0.8005 |
| billing | price_known, price_ratio, price_changed | synthetic | 177 | 90 | 0.894 | 0.3805 |
| coverage | member_covered, excluded, not_covered_rate | synthetic | 200 | 82 | 0.7352 | 0.4166 |
| administrative | days_left_to_file, filing_window_known, duplicate_same_day, repeat_within_days, followup_within_window | synthetic | 253 | 83 | 0.9248 | 0.8056 |
| documentation | required_docs_missing, required_docs_count | synthetic | 109 | 35 | 0.8761 | 0.668 |
| necessity | mn_rate, justified_in_attachments, justified_in_record, pa_linked, emergency | synthetic + transferred (mn_rate from history) | 509 | 211 | 0.8564 | 0.4322 |

| model | test ROC-AUC | test PR-AUC |
|---|---|---|
| decomposed (heads combined) | 0.8641 | 0.7067 |
| one model on every column | 0.8837 | 0.7165 |

Scrubber high-severity flags on test: precision 0.8704, recall 0.319, 5.1% of items flagged.

Payer errors (a wrong denial of a clean claim) are random in the world, so no head can predict them; that is the ceiling the numbers stay under.
