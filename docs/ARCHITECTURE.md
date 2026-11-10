# Architecture

How the code is organized and how a deployment is put together. Security controls are in
[SECURITY.md](SECURITY.md), servers and deploys in [OPERATIONS.md](OPERATIONS.md), each service's internals in
[services/](services/). The target architecture is in [MASTER_PLAN.md](../MASTER_PLAN.md).

## Deployments and profiles

One codebase and one image. `RCM_PRODUCT_PROFILE` decides what a deployment publishes:

| Profile | Services (`PROFILE_SERVICES`) | Factory |
|---|---|---|
| `suite` (default) | recovery, prior_auth, claims, documentation, insights | `rcm.api.app:create_app` |
| `recovery` | recovery | `rcm.products.recovery.app:create_recovery_app` |
| `prediction` | prior_auth, claims | `rcm.products.prior_auth.app:create_prediction_app` |
| `control` | none (the operator plane) | `rcm.control.app:create_control_app` |

- `restrict_routes` (`src/rcm/api/products.py`) removes every operation outside the profile from dispatch and
  from OpenAPI before serving; `suite` is untouched. A removed path whose other method is still published
  answers 405.
- Every non-suite profile keeps the shared administration: health, `/v1/me`, sign-in, MFA, invitations, SSO,
  the organization's users, branches, keys, audit, support sessions, subscription and settings, the owner
  console, API usage, workspace ownership, privacy routes and `GET /v1/site`.
- `recovery` adds `/v1/recovery/*`, the doctor link `/v1/ask/{token}`, the knowledge base admin, recovery
  settings, the pilot routes and claims storage (list, read, delete, upload, preview, documents).
- `prediction` adds `POST /v1/score`, `POST /v1/claims/check`, code lookups, models, rules, mapping, names
  review and reference options.
- `control` publishes only health, `/v1/me`, `/v1/site`, sign-in and MFA, and `/v1/control/*`.
- A new route stays unpublished on restricted profiles until it is added to `src/rcm/api/products.py`.
  `enforce` intersects a route's services with the deployment's services; nothing left means 403
  `service_unavailable`.
- Start-up loads only what the profile needs: the ScoringService and name localizer with prior_auth, the
  RecoveryService, TriageService, OCR and the card library with recovery, the DictationService with
  documentation, the claims risk models with claims. Only `suite` gets the advice model client and booking.
- `/readyz` answers 503 `not_ready` when the database fails, or when prior_auth is deployed and its model is
  not loaded.

## Layers

| Layer | Path | Role |
|---|---|---|
| Shared kernel | `src/rcm/platform/` | identity, HTTP install, metering, operations, privacy, workspaces |
| Products | `src/rcm/products/<service>/` | each service's HTTP controllers (`api.py` and more) |
| Control | `src/rcm/control/` | the operator application; imports `rcm.api` and the kernel, never a product |
| API core | `src/rcm/api/` | app factory, security, auth, admin and owner routes, profile route policy |
| Engines | `recovery_agent`, `claims`, `models`, `rules`, `world`, ... | shared libraries, not services |

- Service routes live under `src/rcm/products/`; `src/rcm/api/` keeps only the shared routes (sign-in, admin,
  owner, plans, codes, knowledge base).
- There are no network calls between modules: a deployment is one process plus its workers.

## Entry points

| Command | What it runs |
|---|---|
| `uvicorn rcm.api.app:create_app --factory` | the product API (profile from the environment) |
| `uvicorn rcm.control.app:create_control_app --factory` | Control |
| `python -m rcm.worker.run` | the batch queue worker (`RCM_BATCH_MODE=queue`) |
| `python -m rcm.platform.operations.worker` | telemetry, backups, retention; in Control also alerts |
| `python -m rcm.subscriptions.notify` | subscription reminders (30, 14, 7, 1 days; grace; expired) |
| `python -m rcm.control.provision` | register a deployment in Control |
| `uvicorn rcm.booking.app:create_booking_app --factory` | the landing site's booking service |

Both factories refuse to start while `<data_dir>/.restore-quarantine` exists.

## Database and migrations

- One SQL database per deployment: `RCM_DATABASE_URL` (or `DATABASE_URL`), default `sqlite:///./rcm.db`.
  SQLite runs in WAL mode with a 15 s busy timeout. Postgres works through the `postgres` extra.
- `create_schema(engine, scope=)` runs at start. Scope `product` creates every table except `control_*`; scope
  `control` creates the identity tables plus `control_*`. Then it applies `ADDED_COLUMNS` and `ADDED_INDEXES`.
- Alembic is one linear chain (`alembic/versions/`, 0001 onward). A new column on an existing table needs both
  an `ADDED_COLUMNS` entry in `src/rcm/db/session.py` and a revision.
- Control uses `RCM_CONTROL_DATABASE_URL` (else `<data_dir>/control/control.db`), refuses to share the product
  database and never runs Alembic.

## Tenants and branches

- A tenant is one organization: `tenants.kind` (hospital, medical complex, clinic, laboratory, radiology
  centre, group, other) and `config_json` (products, MFA policy, support permission, network mode, recovery
  four eyes).
- Branches are rows of `sites` (name, city, timezone, IP ranges, active). People are limited by
  `user_accounts.sites`, API keys by `api_keys.site_id`, data by `batches.site_id` and `claims.site_id`.
  Approvals and coverage stay organization-wide.
- `GET /v1/me/sites` lists the branches a person sees (`all` = the whole organization). Lists take `site=`,
  uploads `site_id=` (422 `site_required`, 403 `site_scope`); another branch's file or claim answers 404.
- Synthetic and real data never share a tenant: a sandbox tenant refuses uploads (409 `sandbox_tenant`) and a
  tenant with uploads refuses a synthetic world.

## Access model

Three separate things decide what a person can do: the organization's entitlements (set by Teriaq's owner),
the scope the organization's admin picks (branches, people), and each person's role per service.

### Subscriptions and prices

- `subscriptions` holds one row per tenant and service: plan, `starts_on`, `ends_on`, `grace_days`, seats,
  `suspended_at`, `sites_limit`, `site_ids`, `monthly_price`, billing.
- States: scheduled, trial, active, grace (read-only), expired, suspended. Errors: 403
  `service_not_subscribed`, 403 `subscription_suspended`, 402 `subscription_read_only` (writes in grace), 402
  `subscription_expired`.
- A tenant with no subscription rows is legacy: its services come from `config_json["products"]` (all when
  unset). Legacy applies only on `suite` or outside prod. Lookups are cached 60 s (`clear_cache`).
- `access.ROUTES` maps each route to its services (first match wins; no match means a shared route).
- Seats are checked on assignment (409 `seats_full`); `sites_limit` and `site_ids` set the branches a service
  covers (409 `sites_limit`, `sites_all`).
- The price book lives in `platform_settings["pricing"]` (`src/rcm/subscriptions/pricing.py`): "from" prices
  per service and branch, bundle discounts by service count, branch discounts, an annual discount, and the
  offers `recover` (recovery + insights) and `prevent` (prior_auth + claims + documentation) with an extra
  percentage (default 0). Lines are rounded before adding. The contract price is `monthly_price`.
- Routes: `/v1/owner/pricing`, `/v1/owner/pricing/quote`, `/v1/admin/subscription`.

### Roles

- Global roles (`src/rcm/api/security.py`): viewer < operator = branch_admin < admin. `MANAGERS` = admin and
  branch_admin. A branch admin manages accounts, branches and activity of their own branches only.
- Roles per service (`src/rcm/subscriptions/roles.py`, `LEVELS`):

| Service | Levels |
|---|---|
| recovery | viewer < preparer < physician < approver |
| documentation | viewer < coder < clinician |
| prior_auth, claims, insights | viewer < user |

- A GET needs level 0, a change level 1, and `TOP_ROUTES` a higher level (403 `service_role`). A person whose
  account lists `services` gets only those (403 `service_not_assigned`).
- Accounts with no `service_roles` keep their old meaning: admin gets every top role, viewer the lowest,
  operator and branch admin the top role of their services.
- Templates: claims_officer, recovery_approver, claims_physician, clinician, coder, viewer.

### Recovery desks

Recovery has two desks: the specialist desk (approver level) and the physician desk (physician level); an
admin holds both. A package belongs to the physician desk when it appeals MN or SE or carries an
emergency-care task. Approve, reject, line decisions, batch approve, doctor-link take and close, and card
approval need the physician level and then the right desk (403 `desk_role`). Four eyes is an optional
organization setting (`PUT /v1/admin/settings/recovery`): the package's creator cannot approve it (409
`four_eyes`).

## Owner console and organization admin

- Two planes. Teriaq's owner console (`/owner` in the web app, `/v1/owner/*`) is reached by an admin of
  `RCM_PLATFORM_TENANT` through the admin sign-in. It manages organizations, subscriptions, prices, network
  break-glass, support sessions, the validation month and per-hospital model training. The owner's acts are
  audited as `teriaq:<user>`.
- Each organization's console (`/admin` in the web app, `/v1/admin/*`): users, branches, network ranges,
  invitations, API keys, audit, support permission, subscription, SSO, settings.
- The owner never holds a hospital's passwords: people join by invitation.
- History uploads and per-hospital model training run from the owner console (`src/rcm/admin/training.py`,
  `ml/train_tenant.py`); see [services/prior_auth.md](services/prior_auth.md).

## Control

- Control holds deployments, receipts, customers, usage, contracts, invoices, payments, costs, alerts,
  notifications and its own audit (`control_*` tables), and no clinical tables or routes.
- Products report aggregates to `POST /v1/control/ingest` with `X-Control-Agent-Key` (stored as an HMAC; 300 s
  clock window; `control_receipts` dedupes events; older snapshots are ignored) every
  `RCM_OPERATIONS_INTERVAL_SECONDS`. Every other `/v1/control/*` route needs the owner.
- Today Control only reads: licences, branches, API plans and workspace ownership are set in each product's
  owner console. Issuing subscriptions and keys from Control is in [MASTER_PLAN.md](../MASTER_PLAN.md).

## API keys and metering

- Keys are `tq_live_` + a random token, shown once, stored as an HMAC with a 12-character `prefix`, a role
  (viewer or operator, never admin), `services` (subset of prior_auth, claims, documentation), `expires_at`
  (90 days by default, at most 366), `provider_id` and `site_id`. Routes: `/v1/admin/api-keys`.
- Header `X-API-Key`; a Bearer token wins when both are sent. Every call looks the key up live, so revocation
  and expiry apply at once. The principal is `key:<prefix>`.
- `MACHINE_PATHS` limits a key to scoring, the claim check, code lookups, the dictation API and `/v1/me`;
  anything else, or a service the key lacks, answers 403 `api_key_scope`.
- In prod with profile `prediction`, issuing a key needs an enabled `api_usage_plans` row (403
  `api_plan_required`) and a matching provider (403 `api_provider`).
- Limits: `/v1/score` allows 60 calls a minute per person and `RCM_API_KEY_PER_MINUTE` per key (429
  `rate_limited`). The SQL meter (`src/rcm/platform/metering/`) then applies per organization and service a
  per-minute limit, a monthly quota and lines per request (`RCM_API_MAX_LINES`), answering 429
  `api_rate_limit`, 429 `api_monthly_quota` or 422 `api_line_limit`; a request holds at most 500 lines.
- Usage is reserved before work, settled on success and released on failure. An `Idempotency-Key` replays the
  original result (encrypted) for 24 hours. The demo tenant is not metered.

## Storage and the language model

- `src/rcm/services/s3_storage.py`: an S3 store when `RCM_S3_BUCKET` is set (SSE-KMS with `RCM_S3_KMS_KEY_ID`,
  else AES256; `RCM_S3_PREFIX`), otherwise a local store under the data directory.
- Batch files go through `src/rcm/batch/storage.py`, encrypted with `RCM_DATA_KEY` when set and mirrored to
  S3; uploads are deleted when their batch ends.
- `src/rcm/services/llm_engine.py`: `clients(settings)` picks by `RCM_LLM_PROVIDER` (`local_qwen` default,
  `anthropic`, `gemini`, `none`), in-process llama.cpp (`RCM_LLM_GGUF_PATH`) or an OpenAI-compatible server
  (`RCM_LOCAL_LLM_BASE_URL`). Without a model every task takes its rule or template path. The product template
  turns every model off.

## Web app

- One Vite project, three builds chosen by `VITE_TARGET` in `web/src/main.tsx`:

| Build | Folder | Output | Served at |
|---|---|---|---|
| app (the platform) | `web/src/app/` | `dist/app` (`npm run build:app`) | `APP_BASE` (`/app/` on suite) |
| site (marketing) | `web/src/site/` | `dist/site` (`npm run build:site`) | always `/` |
| control | `web/src/control/` | `dist/control` (`npm run build:control`) | `APP_BASE` (`/` on Control) |

- `web/src/shared/`: the API client (`api/*.ts`, types mirror the server), i18n, brand, `products.ts`,
  `roles.ts`, `templates.ts`, `links.ts`, `styles.css` and `site.css`. React 18, react-router 6, no UI or
  state library; tests with vitest in `web/src/test/`.
- Platform routes: services `/recovery`, `/prior-auth`, `/claims`, `/documentation`, `/insights`; consoles
  `/admin/*` and `/owner/*`; `/invite/:token`, `/ask/:token` (doctor link), `/sso`, `/support`. The first page
  is the person's workspace. Each service takes its own file in its own intake.
- The session JWT lives in localStorage `rcm.session` (Control: `teriaq.control.session`; a support session
  per tab in sessionStorage `rcm.support`). A 401 triggers one shared `POST /v1/auth/refresh`, then a retry.
- i18n: `web/src/shared/i18n/en.ts` and `ar.ts` keep the same keys (a test checks). Arabic is the default
  language (localStorage `rcm.lang`); server error codes map to text through `API_CODE_KEYS` in
  `web/src/shared/api/client.ts`. Numbers use Latin digits; names inside Arabic text go in `<bdi>`.
- The platform design: one teal accent, flat cards, status colours only for status, figures as plain text
  rows, no illustration on empty lists. The marketing site keeps its own look.

## Data model: claims and recovery

- Claims tables (`src/rcm/db/world_models.py`): `claims` (claim_ref unique per tenant, related_ref, origin,
  site_id), `claim_items`, `claim_decisions` (one per round), `claim_documents`, `members`, `pa_records`,
  `approval_links`, `upload_profiles`; knowledge base `kb_payers`, `kb_contracts`, `kb_contract_prices`,
  `kb_contract_clauses`, `kb_regulation_sections` (tenant NULL = shared).
- Recovery tables: `recovery_packages` (draft, approved, sent, rejected, superseded; optimistic `version`),
  `recovery_resolutions`, `recovery_line_states`, `recovery_chats`, `clinicians`, `clinician_links`,
  `criteria_cards`, `criteria_card_versions`, `payer_criteria`, `reviewer_labels`, `style_guides`,
  `benefit_tables`, `work_events`, `code_mappings`.
- Every knowledge-base and claims row carries `origin`: synthetic, uploaded, official or curated.
- Encrypted columns (`EncryptedJSON`): claim diagnoses and identifiers, document sections, resolution, package
  and chat bodies, clinician contacts, link cards and answers, and the dictation tables' clinical content.
- The unit of recovery is the claim, with issues per denied item and rounds; see
  [services/recovery.md](services/recovery.md).

## Service split (design, 2026-11)

Target of steps 2.2 to 2.4: one profile, database and hostname per deployment; no calls between services.

### Profiles
- `recovery` (accounts): `products/recovery/api.py`, `desk_api.py` (`/v1/recovery/*`, `/v1/ask/{token}`,
  `/v1/me/payers|departments`, owner `pilot`), `api/kb_routes.py` (`/v1/admin/kb/*`), the claims storage of
  `products/claims/api.py` (`/v1/claims` list, get, delete, `upload`, `upload/preview`, `documents`),
  `/v1/admin/settings/recovery`. Starts RecoveryService, TriageService, OCR, the card library.
- `insights` (accounts): `products/insights/api.py` (`/v1/outcomes/intelligence`, `/v1/outcomes/lines`);
  `/v1/batches` of kind `adjudicated`: upload, status, result (`api/app.py`), list, summary, lines
  (`products/prior_auth/batches.py`). Starts only the kernel.
- `prior_auth` (`tq_pa_` keys): `products/prior_auth/api.py` (`/v1/score`, `/v1/models`, `/v1/review/names`,
  `/v1/admin/member-history`, `/v1/admin/reload`), `rules.py` (`/v1/admin/rules*`), `mappings.py`
  (`/v1/mapping*`, `/v1/reference/options`), code lookups, `/v1/admin/kb/*`, owner `model`, `history`,
  `training`. Starts ScoringService, localizer, RuleStore, RuleMeasurer.
- `claims` (`tq_cl_` keys): `POST /v1/claims/check`, `api/code_routes.py` (lookups, `/v1/codes/mappings*`),
  `/v1/admin/kb/*`, claims upload for the check's history. Starts ClaimsService and its risk model.
- `documentation` (`tq_doc_` keys): `products/documentation/api.py` (`/v1/dictation/process`, `encounters`,
  `approve-and-predict`, `samples`), code lookups; no claim link (`.../claims`, `.../link`), its database has
  no claims. Starts DictationService and the model client.
- Every profile keeps today's `_CONTROL` routes (health, `/v1/me*`, sign-in, MFA, invitations, SSO, users,
  branches, audit, support, privacy, workspace, `/v1/site`, API usage). On API profiles only operator accounts
  (`RCM_PLATFORM_TENANT`, MFA) sign in, and key and subscription routes mirror Control read-only. `control`:
  `rcm.control.app` plus the routes below (owner; deployment credential). `suite`: everything, the demo,
  synthetic data only.
- `prior_auth` and `claims` replace `prediction`; `create_app` with `RCM_PRODUCT_PROFILE` replaces
  `create_prediction_app` and `create_recovery_app`.

### Tables
- Kernel, in every product database: `tenants`, `platform_settings`, `audit_log`, `user_accounts`,
  `auth_grants`, `invitations`, `sites`, `sso_connections`, `sso_logins`, `support_sessions`, `subscriptions`,
  `subscription_notices`, `api_keys`, `demo_invites`, five `api_usage_*`, `runtime_request_metrics`,
  `operations_backups`, `product_activations`, `organization_data_policies`, three `privacy_*`,
  `workspace_owners`, `batches` (`kind` names the service), five `kb_*` (seeded everywhere).
- `recovery`: `claims`, `claim_items`, `claim_decisions`, `claim_documents`, `members`, `pa_records`,
  `approval_links`, `upload_profiles` (these eight also in claims), `recovery_packages`,
  `recovery_resolutions`, `recovery_line_states`, `recovery_chats`, `clinicians`, `clinician_links`,
  `criteria_cards`, `criteria_card_versions`, `payer_criteria`, `reviewer_labels`, `style_guides`,
  `benefit_tables`, `work_events`.
- `prior_auth`: `scored_lines`, `unseen_names`, `name_aliases`, `name_translations`, `advice_cache`, `rules`,
  `rule_versions`, `rule_events`, `training_runs`, `worklist_marks`, `member_events`, `feedback` (never
  written). `insights`: `recovery_cases`. `claims`: `code_mappings`. `documentation`:
  `clinical_dictation_encounters`, `dictation_samples`. `control`: eleven `control_*`, kernel identity tables.
  Retired with booking (D1): `bookings`, `site_visits`.
- Two products write today: the claims tables (`rcm.claims`, `rcm.recovery_agent`; `claim_documents` also
  `rcm.dictation.link`), `batches` (prior_auth, insights), `kb_*` (recovery, claims, prior_auth),
  `recovery_cases` (insights router, recovery service). After the split each copy has one writer.

### API keys
- One key, one service: `tq_pa_`, `tq_cl_`, `tq_doc_` plus 32 random characters; another prefix is refused
  before any lookup (403 `api_key_service`). `tq_live_` stays readable within its `services` until the
  cut-over deletes it with the test accounts (D4); none are issued after 2.3.
- Issued and revoked by the owner in Control (role viewer or operator, expiry at most 366 days,
  `provider_id`), shown once, kept as `sha256(key)`: deployments compare it with no shared secret, and a
  192-bit random key needs no slow hash. Checked locally against the synced `api_keys` on each request;
  revocation lands at the next sync (60 s), or on the deployment itself during a Control outage (audited).
- Limits move from the per-process `key_limiter` to the SQL meter: 60 a minute per key; per organization and
  service `per_minute` (600), `monthly_limit`, `max_lines` (200, at most 500); 429 or 422 as today.

### Gateway
- One nginx container on api.teriaqhealth.com (Cloudflare Tunnel) sends `/prior-auth/`, `/claims/`,
  `/documentation/` to three containers and strips the prefix (`/prior-auth/v1/score` reaches `/v1/score`);
  apps keep `/v1` and take `root_path` from `X-Forwarded-Prefix`. Each service serves `/<prefix>/openapi.json`
  (after `restrict_routes`; in prod only key-callable operations), `/<prefix>/healthz` and `/readyz`. The
  gateway adds no authentication, answers its own `/healthz` and caps bodies at 2 MB (audio 26 MB).

### Control entitlements
- Entities: organization (`tenant_id`, name, kind, status); subscription per organization and service (plan,
  status, period, grace, seats, branches, limits, `provider_id`); API key (service, prefix, sha256, role,
  expiry, revoked, limit); deployment (`control_deployments` plus its service). New `control_organizations`,
  `control_subscriptions`, `control_api_keys`.
- Pull: every 60 s (`RCM_ENTITLEMENT_SYNC_SECONDS`) the operations worker calls `GET /v1/control/entitlements`
  with its `X-Control-Agent-Key` (`tq_agent_`, as for ingest) and gets a full Ed25519-signed snapshot for its
  service (version, issued_at, organizations, subscriptions, keys). It verifies it (`RCM_CONTROL_PUBLIC_KEY`,
  300 s clock window), applies only a newer version to `tenants`, `subscriptions`, `api_keys`,
  `api_usage_plans` in one transaction and keeps the signed copy in `platform_settings`.
- Unreachable: serve the last valid snapshot (end dates still expire locally); in prod, 72 hours after the
  last valid sync (`RCM_ENTITLEMENT_GRACE_HOURS`), fail closed: 503 `entitlements_stale`, health up. `suite`
  and non-prod keep legacy entitlements. Usage returns through `POST /v1/control/ingest` with per-key counts;
  Control never calls a product.

### import-linter contract (`pyproject.toml`, step 2.4)
```toml
[tool.importlinter]
root_package = "rcm"
[[tool.importlinter.contracts]]
name = "Products do not import each other"
type = "independence"
modules = ["rcm.products.recovery", "rcm.products.insights", "rcm.products.prior_auth", "rcm.products.claims",
           "rcm.products.documentation"]
[[tool.importlinter.contracts]]
name = "Composition above products above the kernel"
type = "layers"
layers = ["rcm.api.app", "rcm.products", "rcm.platform"]
[[tool.importlinter.contracts]]
name = "Control imports no product and no engine"
type = "forbidden"
source_modules = ["rcm.control"]
forbidden_modules = ["rcm.products", "rcm.api.app", "rcm.recovery_agent", "rcm.claims", "rcm.dictation",
                     "rcm.outcomes", "rcm.models", "rcm.rules", "rcm.advice", "rcm.batch", "rcm.world"]
[[tool.importlinter.contracts]]
name = "The kernel imports no product, engine, Control or API module"
type = "forbidden"
source_modules = ["rcm.platform"]
forbidden_modules = ["rcm.products", "rcm.control", "rcm.api", "rcm.recovery_agent", "rcm.claims", "rcm.data",
                     "rcm.dictation", "rcm.outcomes", "rcm.models", "rcm.rules", "rcm.batch", "rcm.world"]
[[tool.importlinter.contracts]]
name = "Engines import no product and no API module"
type = "forbidden"
source_modules = ["rcm.recovery_agent", "rcm.claims", "rcm.dictation", "rcm.outcomes", "rcm.models",
                  "rcm.rules", "rcm.advice", "rcm.batch", "rcm.world"]
forbidden_modules = ["rcm.products", "rcm.api"]
```
Expected violations today (contracts follow indirect chains too):
- Independence, layers: only `products.{prior_auth,recovery}.app`, which import `rcm.api.app`.
- Control: `control.app -> api.mfa_routes -> api.admin_routes -> models.registry` (and `admin.training ->
  batch.storage`); `control.notifications -> platform.operations.agent -> world.kb`.
- Kernel: `api.errors` (`http`, `metering.service`, `privacy.policy`, `privacy.service`,
  `workspaces.service`), `api.security` (`identity`, `metering.routes`, `privacy.routes`,
  `workspaces.routes`), `api.accounts` (`workspaces.routes`), `rcm.control` (`operations.agent`, `.worker`,
  `.backups`), `world.kb` (`operations.agent`, `.metrics`), `batch.storage` and `data.privacy`
  (`privacy.service`, `.subjects`). Engines: `models.service` imports `api.schemas`.
- Fixes (2.4): `ApiError`, `User`, `require_role`, `hash_identifier`, Control report schemas into the kernel;
  knowledge-base reads passed in as functions; no factories in `products/`.

### Steps 2.2 and 2.3
- 2.2 (B2): `config/settings.py`, `api/products.py` (profiles, `PROFILE_SERVICES`, route sets above);
  `api/app.py` (start-up per profile, adjudicated upload without `get_service`, DictationService without
  ScoringService outside `suite`); `db/session.py` (scope per profile); delete
  `products/{prior_auth,recovery}/app.py` and fix references; the `== "prediction"` checks in
  `api/api_keys.py`, `platform/metering/service.py` become "an API profile"; new names in
  `control/provision.py`, `control/schemas.py`.
- 2.2 tests: each profile publishes exactly its route set (others 404 or 405) and no foreign OpenAPI path;
  only `prior_auth` loads a model; insights uploads and documentation approves without one.
- 2.3 (B3): `control/{models,routes,service,schemas}.py` (three tables; owner routes
  `/v1/control/organizations`, `/subscriptions`, `/api-keys`; `/v1/control/entitlements`; Ed25519); new
  `platform/operations/entitlements.py` run by `operations/worker.py`; `api/security.py` (prefixes, sha256,
  `tq_live_`); `subscriptions/access.py` (fail closed); `platform/metering/` (per-key limit);
  `api/api_keys.py` (no issuing, emergency revoke); `web/src/control/`.
- 2.3 tests: `tq_cl_` on prior_auth and `tq_pa_` on documentation get 403; a revoked key fails after a sync;
  bad signatures are ignored; prod fails closed at 73 hours unsynced, serves at 71; non-owners get 403.
- Later: gateway (3.1), web (2.5), import-linter in CI (2.4), branch-scoped keys and invoices (phase 5).

### Open questions for the owner
1. Who runs rules, mapping, models and uploads on the API services? Recommended: operator accounts only.
2. Prior-auth Excel batches and the stored-claim check are people screens. Recommended: `suite` only for now.
3. `approve-and-predict` uses the prior-auth model. Recommended: documentation answers risk `not_assessed`.
4. `/v1/outcomes/recovery/*` sits in the insights router. Recommended: in neither split profile; retire it.
5. Fail-closed grace. Recommended: 72 hours, Control alerting after 5 minutes of silence.

## Known limits

Tenant isolation is enforced by the application (no Postgres row-level security). Recovery and prediction
share the subscriber web shell. Open items are in [BACKLOG.md](BACKLOG.md).
