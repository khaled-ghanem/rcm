# Rules engine v2 (phase 1)

Rules live in the database, **per tenant**, with versions, a lifecycle, an audit trail, scope (payers and effective
dates) and a test on history that runs before a rule can reach anyone.

## Pieces

| File | Role |
|---|---|
| `rcm/rules/engine.py` | `Rule`, `Scope`, `RuleSet.evaluate` (scope applied), definition dict <-> `Rule`, the hard-rule bar |
| `rcm/rules/store.py` | `RuleStore`: seeding, versions, lifecycle, audit events, the tenant's active `RuleSet` (cached per revision) |
| `rcm/rules/measure.py` | `RuleMeasurer`: builds the history once, `measure_rule` (precision, overlap, what-if simulation, verdict) |
| `rcm/api/rule_routes.py` | admin API |
| `rcm/db/models.py` | tables `rules`, `rule_versions`, `rule_events` (alembic 0007) |
| `rules/rules.yaml` | seeds only (each rule has `pack` and `source`) |

## Definition (same shape in YAML, the database and the API)

```yaml
id: BE-BIG-QUANTITY            # starts with the family
title: Very large quantity     # + title_ar
family: BE                     # MN | SE | CV | BE | AD
action: soft                   # soft (yellow) | hard (red, needs precision >= 0.98 on >= 200 lines) | info (note only)
message: Check the quantity.   # + message_ar
chi_code: BE-1-6               # optional, must belong to the family
when: {all: [{field: request_qty, op: gte, value: 3}]}
scope: {payers: [BUPA], effective_from: 2026-01-01, effective_to: null}   # optional; missing = everywhere, always
validation: false              # true: deterministic check from an official source, may be approved without a measurement
```

Fields are any column `ScoringService.prepare` produces except post-decision ones (`GET /v1/admin/rules/meta`).
`info` rules are listed with the line and their message is shown, but they never change the light, the borderline flag,
the "not assessed" state or the reason family (fixed 2026-10-23: before, they turned lines yellow).

## Packs and seeding

`national` (official or general checks for any provider), `payer`, `learned` (from the tenant's history), `custom`.
A tenant seen for the first time gets every rule of `rules/rules.yaml`: active when `enabled`, paused otherwise. A rule
added to the file later reaches existing tenants as a **draft**. Seeding is lazy (first request of the tenant).

### The first national pack (phase 3, 2026-10-23)

Columns every prepared frame now has (`rcm/data/national_checks.py`, added in `ScoringService.prepare` and in the
history used for measurement): `pa_category` (CHI prior-authorization category of the line), `request_pa_category`,
`request_total`, `payer_pa_threshold` (the tenant's `pa_threshold_sar` payer setting from the knowledge base, applied in
`score_clean`; NaN when not set), `pa_not_required`, `sbs_code`, `chk_sbs_not_active`. Two rules ship with
`validation: true` (official deterministic checks, approvable without a measurement; never hard, because a hard rule
needs a measured precision):

* `AD-PA-NOT-REQUIRED` (info): no service of the request is in a national prior-authorization category and the total
  is under the payer's threshold, so the request may go without an approval. Unknown threshold = never fires.
* `AD-SBS-NOT-ACTIVE` (soft): an SBS-shaped service code used on or after 2026-01-01 that is not an active SBS V3 code
  (NPHIES rejects it). Internal codes are not judged (see docs/codes.md for mapping them).

Policy limits (benefit caps used per member) need policy data no export has yet.

## Lifecycle of a version

```
draft --measure--> measured --approve--> approved --activate--> active <--pause/activate--> paused
  \_______________________ retire (anything not active) ________________________/
```

* A measured definition is frozen: editing opens a new draft version; older undecided versions are retired
  (superseded); the active version keeps serving until the new one is activated, which retires the old one.
* Hard rules: approve and activate need a measurement with precision >= 0.98 and support >= 200.
* Every change writes a `rule_events` row (user, time, from/to). The newest event id is the tenant's rule revision;
  `active_ruleset` rebuilds its cached `RuleSet` only when it changes (works across API and worker processes).
* If the rules database cannot be read, scoring falls back to `rules/rules.yaml` and logs the error.

## Test on history

History = eligible lines of the `valid` months of the cleaned export (`RCM_HISTORY_PATH`, default
`data/processed/claims_clean.parquet`), prepared like an upload. "Already flagged" = model alerts on assessable lines
(after the outlier penalty) or implausible values, plus every other active soft/hard rule of the tenant: what the
composer would show. The model part is cached in `<data_dir>/cache/history_flags_<file>_<model>.npy`.

Result stored on the version (`stats`): support, precision, Wilson lower bound, lift, base rate, share;
`overlap` (already flagged) and `added` (new lines, their precision and lift); `simulation.current / warning / note`
(share of lines flagged and precision of the flags); `by_payer`, `by_department` (groups with >= 200 fired lines);
`verdict` = never_fires | redundant | note_only | warning_ok (added lines cut >= 1.5x the base rate) | hard_eligible.

Today there is one history for every tenant (the single hospital export). Per-tenant history from answered uploads is
future work.

## API (admin writes, operator reads)

| Method & path | |
|---|---|
| GET `/v1/admin/rules?pack=&status=` | list with serving / latest version and stats |
| GET `/v1/admin/rules/meta` | packs, actions, families, operators, statuses, readable fields |
| GET `/v1/admin/rules/{key}` | detail: versions (definition, status, stats, measure state) and the last 50 events |
| POST `/v1/admin/rules` | `{pack, source, definition}` -> new rule, draft (201) |
| PUT `/v1/admin/rules/{key}/draft` | `{definition}` -> edit the open draft or open a new version |
| POST `/v1/admin/rules/{key}/versions/{n}/measure` | 202; runs in the background, poll the rule |
| POST `/v1/admin/rules/{key}/versions/{n}/approve\|activate\|pause\|retire` | `{note?}` |

Errors: 422 `invalid_rule` (shape, unknown field, leaky field), 409 `lifecycle` (not allowed now), 404 `not_found`.

## Cross-request rules (phase 6, 2026-10-23)

The repeat fields (`rep_visits_prior_14d`, `rep_same_service_prior_14d`, `rep_same_service_days_since`,
`rep_same_service_same_day`, `rep_key_known`, and `member_key_source`: patient_id | pseudo | none) used to see only the
lines of one upload or one API call. Scoring now also reads the tenant's member history (`rcm/db/member_history.py`,
table `member_events`): for each line's member, the services and dates of the tenant's earlier requests in the window.
What is kept is (HMAC of the patient id or of the pseudo key with the deployment secret and the tenant, service, date,
HMAC of the request) and nothing else, for `RCM_MEMBER_HISTORY_DAYS` (120; 0 keeps none). A request scored twice never
counts itself (the request HMAC; for API calls the caller's `request_id`), a stored request of the same date counts as
earlier, and another hospital never matches. API lines may carry `patient_id` (the MRN): without it the pseudo key
(company, grade, age, department) is used and marked `pseudo`, which collides, so a precise repeat rule should add
`member_key_source eq patient_id`. AD-REPEAT-SAME-DAY (info) and CV-REPEAT-14D (paused) were measured with the pseudo key
only; measure them again once a client's files carry patient ids. Admin: `GET /v1/admin/member-history` (rows, members,
oldest date, retention) and `DELETE /v1/admin/member-history` (audit-logged).

