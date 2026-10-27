# Dictation evaluation: fine-tuned (saudi_rcm_qwen_gguf)

Samples: 18 (synthetic). Mean time per dictation: 62.5 s.

| check | result |
|---|---|
| missing sections left "Not documented" (fabrication test) | 1.0 |
| dictated sections filled | 0.889 |
| facts kept (numbers, drugs, doses) | 1.0 |
| ICD-10-AM: a stated diagnosis is the first suggestion | 0.5 |
| ICD-10-AM: stated diagnoses in the top 3 | 0.444 |
| documentation gaps found | 0.667 |
| verifier flags | boilerplate_removed 7, not_english 5, unsupported_number 9 |
