# The unified local model: one Qwen for the recovery agent, the advice and dictation

Decided with the user 2026-10-23: a local model instead of paid APIs, an external API only when named. Code:
`src/rcm/services/llm_engine.py`.

## How it runs

* `UnifiedRCMModelEngine` loads the GGUF once per process (`RCM_LLM_GGUF_PATH`, llama-cpp-python, calls serialized),
  or talks to a model server with the OpenAI chat API (`LOCAL_LLM_BASE_URL`: llama.cpp `llama-server` or vLLM). A JSON
  schema is passed as a grammar, so every answer parses.
* `LocalLlmClient` implements the existing `LlmClient.generate_json`, so the recovery agent (`HybridAgent`: reading
  records and remarks, polishing letters), the advice wording and dictation use it without change, and their
  verifiers (`recovery_agent/verify.py`, the advice verifier, `dictation/form.verify_form`) stay in front of every
  answer.
* `LLM_PROVIDER` (RCM_LLM_PROVIDER): `local_qwen` (default) | `anthropic` | `gemini` | `none`. `RCM_RECOVERY_LLM=auto`
  follows it; naming a provider there changes the agent only. No weights, no package and no server means no model:
  every task falls back to its rules and templates, as before.
* Tests never load a model (`tests/conftest.py` sets the provider to none).

## What the fine-tuned model is (from the Kaggle notebook)

* QLoRA (r 16) on `unsloth/Qwen2.5-7B-Instruct-bnb-4bit`, 180 steps of 8 examples (one pass over 1,500), merged and
  exported as Q4_K_M GGUF (4.4 GB).
* The training targets: 4 Arabic-English dictations repeated 25 times (100 rows); 800 MTS-Dialogue rows whose targets
  are placeholders ("Documented per clinical encounter.", "Ordered as clinically indicated.", chief complaint
  "Clinical encounter regarding ..."); 600 icd10-clinical-notes rows with "Targeted clinical examination performed."
  and "Diagnostic workup documented in clinical note." when the note says nothing of the kind. About 93% of the targets
  teach stock sentences, some of them false documentation; the system prompt also asked the HPI to be a "justification
  for NPHIES medical necessity". No held-out evaluation was run.
* Whisper is `openai/whisper-large-v3-turbo` converted to CTranslate2 float16, not trained.

What to train next time: faithful targets only ("Not documented" when a section is not dictated, never a filler),
real Saudi dictations (the measuring samples, `docs/data_requests.md` item 8) split into train / held-out, and the
evaluation below as the gate. A LoRA adapter per task on one base model keeps one model in memory.

## Measured (2026-10-24)

Dictation, 18 synthetic dictations (3 variants of every scenario; `ml/evaluate_dictation.py --every-scenario 3`), laptop
CPU with 12 threads. Reports: [dictation_eval_finetuned.md](reports/dictation_eval_finetuned.md),
[dictation_eval_base.md](reports/dictation_eval_base.md).

| check | fine-tuned (saudi_rcm_qwen_gguf) | base (Qwen2.5-7B-Instruct) |
|---|---|---|
| missing sections left "Not documented" (fabrication test, after the verifier) | 1.0 | 1.0 |
| dictated sections filled | 0.889 | 0.889 |
| facts kept (numbers, drugs, doses) | 1.0 | 1.0 |
| ICD-10-AM: a stated diagnosis is the first suggestion | 0.5 | 0.5 |
| ICD-10-AM: stated diagnoses in the top 3 | 0.444 | 0.389 |
| documentation gaps found | 0.667 | 0.667 |
| what the verifier had to remove or flag | 7 stock sentences, 5 non-English sections, 9 numbers not in the dictation | nothing |
| mean time per dictation | 62.5 s | 60.4 s |

The two score the same once the verifier has cleaned the fine-tune's output; the fine-tune needs that cleaning on
21 points of 18 dictations (the stock sentences it was trained on), the base model on none. Recommendation: serve the
base model, or retrain the fine-tune on faithful targets (above) and keep it only if it beats the base model here.

**Decision (2026-10-24, the owner):** the base model is served everywhere (`models/qwen2.5_7b_instruct_base_gguf/
Qwen2.5-7B-Instruct-Q4_K_M.gguf`, from `bartowski/Qwen2.5-7B-Instruct-GGUF`; settings default, both compose files,
`scripts/aws_sync.py`). The fine-tuned GGUF was deleted from this laptop, S3 and the EC2 instance; it stays only in the
owner's Hugging Face repository. A retrained fine-tune comes back only if it beats the base model on this evaluation.

Recovery agent with the local model (`ml/evaluate_agent.py`, the hard world's test split, 10 cases, 13 denied items):
the hybrid agent recovered the same SAR 941 (98.7% of the recoverable) as the rules alone, with either model, zero
invented statements and zero unsupported numbers; it made 17 model calls (fine-tuned 1,112 s, base 2,574 s on the
laptop). On this synthetic slice the model adds wording, not money: the playbooks already read these records. Reports:
[agent_eval_local_finetuned.md](reports/agent_eval_local_finetuned.md), [agent_eval_local_base.md](reports/agent_eval_local_base.md).

On the EC2 instance (2 vCPU, llama.cpp server, the fine-tuned GGUF, 2 threads): prompt 20 tokens/s, generation 2.2
tokens/s; one text dictation from upload to written form about 80 s (the page waits on a progress card). See
[aws.md](aws.md).
