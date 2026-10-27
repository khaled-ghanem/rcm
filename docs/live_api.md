# Teriaq Live: the API for hospital systems and its test console

Phase 4 of [roadmap.md](roadmap.md), built 2026-10-23. A hospital system (HIS, RCM software, a NPHIES gateway) calls
Teriaq before it sends a request or a claim; a person tries the same calls in the Live console (`/live`). Code in
`src/rcm/api/api_keys.py`, `src/rcm/api/security.py`, `src/rcm/api/app.py`, `web/src/pages/LivePage.tsx` and
`web/src/api/live.ts`.

## API keys (`/v1/admin/api-keys`, admin)

| Method & path | Notes |
|---|---|
| GET /v1/admin/api-keys | the tenant's keys: id, name, prefix, role, created_by/at, last_used_at, revoked_at |
| POST /v1/admin/api-keys `{name, role: viewer\|operator}` (201) | the answer carries `key` once; it is never shown again |
| DELETE /v1/admin/api-keys/{id} (204) | revokes; audit-logged like the creation |

* A key is `tq_live_` + 32 random URL-safe characters. The database (`api_keys`, alembic 0011) keeps only its HMAC
  (keyed with `RCM_HASH_SECRET`), the first 12 characters to recognise it, its role and its tenant.
* The caller sends `X-API-Key: tq_live_...`. A JWT in `Authorization` wins when both are present.
* **Scope**: a key calls only the machine endpoints (`security.MACHINE_PATHS`): `POST /v1/score`, `POST /v1/claims/check`,
  `GET /v1/codes/sbs/...` and `GET /v1/me`. Anything else is 403 `api_key_scope`, and a key can never be an admin (the
  role is viewer or operator), so a leaked key cannot read batches, change rules or make more keys.
* Lookups are cached for 60 s per process: a revoked key stops at once on the worker that revoked it and within a
  minute everywhere else; `last_used_at` is written at most once a minute per key.
* Rate limit on `POST /v1/score`: `RCM_API_KEY_PER_MINUTE` calls per key (default 600); people using the console keep
  the per-user limit (60). Scoring needs an operator key, and the request's `tenant_id` must be the key's tenant
  (403 `forbidden` otherwise).
* Every response carries `X-Response-Time-Ms` (server time, measured in the middleware) for the caller's own monitoring.

Errors keep the shape `{"error": {"code", "message", "details"}}`: 401 `unauthorized` (unknown or revoked key), 403
`api_key_scope`, 429 `rate_limited`.

## Latency of `POST /v1/score` (2026-10-23, production models, in-process client, 30 calls each)

| lines | before | p50 now | p95 now |
|---|---|---|---|
| 1 | 1,108 ms | 247 ms | 275 ms |
| 5 | - | 251 ms | 258 ms |
| 20 | - | 412 ms | 438 ms |
| 100 | - | 512 ms | 520 ms |

Every change below was checked to give the same answer: features identical on a 20k-line sample, predictions with a
maximum absolute difference of 0.0, repeat features identical on 300 requests, suggestions identical to difflib.

* Target encoding: plain dict lookups instead of `Series.map(dict)` (`features/blocks/target_enc.py`).
* Membership tests against known names: cached frozensets, a Python set below 20k rows and pandas `isin` above
  (`data/membership.py`; used by the reference profile, the name mapping and the category vocabulary).
* LightGBM: one float matrix per request shared by the 10 bagged boosters instead of one conversion per booster
  (`models/lgbm.py`, `lgb_matrix`).
* Feature frame built from a dict of columns, not 76 column insertions (`features/pipeline.py`).
* Repeat features: a one-request call skips the grouping (`data/member_key.py`).
* "Did you mean" suggestions (`models/reference.py`): difflib's shared-character test runs for all known names at once
  with numpy, only the few that can reach the cutoff are compared in full, and answers are remembered per loaded
  profile (7 ms -> 0.5 ms per name; the 100-line request went from 1.3 s to 0.5 s).

What remains for one line: `clean_claims` ~68 ms (no single hotspot; it is the one normalizer, so it was left alone) and
the model ~100 ms (feature blocks ~50 ms, boosters ~19 ms).

## The Live console (`/live`, English and Arabic)

* **Keys** (admins): name a key, make it (the key is shown once with a copy button), see when each key was last used,
  revoke.
* **Console**: an editable sample request (`SAMPLE_REQUEST`), the key to use (blank = the signed-in user), send; the
  answer's status, server and round-trip time, a light per line with its reason, the raw JSON, and the same call as
  `curl`.

## Per-tenant models (designed, not built)

Today every tenant is scored by one model trio (full, no_clinical, reason) trained on the SGH export; only one hospital's
history exists, so there is nothing to route to yet. When a second hospital's adjudicated history arrives:

1. Train its trio as usual and set a tenant alias, `production@<tenant>`, in each model's `aliases.json`
   (`Registry.set_alias`); `production` stays the shared default.
2. `ScoringService` resolves `production@<tenant>` first, then `production`, and keeps the loaded predictors in a small
   LRU keyed by (tenant, version). One trio takes about 620 MB in memory (826 MB peak RSS with the shared trio loaded,
   209 MB before), so the cap is 2-3 trios per process, or tenants with their own model get their own worker.
3. The rule measurement cache and `/v1/models` follow the same resolution, and `reload()` swaps all loaded trios.
4. Release gate per tenant: its model must beat the shared one on that tenant's own `valid` months (PR-AUC and recall
   at the precision floor); otherwise it keeps the shared model.
