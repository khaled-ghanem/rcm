# Local language model candidates (2026-11-17)

`ml/evaluate_dictation.py --every-scenario 3` (18 synthetic dictations), each model behind the same llama.cpp server
image the demo runs (`ghcr.io/ggml-org/llama.cpp:server`), Q4_K_M, 12 CPU threads, context 8192, thinking off
(`chat_template_kwargs.enable_thinking=false`), with the ICD-10-AM search of this branch.

| check | Qwen2.5-7B-Instruct (served) | Qwen3.5-4B | Qwen3.5-9B |
|---|---|---|---|
| missing sections left "Not documented" (fabrication test) | 1.0 | 1.0 | 1.0 |
| dictated sections filled | **1.0** | 0.611 | 0.889 |
| facts kept (numbers, drugs, doses) | **1.0** | 0.685 | 0.889 |
| forms that came back empty (the model failed or timed out) | **0** | 5 | 2 |
| documentation gaps found | 0.667 | **0.889** | 0.722 |
| ICD-10-AM: a stated diagnosis is the first suggestion | 0.833 | 0.833 | 0.833 |
| ICD-10-AM: stated diagnoses in the top 3 | 1.0 | 1.0 | 1.0 |
| verifier flags | 0 | 2 | 0 |
| mean seconds per dictation (CPU) | **59.9** | 138.8 | 196.4 |

Qwen3.5-9B on all 54 dictations: facts kept 0.843, sections filled 0.833, 11 unsupported numbers removed by the
verifier, 204 s each.

Reading: on CPU the Qwen2.5-7B model stays. The Qwen3.5 models are slower on CPU despite the smaller 4B, and their
empty forms are failures (answers past the 300 s timeout), which the release order counts first (facts kept,
completeness). Qwen3.5 is to be measured again on a GPU (L4), where its hybrid attention runs on the kernels it was
built for; Qwen3.5-9B Q4_K_M (5.7 GB) does not fit the demo's 5 GB model container. Both licences are Apache 2.0.
