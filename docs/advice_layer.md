# Advice layer (Auditor)

For each flagged line the drawer shows the standard steps at once, and, when a language model is configured, advice
worded by the model. The model never decides anything: it words the evidence the system already produced.

```
stored line -> build_evidence -> Gemini writes JSON -> verifier -> (judge) -> cache -> drawer
                    |                                      |
                    +---- standard steps (templates) <-----+  any failure falls back here
```

* **Evidence** (`rcm/advice/evidence.py`): service, payer, department, reason code and its official name, fired rules,
  the model's factors split into *changeable* (diagnosis present, documentation, quantity, price) and *context*
  (payer, service history). No amount, age, diagnosis, complaint, patient or member id. The set of keys is fixed by a test.
* **Writer prompt** (`rcm/advice/prompt.py`): use only the evidence, advisory tone, JSON only. Change it together with
  `PROMPT_VERSION` so cached advice is not reused.
* **Verifier** (`rcm/advice/verifier.py`): shape and length, language (Arabic must be Arabic), no number or CHI code
  that is not in the evidence, no promise about the insurer's decision, no links or contact details.
* **Judge** (`RCM_LLM_JUDGE=true`, default): a second call must answer `grounded: true`; anything else is a veto.
* **Cache** (`advice_cache` table, per tenant): one entry per evidence hash, language, model and prompt version.
* **Fallback**: no key, a network error, a rate limit, a failed check or a judge veto all return the standard steps.
  `GET /v1/batches/{id}/lines/{row}/advice` says which one was used (`source`, `fallback_reason`).

## Turning it on

Set `RCM_GEMINI_API_KEY` (and optionally `RCM_LLM_MODEL`, default `gemini-2.5-flash`) for the `api` service.
Without the key nothing is sent anywhere.

Data sent to the model: payer name, department, service name and code, reason code, rule messages, factor labels.
Check the provider's terms for the plan you use: free tiers may let the provider use prompts to improve its products,
and a hospital may need the processing to stay inside the country (PDPL). The switch to a local model is
one class implementing `LlmClient.generate_json`.
