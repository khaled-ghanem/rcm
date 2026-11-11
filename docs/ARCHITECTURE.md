# Architecture

How the code is organized and how a deployment is put together. Security controls are in
[SECURITY.md](SECURITY.md), servers and deploys in [OPERATIONS.md](OPERATIONS.md), each service's internals in
[services/](services/). The target architecture is in [MASTER_PLAN.md](../MASTER_PLAN.md).

## Deployments and profiles

One image; every deployment runs `rcm.api.app:create_app` and `RCM_PRODUCT_PROFILE` (`ProductProfile`,
`src/rcm/config/settings.py`) decides what it publishes and starts:

| Profile | Services | Callers | Starts |
|---|---|---|---|
| `suite` (default, the demo) | all five | accounts, keys | everything, the advice model client, booking |
| `recovery` | recovery | accounts | RecoveryService, TriageService, OCR, card library |
| `insights` | insights | accounts | the name localizer |
| `prior_auth` | prior_auth | keys, operator accounts | ScoringService, the name localizer |
| `claims` | claims | keys, operator accounts | ClaimsService with its risk model |
| `documentation` | documentation | keys, operator accounts | DictationService, no prediction model |
| `control` | none (the operator plane) | the owner | Control only |

- `restrict_routes` (`src/rcm/api/products.py`) drops every operation outside the profile from dispatch and
  OpenAPI before serving (a path whose other method stays answers 405). `tests/api/test_profiles_split.py`
  holds each profile's (method, path) set; a new route is unpublished outside `suite` until placed there.
- Shared by every product profile: health, `/v1/me*`, sign-in, MFA, invitations, SSO, users, branches, keys,
  audit, support, subscription, settings, owner console, API usage, workspace, privacy, `/v1/site`.
- Own routes: recovery `/v1/recovery/*`, doctor link, knowledge base, pilot, claims storage; insights outcomes
  and answer-file batches; prior_auth scoring, models, rules, mapping, member history, knowledge base, codes;
  claims the check, codes, mappings, knowledge base, claims storage; documentation dictation and codes. Only
  in `suite`: prior-auth Excel batches, the stored-claim check, the dictation claim link,
  `/v1/outcomes/recovery/*`, demo and booking.
- On API profiles a person outside `RCM_PLATFORM_TENANT` gets 403 `operator_only` except on `/v1/me`, sign-in
  and the organization's own API keys; hospitals call by key, and a support session counts as the operator.
- Only `suite` and `prior_auth` load the prediction model (API and queue worker); insights reads answer files
  as the suite does, with the served model's names and the saved aliases (`clean_answers`; no back-test),
  documentation's check answers `not_assessed`. `/readyz` answers 503 `not_ready` when the database fails or
  prior_auth's model is missing.
- `enforce` intersects a route's services with the deployment's (none left: 403 `service_unavailable`); in
  prod a restricted profile denies a service without an explicit subscription. Setting the retired
  `prediction` fails with a message naming `prior_auth` and `claims`.
- On the main server each service runs once for all its clients, deployed from Control
  (`docker/deployments/service`, `RCM_SCHEMA_SCOPE=profile`, `REQUIRE_MFA=1`): recovery and insights at their
  own hosts, the three APIs behind the gateway (`docker/deployments/gateway`) at
  api.teriaqhealth.com/<prefix>/. Ports, memory and hostnames: `src/rcm/control/slots.py`.

## Layers

| Layer | Path | Role |
|---|---|---|
| Shared kernel | `src/rcm/platform/` | errors, identity, accounts, hashing, metering, operations, privacy |
| Products | `src/rcm/products/<service>/` | each service's HTTP controllers (`api.py` and more) |
| Control | `src/rcm/control/` | the operator application, with its own worker and backup entry points |
| API core | `src/rcm/api/` | app factory, sign-in, admin and owner routes, profile route policy |
| Engines | `recovery_agent`, `claims`, `models`, `rules`, `world`, ... | shared libraries, not services |

- Enforced by import-linter (`[tool.importlinter]` in `pyproject.toml`; `make imports`, part of `make lint`
  and CI), five contracts: the products are independent; `rcm.api.app` sits above the products and they above
  the kernel; Control imports no product and no engine; the kernel imports no product, engine, Control or API
  module (Control's own maintenance passes its pieces in through `rcm.control.worker` and
  `rcm.control.backups`); engines import no product and no API module.
- Service routes live under `src/rcm/products/`; `src/rcm/api/` keeps only the shared routes (sign-in, admin,
  owner, plans, codes, knowledge base).
- There are no network calls between modules: a deployment is one process plus its workers.

## Entry points

| Command | What it runs |
|---|---|
| `uvicorn rcm.api.app:create_app --factory` | the product API (profile from the environment) |
| `uvicorn rcm.control.app:create_control_app --factory` | Control |
| `python -m rcm.worker.run` | the batch queue worker (`RCM_BATCH_MODE=queue`) |
| `python -m rcm.platform.operations.worker` | telemetry, entitlement pulls, backups, retention |
| `python -m rcm.control.worker` | the same loop in Control, plus alerts and notifications |
| `python -m rcm.subscriptions.notify` | subscription reminders (30, 14, 7, 1 days; grace; expired) |
| `python -m rcm.control.provision` | register a deployment in Control |
| `uvicorn rcm.booking.app:create_booking_app --factory` | the landing site's booking service |

Both factories refuse to start while `<data_dir>/.restore-quarantine` exists.

## Database and migrations

- One SQL database per deployment: `RCM_DATABASE_URL` (or `DATABASE_URL`), default `sqlite:///./rcm.db`.
  SQLite runs in WAL mode with a 15 s busy timeout. Postgres works through the `postgres` extra.
- `create_schema` builds every deployment's schema at start (API, workers, CLIs); no deploy runs Alembic.
  Scope `product` creates every table except `control_*`, or with `RCM_SCHEMA_SCOPE=profile` only the kernel
  and the profile's tables (`PROFILE_TABLES` in `src/rcm/db/session.py`; tested on every profile, turned on in
  step 3.5); scope `control` creates the identity tables plus `control_*`. Then it applies `ADDED_COLUMNS` and
  `ADDED_INDEXES`.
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

- Global roles (`src/rcm/platform/identity.py`): viewer < operator = branch_admin < admin. `MANAGERS` = admin
  and branch_admin. A branch admin manages accounts, branches and activity of their own branches only.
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
  notifications, its own audit, and the entitlements: organizations, per-service subscriptions, API keys and
  pulls (15 `control_*` tables). No clinical tables or routes.
- Products report aggregates to `POST /v1/control/ingest` with `X-Control-Agent-Key` (stored as an HMAC; 300 s
  clock window; `control_receipts` dedupes events; older snapshots are ignored) every
  `RCM_OPERATIONS_INTERVAL_SECONDS`. Every other `/v1/control/*` route needs the owner.
- Entitlements (`src/rcm/control/entitlements.py`, owner only, each change a row of `control_audit`):
  `/v1/control/organizations`, `/subscriptions` (plan, status trial, active, suspended or cancelled, dates,
  grace, seats, branches, `per_minute`, `monthly_limit`, `max_lines`, `provider_id`) and `/api-keys` (one
  service, a usable subscription, expiry at most 366 days, shown once, kept as SHA-256; revoking needs a
  reason).
- Pull (`src/rcm/control/pull.py`): `GET /v1/control/entitlements` with the deployment's agent key answers its
  own service only (a single-service profile; otherwise 409), as canonical JSON signed with Ed25519
  (`RCM_CONTROL_SIGNING_KEY`). The version is the newest entitlement audit id. Each pull is recorded; 5
  minutes of silence raise `entitlements_not_pulled` (critical after an hour).
- On the product (`src/rcm/platform/operations/entitlements.py`) the operations worker pulls every
  `RCM_ENTITLEMENT_SYNC_SECONDS`. A snapshot is applied only when the signature verifies with
  `RCM_CONTROL_PUBLIC_KEY`, it names this service, it was issued within 300 s and its version is not older: in
  one transaction to `tenants`, `subscriptions`, `api_usage_plans` and `api_keys`, with the signed copy in
  `platform_settings`. An organization the snapshot leaves out loses the service; a key it leaves out is
  revoked. A rejection changes nothing and is logged by reason code only.
- Demo keys (`src/rcm/control/demo_keys.py`): the owner issues (shown once, as SHA-256) and revokes them at
  `/v1/control/demo-invites`; the demo pulls them signed (`src/rcm/platform/operations/demo_keys.py`) and its
  own POST and DELETE on `/v1/admin/demo-invites` answer 409 while it does.
- Server actions (`src/rcm/control/server.py`, owner only): `/v1/control/server/` gives the main server's
  state and starts or stops it through EC2, and sends five actions (status, restart, backup, demo-reset,
  deploy of a `vX.Y.Z` tag) through SSM Run Command with the one document `teriaq-server-action`, which runs
  only `/srv/teriaq/bin/teriaq-action`; all with Control's instance role `teriaq-control-ec2`, never a
  product's API. One action per deployment at a time; every request and result is in `control_audit`.
- Services (`src/rcm/control/deploys.py`): Deploy service (refused without an active subscription) provisions
  the folder and secrets on the server, which exchanges a one-time code at `POST /v1/control/enroll` for its
  agent key over HTTPS, then adds the hostname's tunnel route and CNAME through Cloudflare (`cloudflare.py`)
  and deploys the tag; Retire stops it, keeps its data and removes its route. State per service in
  `control_services`.
- Fail closed: in prod a single-service deployment whose last valid snapshot is older than
  `RCM_ENTITLEMENT_GRACE_HOURS` (72) answers 503 `entitlements_stale`, except health, readiness, sign-in,
  `/v1/me`, `/v1/site` and the emergency revoke. `suite` (bar the demo's keys), `control` and non-prod do not
  pull.
- Branches, network ranges and workspace ownership stay in each product's owner console; Control does not call
  into a product.

## API keys and metering

- Control keys are `tq_pa_`, `tq_cl_` or `tq_doc_` plus 32 random characters, one service each. A deployment
  holds their SHA-256 in `api_keys.key_hash` (`created_by` `control`). Another service's prefix answers 403
  `api_key_service` before any lookup. A key revoked in Control fails after the next sync; one revoked on the
  deployment stays revoked.
- `tq_live_` keys (an organization admin's, from `/v1/admin/api-keys` on the suite; 403 `keys_from_control` on
  an API profile) are HMACs with the deployment's hash secret and are read until the cut-over. Any other key
  answers 401.
- Emergency: Teriaq's operator revokes a key on an API deployment with `POST
  /v1/owner/tenants/{tenant_id}/api-keys/{prefix}/revoke` and a reason, audited.
- Header `X-API-Key`; a Bearer token wins when both are sent. Every call reads the key record, so revocation
  and expiry apply at once. The principal is `key:<prefix>`. `MACHINE_PATHS` limits a key to scoring, the
  claim check, code lookups, the dictation API and `/v1/me`; anything else, or a service the key lacks,
  answers 403 `api_key_scope`.
- Limits: `/v1/score` allows 60 calls a minute per person (in memory). Every key call counts in the key's
  minute at authentication (`RCM_API_KEY_PER_MINUTE`, 60; 429 `api_key_rate_limit`). The SQL meter
  (`src/rcm/platform/metering/`; scoring, the claim check, dictation) holds the organization's per-minute
  limit (600 without a plan; 429 `api_rate_limit`) and lines per request (`RCM_API_MAX_LINES`; 422
  `api_line_limit`; at most 500). Monthly volume: past 100% of `monthly_limit` a request still succeeds and
  its lines beyond the plan are kept as `overage` (Control raises `monthly_overage`); above 105% it answers
  429 `api_monthly_quota`, checked atomically. In prod an API profile needs the organization's plan row
  (synced from Control; 403 `api_plan_required`).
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
  turns every model off. External providers pass the clinical-text guard
  (`src/rcm/platform/clinical_text.py`).

## Web app

- One Vite project, five builds chosen by `VITE_TARGET` in `web/src/main.tsx` (`.env.app` and `.env.site`; the
  other modes set it in `vite.config.ts`), each made by `npm run build:<build>`:

| Build | Folder | Output | Served at |
|---|---|---|---|
| app (the platform: suite, demo) | `web/src/app/` | `dist/app` | `APP_BASE` (`/app/` on suite) |
| recovery | `web/src/app/`, Recovery only | `dist/recovery` | `APP_BASE` (`/`; deployed in phase 3) |
| insights | `web/src/app/`, Insights only | `dist/insights` | `APP_BASE` (`/`; deployed in phase 3) |
| site (marketing) | `web/src/site/` | `dist/site` | `/` on Cloudflare Pages (`pages.yml`) |
| control | `web/src/control/` | `dist/control` | `APP_BASE` (`/` on Control) |

- Single-service builds: `web/src/shared/target.ts` turns the build constant into `SERVICE`; `App.tsx` then
  loads `RecoveryRoutes` or `InsightsRoutes` instead of the suite's `SignedInRoutes`, so the other services'
  pages are not in the bundle. All three compose `web/src/app/routes/` (frame, recovery, insights, consoles).
  "/" is the service, the header names it (no switcher), and the consoles keep only the pages the profile
  publishes (`src/rcm/api/products.py`). Same-origin `/v1`, no extra setting. `npm run check:bundles` checks
  the two bundles after building them; `web/src/test/build-*.test.tsx` checks their routes.
- The site is static and calls no API: its public settings are `VITE_` variables read by
  `web/src/site/site.config.ts`, `/book` frames the free scheduler (`VITE_SCHEDULER_URL`), Cloudflare Web
  Analytics is added at build time, and `web/cloudflare/_headers` and `_redirects` ship with it.
- CSS layers: `shared/tokens.css` (custom properties), `shared/base.css` (reset, typography and what every
  build renders), then `app/app.css` (platform; app, recovery, insights and Control) or `site/site.css`
  (marketing); Control adds `control/control.css`. A rule goes to the layer of the builds whose code uses its
  classes.
- `web/src/shared/`: the API client (`api/*.ts`, types mirror the server), i18n, brand, `products.ts`,
  `roles.ts`, `templates.ts`, `links.ts`, `target.ts`, `tokens.css` and `base.css`. React 18, react-router 6,
  no UI or state library; tests with vitest in `web/src/test/`.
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

Still to build: per-key usage in the Control heartbeat, the Control pages (step 2.3b), a database per profile.
The gateway is `docker/deployments/gateway` (step C.5).

### Tables
- Kernel, in every product database: `tenants`, `platform_settings`, `audit_log`, `user_accounts`,
  `auth_grants`, `invitations`, `sites`, `sso_connections`, `sso_logins`, `support_sessions`, `subscriptions`,
  `subscription_notices`, `api_keys`, `demo_invites`, five `api_usage_*`, `runtime_request_metrics`,
  `operations_backups`, `product_activations`, `organization_data_policies`, three `privacy_*`,
  `workspace_owners`, `batches`, five `kb_*`. Code shared by profiles (privacy, `kb`) skips absent tables.
- `recovery`: `claims`, `claim_items`, `claim_decisions`, `claim_documents`, `members`, `pa_records`,
  `approval_links`, `upload_profiles` (these eight also in claims), `recovery_packages`,
  `recovery_resolutions`, `recovery_line_states`, `recovery_chats`, `clinicians`, `clinician_links`,
  `criteria_cards`, `criteria_card_versions`, `payer_criteria`, `reviewer_labels`, `style_guides`,
  `benefit_tables`, `work_events`.
- `prior_auth`: `scored_lines`, `unseen_names`, `name_aliases`, `name_translations`, `advice_cache`, `rules`,
  `rule_versions`, `rule_events`, `training_runs`, `worklist_marks`, `member_events`, `feedback` (never
  written). `insights`: `recovery_cases`, `name_aliases`, `name_translations`. `claims`: `code_mappings`.
  `documentation`: `clinical_dictation_encounters`, `dictation_samples`, `name_aliases`, `code_mappings`.
  `control`: fifteen `control_*`, kernel identity tables. Booking (retired, D1): `bookings`, `site_visits`.
- Written by two products in one database today: the claims tables (`rcm.claims`, `rcm.recovery_agent`,
  `rcm.dictation.link`), `batches` (prior_auth, insights), `kb_*`, `recovery_cases`.

### Gateway
- One nginx container on api.teriaqhealth.com (Cloudflare Tunnel) sends `/prior-auth/`, `/claims/`,
  `/documentation/` to three containers and strips the prefix (`/prior-auth/v1/score` reaches `/v1/score`);
  apps take `root_path` from `X-Forwarded-Prefix` and serve `/<prefix>/openapi.json` (in prod key routes
  only), `/<prefix>/healthz`, `/readyz`. The gateway does no authentication; bodies at most 2 MB (audio 26).

## Known limits

Tenant isolation is enforced by the application (no Postgres row-level security). Every service still shares
the subscriber web shell (step 2.5). Open items are in [BACKLOG.md](BACKLOG.md).
