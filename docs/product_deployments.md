# Independent Recovery and prediction deployments

Reviewed 2026-11-07. These are deployment foundations, not a declaration of commercial, security or regulatory
readiness. See [the B2B review](commercial/20261107/b2b_readiness_ar.md) for release blockers. Existing demo and
subscriber deployments retain the default `suite` profile. Nothing in this change provisions or deploys a server.

## Product boundaries

| Profile | Published product operations | Dependencies omitted at startup |
|---|---|---|
| `suite` | Existing services and demo behavior | None |
| `control` | Independent operator application and aggregate operations/commercial records | All clinical services and patient tables |
| `recovery` | Recovery, claim intake and evidence, physician links, Recovery reports, shared administration | PA models, claims risk models, dictation, booking database |
| `prediction` | `POST /v1/score`, `POST /v1/claims/check`, code lookups, model/rule/reference administration, accounts and API keys | Recovery and triage engines, dictation, booking database, language-model advice |

`RCM_PRODUCT_PROFILE` is validated as one of those names. Unrelated operations are removed from route dispatch and
generated OpenAPI. A removed operation can return 405 where its path also matches a retained route using another
HTTP method. In production the restricted profiles require explicit service subscriptions; they do not inherit the
suite's legacy fallback that opens services without subscription records. The authenticated `/v1/me` response
intersects subscriptions and user roles with the deployed product. The server still checks tenant, role and service
access independently of what the UI shows.

Each product runs a separate instance of the existing application with its own database, volumes and credentials.
This is a shared codebase, not a microservice rewrite. The Recovery frontend reuses the app build and displays the
services reported by its backend. Some owner administration screens still describe the wider suite. Separate binary
artifacts, a dedicated partner portal and an independently themed Recovery UI remain future work.

Recovery readiness checks the database and does not require PA models. Prediction readiness requires the PA model
and database. It does not certify model accuracy or real-data claims readiness. Claims check retains its existing
rules-only fallback and hides unvalidated synthetic probabilities. Scoped expiring keys, durable SQL usage and quotas now live in `rcm/platform/metering`. The independent operator
ledger records contracts, invoices, payments, refunds and costs; it does not connect payment or cloud billing automatically.

## Prepare an isolated instance

Use a new server or isolated project, a new private environment file, different host ports and its own hostname.
Do not reuse the demo database, secrets, uploaded files or S3 prefix. Staging also needs its own project name,
credentials and data store. Use synthetic data in staging until the data handling is approved.

From the repository root, create a private configuration outside Git:

```bash
.venv/bin/python docker/products/init_env.py /srv/teriaq-private/recovery.env
```

The helper creates a mode-0600 file and refuses to replace an existing file or write within the repository. It creates
fresh signing, hashing and encryption keys plus an owner bootstrap password. It prints the path only. Retrieve the
password privately, enroll MFA on first sign-in, and create named customer organizations and subscriptions from the
owner console. Configure contact/support email and a mail provider in that private file before sending invitations.
Keep a separately protected recovery copy of the encryption and hashing keys; a database backup alone is insufficient.

Build Recovery at the root of its independent domain:

```bash
cd web
APP_BASE=/ npm run build:app
```

On the deployment host, set these nonsecret variables to actual absolute paths:

```bash
export RCM_DEPLOYMENT_NAME=teriaq-recovery-staging
export RCM_ENV_FILE=/srv/teriaq-private/recovery.env
export RCM_PRODUCT_PROFILE=recovery
export RCM_MODELS_DIR=/srv/teriaq-recovery/models
export RCM_WEB_DIST=/srv/teriaq-recovery/web-dist
export RCM_API_PORT=8011
export RCM_WEB_PORT=8081
docker compose -f docker/products/compose.yml --profile recovery-ui config --quiet
docker compose -f docker/products/compose.yml --profile recovery-ui up -d --build
```

Run Compose commands from the repository root. Copy the contents of `web/dist/app` to
`/srv/teriaq-recovery/web-dist` first. The model directory may be empty for Recovery. The template does not start
a language model, accept demo sign-ins or pull files from S3 on startup. AI processing is deliberately disabled in
this baseline; enabling it requires a customer-specific data-flow and capacity review. Local rules and clinical
evidence checks remain available. This template uses SQLite and a single application instance; no HA or throughput
SLA has been established.

For prediction, generate another private environment file and use another deployment name and port:

```bash
export RCM_DEPLOYMENT_NAME=teriaq-prediction-staging
export RCM_ENV_FILE=/srv/teriaq-private/prediction.env
export RCM_PRODUCT_PROFILE=prediction
export RCM_MODELS_DIR=/srv/teriaq-prediction/models
export RCM_API_PORT=8012
docker compose -f docker/products/compose.yml config --quiet
docker compose -f docker/products/compose.yml up -d --build
```

Do not enable `recovery-ui` for API-only prediction. Install the approved model registry under the read-only models
directory before expecting prediction readiness. Record the exact release and model versions. Keep image tags
distinct when releases differ. This template starts no subscription-reminder worker; schedule that separately with
the product's own configuration and database if reminders are part of the agreed service.

The application ports bind to loopback. Production needs TLS ingress, verified proxy forwarding and monitoring;
there is no public endpoint until that infrastructure is configured. Never publish port 8000 directly. The template
disables Uvicorn's raw access log and the application uses route templates. Review and redact the outer proxy and
nginx logs too: the reused nginx configuration has not been certified safe for physician-link URLs. Request IDs
must not contain patient identifiers. Customer data-location and third-party processing approvals are still required.

## Acceptance before using real customer data

1. Create hospitals A and B with separate keys and subscriptions. Test that key A cannot score as B, read B, invoke
   administration or use an unlicensed service. A revoked or expired subscription must fail. Verify branch restrictions
   and hospital-controlled source identity; a tenant ID supplied by a reseller is not source attestation.
2. In Recovery, upload a synthetic answered claim, prepare an evidenced draft, require the correct desk's review,
   test four eyes, record sending, import a partial answer and reconcile collected cash separately from acceptance.
3. In prediction, send a valid canonical request, malformed input, an unknown payer/service, duplicate retries and an
   outage. Check hospital workflow continuity when prediction is unavailable. No unvalidated probability may be sold.
4. Restore an encrypted database and the associated files into a separate environment with the protected keys.
   Verify readable evidence, permissions, row counts and one full workflow. Record actual recovery time and data loss.
   `integrity_check` alone is not a restore drill. Schedule daily backups, off-host protection and failure alerts.
5. Configure monitoring for 5xx, latency, model unavailability, full disks, backup failures and expiring subscriptions.
   Trigger one failure and verify the alert reaches the responsible operator without PHI or credentials.
6. Finish the API usage ledger, retry/idempotency contract, privacy requests/retention, billing procedure and release
   security review described in the B2B report. Do not call a Compose configuration an operational staging environment.

## Validation of this change

Product-boundary tests cover omitted dependencies, route dispatch/OpenAPI, filtered visible services, absent
subscriptions in restricted production, shared-route entitlement isolation, database readiness and safe application
access logs. Existing suite API tests exercise the default behavior. Compose configuration is validated for both
profiles. No new product container or external server has been launched by this change; full deployment acceptance
and load tests remain outstanding.

Local verification on 2026-11-07:

- Final product-profile and access-model run: 14 passed. This includes a real scoring call with a test model and a
  hospital key, rejection of another tenant, and refusal after subscription expiry. Administration subscription views
  are filtered to the deployed product and do not advertise legacy grants in restricted production.
- Scoring API, wrong-call route sweep, product profiles, Recovery workflow and outcomes run: 46 passed. The sweep
  exercises the existing suite's registered routes with several callers and malformed inputs.
- Broader authentication, MFA, API keys, administration, claims/Recovery APIs, subscriptions and encryption run:
  93 passed, 1 skipped. These runs overlap; their counts must not be added as a unique test total.
- Ruff passed for `src`, `tests` and the configuration helper; mypy passed for all 245 source files; `git diff --check`
  passed. No frontend code changed in this review.
- Both Compose profiles passed configuration validation. The private-file helper was checked for valid production
  settings, mode 0600, refusal to overwrite, refusal to write into the repository and absence of secret values in output.

The full backend suite was not rerun in this review. Neither Compose validation nor a passing unit/API run replaces
the operational acceptance steps above.

See the [architecture map](engineering/20261107_architecture.md) and [operating runbook](engineering/20261107_operations.md)
for the independent Control template, metering, workspace/privacy flows and backup/notification release gates.
