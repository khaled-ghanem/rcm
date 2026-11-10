# Prior-auth denial prediction (the Auditor)

For each service line of a prior-authorization request, the Auditor predicts whether the payer will approve,
partly approve or reject it, and why: a traffic light (green, yellow, red, grey) with an explanation, next
steps and an Excel result. Advisory only: the payer decides, and the output is never an authorization.

It is served as an API for hospital systems (`POST /v1/score`) in profiles `prior_auth` and `suite`; the batch
files run in `suite` only. Words are defined in [DOMAIN.md](../DOMAIN.md).

## The raw export and the one normalizer

- The export has 22 `RAW_COLUMNS`: VisitDateTime, CategoryName (payer), CompanyName, Grade,
  DoctorDepartmentName, ServiceCategory, SubRequest, SubRequestFollowupFrequency, ServiceCode, ServiceName,
  ServiceDate, RequestQuantity, RequestAmount, ApprovedQuantity, ApprovedAmount, LastStatus,
  LastApprovalDateTime, LastApprovalStaffRemarks, rejection_reason, ICDCODE, ChiefComplains, Age. Optional
  patient id columns: PatientID, MRN, FileNo and variants (`member_key.PATIENT_ID_COLUMNS`).
- `clean_claims` in `src/rcm/data/claims_parser.py` is the only normalization path (training, API, Excel,
  adapters; `src/rcm/adapters/canonical.py` turns API JSON into the raw layout).
- Dates: the order is detected from parts above 12; a mixed file raises `DateOrderError`. Serving forces MDY.
- Payers: ordered `PAYER_RULES` regexes give canonical names (NCCI = TAWUNIYA, keeping the staff-policy
  signal); `PAYER_TYPES` marks government and internal accounts.
- Text columns are upper-cased (`INVESTIGATIONS`, `PHARMACY`): rule values must match the cleaned text.
- Service identity: a canonical name (initialisms, `SERVICE_ALIASES`), then `service_key` through the learned
  `service_code_map` (ServiceCode to its most frequent canonical name), saved with each model and reused.
- Keys: `request_key` = request group + "|" + visit time; `event_dt` = service date, else visit date.
- Outcome: approved_full, approved_partial, rejected or unknown, from the status, else from the amounts.
- Reason groups for cut lines: history_dependent, medical_necessity, documentation, coverage_billing_admin,
  free_text_only, no_reason.
- `exclude_reason`: unknown_outcome, non_insurance, internal_payer, status_amount_conflict, stale_denial,
  stale_text. `train_eligible` is true when it is empty.
- Clinical defect months: a month whose ICD fill rate is below half the median has its clinical columns
  blanked. Serving sets `trust_clinical=True`.
- Splits: train, valid (the last 3 healthy months), test_no_clinical (defect months), dropped (small edge
  months). `dataset.make_partitions`: fit = train without its last month; calib = the last train month (early
  stopping, calibration, thresholds). Valid and test are for evaluation only; tuning never sees valid.
- `LEAKY_COLUMNS` (the payer's answer and everything derived from it) are never features or rule fields;
  `schema.assert_no_leakage` enforces it.

## Features

- `src/rcm/features/spec.py` is the single list (`FeatureSpec`: name, kind, group, sources). Groups: core,
  clinical, request, price, target_enc, text. The full model uses all but text; the no-clinical model uses
  core, request and price.
- `FeaturePipeline`: rare categories (under 50) become OTHER; target encoding is 5-fold out-of-fold by request
  with smoothing 50. Its saved `signature` changes with the spec, and the models must then be retrained.
- Add a feature: `FeatureSpec` rows, a `@register_block` block in `src/rcm/features/blocks/`, and
  `FEATURE_LABELS` in `src/rcm/explain/strings_en.py` and `strings_ar.py`.
- Text features and pseudo-member history are not used: their gain is too small
  (docs/reports/text_experiment.md, docs/reports/pseudo_member_experiment.md).

## Models

- Two binary LightGBM heads per model, `cut` and `reject`, bagged over seeds 42 to 46 with early stopping on
  calib; isotonic calibration; p_approved = 1 - p_cut, p_partial = p_cut - p_reject.
- Two models: `full` and `no_clinical`. `predict.route_lines` uses the full model only for a line with a
  diagnosis or complaint text and no defect month (`clinical_quality` ok, missing_fields, defect_month).
- Thresholds (`src/rcm/models/thresholds.py`): `p_cut_min` is the larger of the precision floor and the alert
  share cap; payers with at least 1,000 calib lines can get a stricter `payer_p_cut_min` (1.01 = never alert).
- Alert when p_cut >= threshold and recovery_rate x p_cut x amount > alert_cost_sar and the amount is at least
  the floor. Costs in `ml/configs/costs.yaml`: min_precision_yellow 0.7, max_alert_share 0.25, alert cost 5
  SAR, recovery rate 0.5. These two levers set the trade-off (docs/reports/threshold_tradeoff.md).
- Reference profile (`reference_profile.json`): names seen at least 5 times, 99.9% unit-price and quantity
  limits per service, an amount cap of 150,000 SAR, service to category, internal payers' approval rates.
  Implausible lines get p_cut + (1 - p_cut) x `RCM_OUTLIER_CUT_BOOST` (0.25), a documented heuristic.
- Reason model (`reason.py`): multiclass LightGBM on cut lines; sub-codes with at least 300 lines get a class,
  the rest "<FAMILY>-other". A family is shown only above its calib precision of 0.6, a code above 0.5. It is
  asked only for flagged, assessed lines where no soft or hard rule fired.
- Registry: `models/registry/<full|no_clinical|reason|claims>/<version>/` with boosters, calibrators, feature
  pipeline, thresholds, costs, metrics, metadata, service code map and reference profile; `aliases.json`
  (latest, production, candidate, previous_production). Version `YYYYMMDD-HHMMSS-<gitsha>`. Git-ignored.
- The hold-out numbers are in docs/reports/holdout_report.md; a synthetic tenant is shown these real hold-out
  numbers (`src/rcm/models/measured.py`), never a back-test on drawn answers.

### Per-hospital models

- Aliases `candidate@<tenant>`, `production@<tenant>`, `previous_production@<tenant>`
  (`src/rcm/models/tenant_models.py`). `ScoringService.models_for` keeps up to `RCM_TENANT_MODELS_MAX` (2)
  sets loaded; if a hospital's model fails to load the general model serves.
- Gate: at least 5,000 held-out lines, PR-AUC gain of at least 0.01, ECE at most 0.05, and no more than 0.01
  worse than the general model. Train with `python ml/train_tenant.py --tenant X --raw history.csv
  [--promote]` or from the owner console (one at a time, a low-priority child process).

## Scoring path

`ScoringService` (`src/rcm/models/service.py`) is the one scoring path.

1. `prepare`: `clean_claims` (MDY, service map, trusted clinical) -> name mapping (a saved alias, else a
   formatting-only match; similar names are only suggested) -> file checks (`chk_*`) -> national checks ->
   repeat features, merged with the tenant's member history when a tenant is given.
2. `score_clean`: the payers' PA thresholds -> reference checks -> Predictor -> outlier penalty -> alert flags
   -> the tenant's rules -> `decision.compose` -> reason family.
3. Entry points: `score_request` (API), `score_frame` (batch), `mapping_report` (names pre-check). `reload()`
   swaps models only after a successful load.

The composer (`src/rcm/decision/composer.py`):

| Condition | Light |
|---|---|
| Any hard rule | red |
| Model alert, soft or hard rule, or outlier | yellow |
| Unseen payer or service, or internal payer | not assessed (grey), unless a rule or outlier fires |
| Internal payer with past approval below 0.90 | yellow |
| Otherwise | green |

Info rules appear only in `rules_fired`. Borderline = |p_cut - threshold| <= 0.05. Confidence is low for the
no-clinical model, missing fields or a new name; otherwise high or medium by distance from the threshold.

## Rules

`src/rcm/rules/` (engine, operators, store, measure, mining).

- A rule: id (starting with its family), title and message in English and Arabic, family MN, SE, CV, BE or AD,
  action hard, soft or info, optional chi_code, `when: {all: [{field, op, value}]}`, optional `scope` (payers,
  effective dates), `pack` (national, payer, learned, custom), `source`, `validation`.
- Operators: eq, ne, in, not_in, gt, gte, lt, lte, is_true, is_false, is_null, not_null, contains, has_token.
- Hard needs measured precision >= 0.98 on >= 200 lines; info never changes the light. Fields must exist in
  the prepared frame and not be leaky (`GET /v1/admin/rules/meta` lists them).
- Rules are per tenant in the database. `rules/rules.yaml` only seeds a tenant on first use (enabled rules
  active, others paused); rules added to the file later arrive as drafts. `rules/candidates.yaml` (mined) is
  never loaded. If the store fails, scoring falls back to the YAML file and logs the error type.
- Lifecycle per version: draft -> measured -> approved -> active <-> paused, retire; a `validation` rule may
  be approved from draft. Editing a measured version opens a new version; activation retires the old one.
  Every change writes `rule_events`; the newest id is the tenant's rule revision and cache key.
- Measurement (`measure.py`, background) runs on the valid months of `RCM_HISTORY_PATH`. Baseline: model
  alerts, outliers and the tenant's other active soft and hard rules. Stored: support, precision, Wilson low,
  lift, overlap and added lines, simulation, by payer and department. Verdicts: never_fires, redundant,
  note_only, warning_ok, hard_eligible. Measure a new rule's overlap with model alerts, not only its
  precision.
- National pack (`src/rcm/data/national_checks.py`): PA category, request total, payer PA threshold,
  `pa_not_required` (false when the payer has no threshold), SBS code validity (from 2026-01-01).
- API: `/v1/admin/rules` (list, meta, detail, create, draft, measure, approve, activate, pause, retire; 409
  `lifecycle`). Web: `/admin/rules`, `/admin/payers`.

Rules in `rules/rules.yaml` (no hard rule exists):

| Rule | Action | State and reason |
|---|---|---|
| AD-DUP-SERVICE-IN-REQUEST | soft | active; measured "note only" (open question) |
| AD-MISSING-FIELD | soft | active; measured "note only" (open question) |
| SE-NO-CLINICAL-DOCUMENTATION | soft | disabled: precision 0.34, mostly re-flags model alerts |
| BE-INVALID-QUANTITY, BE-INVALID-AMOUNT, AD-DATE-INCONSISTENT | soft | active; rarely fire on exports |
| AD-ICD-FORMAT-INVALID | info | lift 0.71 (docs/reports/rule_mining.md) |
| AD-REPEAT-SAME-DAY | info | re-measure with real patient ids |
| CV-REPEAT-14D | soft | disabled: lift 0.80 with the pseudo key |
| MN-PALLIATIVE-CARE | soft | active |
| AD-PA-NOT-REQUIRED | info | national, validation |
| AD-SBS-NOT-ACTIVE | soft | national, validation |

Coverage of the 71 NPHIES codes by rule, model, reference data or missing data is in
[reports/rule_coverage.md](../reports/rule_coverage.md) (section D regenerated by `make coverage-doc`). `make
mine-rules` rewrites candidates and docs/reports/rule_mining.md.

### Cross-request rules

`member_events` keeps (HMAC member, service, date, HMAC request) per tenant for `RCM_MEMBER_HISTORY_DAYS`
(120; 0 keeps none). Without a patient id a pseudo key (company, grade, age, department) is used and marked.
`GET/DELETE /v1/admin/member-history` (admin).

## Batches

- `POST /v1/batches?lang=&kind=audit|adjudicated&site_id=` (operator, 202), at most 50 MB and 500,000 rows.
  Required columns: VisitDateTime, CategoryName, ServiceCategory, SubRequest, ServiceCode, ServiceDate,
  RequestQuantity, RequestAmount. `read_upload` blanks the payer's answer columns unless kept on purpose. A
  file is adjudicated when at least half its lines carry a status (see [insights.md](insights.md)).
- Files go through `src/rcm/batch/storage.py` (encrypted with the data key); the input is removed when the
  batch ends. Mode inline (background task) or queue (`make worker`): queued -> claimed -> running -> done or
  failed; stale running batches are requeued after 30 minutes.
- Outputs: `<id>_result.xlsx` (original columns plus `RCM_*` columns, formula-injection sanitized, localized
  sheets and columns, summary and unmapped-names sheets), `<id>_summary.json`, `<id>_lines.parquet` (texts in
  both languages).
- Worklist (`src/rcm/batch/worklist.py`): lines grouped by request; issues documentation, price, duplicate,
  no_pa, data, review; risk high, mid or skip; marks done or dismissed with a reason code (`worklist_marks`).
- Routes: `GET /v1/batches`, `/{id}`, `/{id}/result`, `/{id}/summary`, `/{id}/lines`, `/{id}/requests`; `PUT
  /{id}/marks`. Web: `/prior-auth`, `/prior-auth/worklist`, `/prior-auth/live`, `/batches/:id`.

## Advice and names

- Advice per line (`GET /v1/batches/{id}/lines/{row}/advice`, `advice_per_minute` 30): evidence without
  amounts, age, diagnosis, complaint or ids -> the model's JSON -> the verifier (shape, language, no new
  numbers or codes, no promises, no links) -> optional judge (`RCM_LLM_JUDGE`) -> `advice_cache` per tenant.
  Any failure returns the template steps with a `fallback_reason`. Changing a prompt means bumping
  `PROMPT_VERSION` (`src/rcm/advice/evidence.py`). The model client exists only in the `suite` profile.
- Arabic names: `glossary.arabic_name` first, then the `name_translations` table (a correction updates the row
  with origin manual), then machine translation within `RCM_TRANSLATE_BUDGET_SECONDS` (off with
  `RCM_TRANSLATE_NAMES=false`). Only payer, department, service and category names leave the server.
- Names review: `GET /v1/review/names`, `/v1/mapping` (aliases, `POST /v1/mapping/check`), `GET
  /v1/reference/options`. Web: `/admin/names`.

## The live API

- `POST /v1/score?lang=` (operator; at most 500 lines): the body's tenant must equal the caller's. Limits,
  metering and `Idempotency-Key` are in [ARCHITECTURE.md](../ARCHITECTURE.md), "API keys and metering".
- Each line can carry `patient_id` (hashed) and gets `payer_memory` (see [insights.md](insights.md)); the call
  writes `scored_lines` (hashes, flags, probabilities only).
- Other routes: `GET /v1/models`, `POST /v1/admin/reload` (admin). Every response has `X-Response-Time-Ms`.

## Commands

| Command | What it does |
|---|---|
| `make clean-data` | raw export -> `data/processed/claims_clean.parquet` (+ service code map) |
| `make train [PARAMS=...]` | full, no_clinical and reason models; sets alias production |
| `make evaluate` | docs/reports/holdout_report.md |
| `make tune`, `make tradeoff` | tuning on fit only; the threshold trade-off report |
| `make mine-rules`, `make coverage-doc` | rule candidates; the NPHIES code coverage report |
| `make demo` | synthetic data and demo models |
