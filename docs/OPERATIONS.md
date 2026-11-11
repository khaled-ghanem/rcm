# Operations

How Teriaq runs today: servers, deployments, environment files, backups, Control, monitoring, the booking
service and the language model runtime. The target hosting (one server, one Compose project per deployment) is
in [MASTER_PLAN.md](../MASTER_PLAN.md), section "Hosting". Security rules are in [SECURITY.md](SECURITY.md).

Never claim backups, restores, monitoring, staging, Saudi hosting or compliance beyond what this file shows as
tested. There is no staging environment, no Saudi hosting and no real patient data on any server.

## Servers

- Subscriber server (`INSTANCE` in the Makefile): m7i-flex.large, 2 vCPU, 8 GiB, no GPU. Runs the subscribers'
  platform (`suite`) at app.teriaqhealth.com/app, the local language model, and Control at
  control.teriaqhealth.com.
- Demo server (`DEMO_INSTANCE`): t4g.small, 2 GiB plus 2 GiB swap. Runs the landing site and its booking
  service at teriaqhealth.com, and the demo platform (`suite`, synthetic data) at teriaqhealth.com/app.

- Both are AWS EC2 in us-east-1 (`REGION`). Neither has an Elastic IP: every make target asks AWS for the
  current address.
- Every Compose file binds host ports to 127.0.0.1. nginx is the only way in, so the API sets
  `FORWARDED_ALLOW_IPS: "*"`.
- The public hostnames come through a remotely managed Cloudflare Tunnel; its configuration is not in the
  repo. The Makefile's `server-public`, `server-link`, `demo-public` and `cloud-links` targets use Tailscale
  Funnel.
- SSH uses the `ubuntu` user and a key pair. Security group `teriaq-dev-ssh` allows only the owner's current
  address, and the host key is pinned per alias.
- `make server-tunnel` opens the subscriber web on localhost:9090; `make demo-tunnel` opens the demo on :9091.
- nginx access logs are off on every server, so doctor-link tokens never reach proxy logs.
- The Control proxy (`docker/products/control-cloudflare.conf`) takes the visitor address from
  `CF-Connecting-IP`. The suite nginx files trust `X-Forwarded-For` from private ranges only.

## Stacks

| Project | File | Services (memory, loopback port) |
|---|---|---|
| `teriaq` | `docker/ec2/docker-compose.yml` | `llm` (5g, 8091), `api` (4500m, 8001), `notifier`, `web` |
| `teriaq-demo` | `docker/demo/docker-compose.yml` | `api` (1600m), `reset` (nightly), `booking`, `web` |
| `teriaq-control` | `docker/products/control.yml` | `api` (512m, 8013), `maintenance`, `web` (8083) |
| reporters | `docker/products/reporter.yml` | `teriaq-subscriber-reporter`, `teriaq-demo-reporter` |
| product template | `docker/products/compose.yml` | `api` (8011), `web` (8081), `maintenance` |

Control's runtime overrides (image, limits, proxy, self-report agent) are in
`docker/products/control-runtime.yml`.

- Subscriber `api`: `RCM_ENV=prod`, profile `suite`, SQLite on a volume, inline batches, async dictation
  (`RCM_DICTATION_ASYNC=1`). Two-step sign-in is required because the environment is prod. No demo tenant.
- `notifier` runs `python -m rcm.subscriptions.notify` once a day. Mail goes out through SES only when
  `RCM_MAIL_FROM` is set; otherwise notices are logged.
- Demo `api`: `RCM_DEMO_TENANT=sandbox`, `REQUIRE_MFA=0`. `reset` runs `ml/reset_demo.py` every night. Demo
  nginx sends `/v1/site`, `/v1/site/visit` and `/v1/booking*` to `booking`, everything else under `/v1/` to
  `api`.
- The demo has no local model. Its provider is set by `make demo-llm-key` (default line in its .env: Gemini).
- Product template: LLM off, reviewer off, `REQUIRE_MFA=1`, no demo tenant, SQLite, models mounted read-only.
  It needs `RCM_DEPLOYMENT_NAME`, `RCM_ENV_FILE` and `RCM_PRODUCT_PROFILE`. It starts no reminder worker.
- `make local-docker` (`docker/docker-compose.yml`) is for a laptop only: Postgres :5433, API :8001, web
  :8082, worker, optional `llm` profile. Its ports are not bound to loopback.

## Images

- One image, `docker/Dockerfile.api`: python:3.12-slim with tesseract (Arabic and English), non-root user
  `rcm`, uvicorn with `--no-access-log`. Build arg `RCM_RELEASE` becomes an env var and the image's
  `org.opencontainers.image.revision` label.
- `docker/Dockerfile.runtime-overlay` copies only `src` onto a verified base image, for Python-only changes.
- `docker/entrypoint.sh` pulls models from S3 only when a bucket is set and `RCM_PULL_MODELS_ON_START=1`;
  every server Compose file sets it to 0.
- The web nginx serves hashed assets as immutable, HTML as `no-cache, must-revalidate`, and a missing
  `/app/assets/*` file as 404 with `no-store`.

## Deploying

Deploy from a clean Git worktree at a pushed commit. The Makefile rsyncs the working tree and labels it with
`git rev-parse HEAD`, so a dirty tree ships unrecorded changes.

- `make server-deploy`:
  1. Builds Control (`APP_BASE=/`) and the app (`APP_BASE=/app/`).
  2. Rsyncs code, rules, alembic, scripts and docker with `--delete`.
  3. Backs up the databases, runs `docker compose up -d --build`, waits up to 180 s for `/readyz`.
  4. Copies web assets without `--delete`, then `index.html` last.
- `make demo-deploy`: the same for the site, the demo app and Control; it also backs up the booking database,
  and `docker/demo/deploy.sh` re-syncs models and reference data from S3.
- `make cloud-deploy`: `server-deploy`, then `demo-deploy`.
- Helpers per server: `make server-status` (also `start`, `stop`, `ssh CMD=`, `logs SVC=`, `restart SVC=`,
  `llm-key`), the same with the `demo-` prefix, `make demo-reset` and `make demo-booking-keys`.
- `server-deploy` never refreshes models. Models reach the subscriber server through `docker/ec2/deploy.sh`,
  run on the instance, which syncs `models/` and `reference_data/` from S3.
- No make target deploys Control, the reporters or the product template: run `docker compose -f
  docker/products/...` on the host.
- Rule for web assets: never delete old hashed chunks during a deploy and publish `index.html` last. A cached
  page that asks for a removed chunk gets HTML instead of JavaScript and stays blank after sign-in. The app
  reloads once on a preload error (`web/src/app/chunkRecovery.ts`) and has an error boundary.
- After a release, test sign-in from an older cached entry page, not only signed-out pages and asset hashes.
- Rollback: keep volumes. Rollback images are tagged `teriaq-api:rollback-<date>` and
  `teriaq-demo-api:rollback-<date>`; source archives sit in `~/teriaq-releases/` on the host.

### Deploying a tag

The target way to ship (step 3.8), once the server has the `/srv/teriaq/<deployment>/` layout (step 3.3):

1. Tag a commit of `main` that passed CI: `git tag -a v2026.11.1 -m "..." && git push origin v2026.11.1`.
   `.github/workflows/release.yml` builds the image of that tag (`EXTRAS=aws,ocr`, as the server builds it),
   labels it with the tag and the commit and checks that it imports the app. Nothing is pushed or attached.
2. On the server, in the repository checkout: `scripts/deploy_tag.sh v2026.11.1 <deployment> [compose file]`.
   It refuses a dirty checkout and anything that is not a `v*` tag, checks the tag out, builds
   `teriaq-product-api:<commit>`, takes a backup when the deployment is running (`python -m
   rcm.platform.operations.backups create`, or `rcm.control.backups` for Control), restarts the compose
   project and waits up to 180 s for the API's health check.
3. `/srv/teriaq/<deployment>/compose.env` holds that deployment's compose variables (`RCM_DEPLOYMENT_NAME`,
   `RCM_PRODUCT_PROFILE`, `RCM_ENV_FILE`, ports, `COMPOSE_PROFILES`); the private env file it names stays out
   of Git and out of the script's output. `RCM_DEPLOY_ROOT` moves the root.
4. Rollback: run the script with the previous tag; its image is still tagged by its commit. The script does
   not build the web assets: a deployment with a web profile still needs its `web/dist` copied as above.

### Deployed release

Both suite stacks run runtime commit `ad93276` (profile `suite`, `/readyz` 200). Control runs Python runtime
`98f9ba7` with Compose and proxy configuration `fb7751c`. Control's build is also copied to both suite servers
but is not routed there: Control API paths answer 404 on the customer app.

## Environment files

- `~/teriaq/.env` (subscriber): written once by `docker/ec2/deploy.sh`, mode 600. JWT and hash secrets, Fernet
  data key, S3 bucket and region, the first admin, tenant `demo`.
- `~/teriaq-demo/.env`: written once by `docker/demo/deploy.sh`. Secrets and keys, no bucket (demo files stay
  on its disk).
- A product or Control env file: `docker/products/init_env.py <path> [--control]` writes fresh keys, user
  `owner` and tenant `teriaq` or `teriaq-control`, refuses to overwrite and prints only the path.
- Control's signing key: `python -m rcm.control.keys --env <Control env file>` adds `RCM_CONTROL_SIGNING_KEY`
  (mode 600; a file that already holds one is left unchanged) and prints only `RCM_CONTROL_PUBLIC_KEY=...`.
  The public key goes into every single-service product env file; the private key never leaves Control's.

- `docker/set_env.py` accepts only booking and site keys on stdin (`RCM_GOOGLE_*`, `RCM_PAYPAL_*`,
  `RCM_PAYMOB_*`, `RCM_BOOKING_*`, contact and site settings) and refuses any other key.
- `docker/set_llm_key.py` reads a provider and key on stdin (`make server-llm-key`, `demo-llm-key`,
  `local-llm-key`), hides the key at the prompt and recreates the API.
- `RCM_SCHEMA_SCOPE` (`all` default; `profile` from step 3.5): a single-service database holds only the kernel
  and its own tables.
- Keep a separately protected copy of the data key and the hash secret. Losing the hash secret breaks patient
  linkage and API keys; losing the data key makes encrypted clinical text and backups unrecoverable.

## Backups

| Kind | Tested |
|---|---|
| Pre-deploy copy (`docker/backup_db.sh`) | Runs on every deploy; same host only, not an off-host backup |
| Encrypted backup (`rcm.control.worker`) | Control only: one run, one isolated restore |
| Off-host replica (`RCM_BACKUP_REPLICA_DIR`) | Not configured anywhere |

- Pre-deploy copy: SQLite online backup inside the container, then `integrity_check`. Copies go to
  `~/teriaq-backups` on the same host (dir 700, files 600), newest 14 kept; `BOOKING=1` adds the booking
  database. On demand: `make server-backup`, `make demo-backup`, `make cloud-backup`.
- Maintenance backup: a `.tqb` archive (AES-256-GCM, SQLite snapshot, local files, configured S3 objects,
  hashes and row counts) every `RCM_BACKUP_INTERVAL_HOURS` (24), retried after 30 minutes, kept for
  `RCM_BACKUP_KEEP_DAYS` (14), always keeping the newest. The replica directory gets a checksum-verified copy.

- CLI: `python -m rcm.platform.operations.backups` (Control: `python -m rcm.control.backups`) `create |
  restore <artifact> <new dir> | record-verification <receipt>`.
- A restore writes `.restore-quarantine`; both `create_app` and `create_control_app` refuse to start while it
  exists.
- The suite stacks do not run the maintenance worker, so the subscriber and demo platforms have no scheduled
  encrypted backup. Their reporters run `--report-only`, which skips schema, backups and cleanup.
- Archives copy every object under the configured S3 prefix. `RCM_S3_PREFIX` is empty, so models are included:
  check scope and disk before enabling backups on a suite stack.
- No full application recovery is rehearsed and no RTO or RPO is defined.
- Restoring Control: (1) restore the archive into a new directory and point Control at it; (2) before clearing
  the quarantine, run `python -m rcm.control.entitlements --new-epoch --reason "<why>"` in the Control
  container, so deployments accept the restored, lower versions (each audits `epoch_changed` and keeps every
  key it already revoked); (3) re-enter in Control any organization, subscription or key change made after the
  backup, and revoke again any key revoked since then; (4) clear the quarantine and watch every deployment's
  next pull.

Volumes: subscriber `runtime-data`, `appdata`, `batches` (+ read-only models and reference data); demo adds
`demodata` and `booking`; Control `control-data`, `control-backups`; product template `product-data`,
`product-backups`. Never remove a volume during a rollback.

## Control

- Control is the Compose project `teriaq-control` on the subscriber host, with its own database
  (`RCM_CONTROL_DATABASE_URL`), volumes, secrets and operator identity, and no clinical tables. It refuses to
  start when its database equals a product database and creates only the `control` schema scope.
- Human Control routes are owner-only with two-step sign-in. Operator enrollment is manual.
- Register a deployment: `python -m rcm.control.provision --name ... --environment production|staging|demo
  --product ... --region ... --console-url ... --agent-env ... --endpoint ... --reason ...`. It refuses
  overwrites and duplicate active names.
- Entitlements: organizations, per-service subscriptions and API keys are issued in Control. Each
  single-service deployment's worker pulls its signed slice from the host of `RCM_CONTROL_AGENT_URL` every
  `RCM_ENTITLEMENT_SYNC_SECONDS` (60) with its agent key and verifies it with `RCM_CONTROL_PUBLIC_KEY`. In
  prod it fails closed (503 `entitlements_stale`) when no snapshot has verified for
  `RCM_ENTITLEMENT_GRACE_HOURS` (72). Each key may make `RCM_API_KEY_PER_MINUTE` (60) metered calls a minute.
- Reporters run `rcm.platform.operations.worker --report-only` with their own agent keys. Each mounts its
  product's database volume read-only (SQLite `mode=ro`, `query_only`), with a read-only root filesystem,
  `cap_drop: ALL` and no published ports. Each needs `RCM_MONITORED_RELEASE`, updated by hand per release.

## Heartbeats, metrics and alerts

- The agent (`src/rcm/platform/operations/agent.py`) posts aggregates to `RCM_CONTROL_AGENT_URL`
  (`/v1/control/ingest`) with `RCM_CONTROL_AGENT_KEY` every `RCM_OPERATIONS_INTERVAL_SECONDS` (60). HTTPS is
  required except for local hosts; the heartbeat schema forbids extra fields.
- Three deployments report: subscriber, demo and Control.
- Request counters are kept per minute by route template, method and status (no URLs or bodies) for 14 days.
- Alerts (`src/rcm/control/alerts.py`): heartbeat missing (300 s, critical 900 s); API or database down; disk
  85/95%; memory 90/97%; 5xx rate >= 5% over >= 20 requests; stale API reservations; quota at 80%; usage past
  the monthly plan (`monthly_overage`, critical above 105%); privacy requests and invoices overdue; a
  single-service deployment that has not pulled its entitlements for 5 minutes (critical after an hour).
  Production only: backup overdue (26 h, critical 48 h), backup failed, no replica, restore not verified in 30
  days.
- The outbox posts to `RCM_CONTROL_WEBHOOK_URL` with an `Idempotency-Key`, backing off from 30 s to 1 h,
  failed after 10 tries. No receiver is configured, so alerts are visible only inside Control. There is no
  independent uptime monitor, and Control shares the subscriber host's outage boundary.
- The subscriber disk is close to full (storage alert active).

## Booking service (the landing site)

- `rcm.booking.app:create_booking_app`, its own service with no models and its own SQLite
  (`<data_dir>/booking/booking.db` unless `RCM_BOOKING_DATABASE_URL`). Routes: `/v1/site`, `/v1/site/visit`,
  `/v1/booking/*` including the Paymob notify and return.
- Free times come from Google Calendar (freeBusy; events with a Meet link). Make the refresh token once with
  `make local-booking-google`. The Google app must be published "In production" or tokens expire in 7 days.
- Fee: `RCM_BOOKING_FEE_USD` 0 or unset means free. PayPal Orders v2 when `RCM_PAYPAL_*` is set (`sandbox` or
  `live`); the Paymob card option appears only with `RCM_PAYMOB_*` and `RCM_PAYMOB_AMOUNT` (HMAC SHA-512
  checked). Confirm works only once paid.
- Defaults: timezone Africa/Cairo, 30-minute slots, 21 days ahead, 24 h notice, 15-minute hold. Owner mails go
  through SES only with `RCM_MAIL_FROM` and `RCM_OWNER_EMAIL`.
- Page views use no cookies and are kept as daily totals per path and source (table `site_visits`). Report:
  `python -m rcm.booking.visits [--days 30]` inside the demo's booking container.
- The landing site no longer calls this service (step 3.1). It stays on the demo server until step 3.4
  removes it.

## Landing site (Cloudflare Pages)

- Pages project `teriaq-site` (`CF_PAGES_PROJECT` renames it). `.github/workflows/pages.yml` builds
  `web/dist/site` on every push to `main` that touches `web/**` and deploys it with
  `cloudflare/wrangler-action` (pinned by commit). Without both secrets the deploy job is skipped with a
  notice.
- Repository secrets (Settings, Secrets and variables, Actions; never written in Git or in a log):
  - `CLOUDFLARE_API_TOKEN`: a token with Cloudflare Pages: Edit on this one account.
  - `CLOUDFLARE_ACCOUNT_ID`: the account the Pages project belongs to.
- Repository variables (public values, all optional, same page):
  - `VITE_SITE_URL`: the site's public origin, so share previews carry absolute addresses.
  - `VITE_DEMO_URL`: `https://demo.teriaqhealth.com`, where "I have a demo key" leads.
  - `VITE_SCHEDULER_URL`: the Google Calendar booking page (https), framed on `/book`.
  - `VITE_CF_ANALYTICS_TOKEN`: the Cloudflare Web Analytics site token; unset means no beacon.
  - `VITE_CONTACT_EMAIL`: the owner's address, in the legal texts and on `/book`.
  - `VITE_SUPPORT_EMAIL`: where subscribers who cannot sign in write; the contact address when unset.
  - `VITE_WHATSAPP`: the WhatsApp number, digits only.
  - `VITE_MEETING_MINUTES`: the meeting's length in minutes (30).
  - Also read: `VITE_LINKEDIN_URL`, and `VITE_RECOVERY_URL` and `VITE_INSIGHTS_URL` (default to the
    teriaqhealth.com hosts of those services).
- `web/cloudflare/_headers` sets the CSP (the site, `calendar.google.com` in a frame, Cloudflare's analytics)
  and the security headers. A scheduler on another origin needs its origin in `frame-src`.
- `web/cloudflare/_redirects`: `/app` and `/app/*` go to `https://demo.teriaqhealth.com/` (301), because
  `teriaqhealth.com/app/` was the demo; subscribers use `app.teriaqhealth.com`. `/book/return/*` goes to
  `/book`. `npm run check:bundles -- site` fails when a redirect under `/app` leads to any other host, or when
  the CSP does not allow the scheduler.
- Order of the switch (step 3.2): the demo answers at `demo.teriaqhealth.com` first (step 3.4); the site is
  built and checked on `teriaq-site.pages.dev`; only then the apex and `www` move to the Pages project,
  because the apex leaves the demo server at that moment.

## Language model runtime

- Subscriber `llm`: `ghcr.io/ggml-org/llama.cpp:server` (floating tag) with the base
  `Qwen2.5-7B-Instruct-Q4_K_M.gguf`, `-c 4096 -t 2 -tb 2 --parallel 1`. The API calls
  `RCM_LOCAL_LLM_BASE_URL=http://llm:8080`.
- On 2 vCPU it generates about 2.2 tokens/s; a text dictation takes about 80 s end to end, which is why
  dictation runs asynchronously on CPU servers.
- Speech: faster-whisper `models/saudi_rcm_whisper_turbo_ct2`, CPU int8.
- In-process mode: `RCM_LLM_GGUF_PATH`, `llm_n_ctx` 8192, `llm_threads` 0 (llama.cpp chooses). Without weights
  or a server, every task falls back to rules and templates.
- Model choice and the verifier are in [services/documentation.md](services/documentation.md).
- `RCM_ALLOW_EXTERNAL_LLM_CLINICAL` (default off): only when set may an external provider read real tenants'
  clinical text; without it `anthropic` and `gemini` serve the synthetic demo tenant alone.

## Storage, S3 and IAM

- `scripts/aws_sync.py pull-hf | push-s3 [--dry-run] | pull-s3` moves an allowlist only: the registry versions
  an alias points to, the Qwen GGUF, Whisper CT2, tuning JSON and `data/reference` (as `reference_data/`).
  Never raw or processed data, batches or databases.
- The subscriber `.env` sets the bucket, so its batch, upload and export files go to S3 (encrypted with the
  data key through `src/rcm/batch/storage.py`).
- Instance role `teriaq-dev-ec2` with the inline policy in `docker/iam/teriaq-dev-ec2-s3-policy.json`:
  ListBucket; GetObject on `models/*` and `reference_data/*`; Get, Put and Delete on `batches/*`, `uploads/*`
  and `exports/*` only. The demo reuses it. No access keys live on the machines.

## CI

`.github/workflows/ci.yml` runs on pull requests and pushes to `main`, skips `**.md` and `docs/**`, and
cancels older runs of the same ref. Backend: Python 3.12, tesseract (its .deb files kept by actions/cache per
runner image, so a run skips apt-get update and the download), `pip install -e ".[dev,ocr]"`, `ruff check src
tests`, `lint-imports`, `pytest tests -q -n auto`. Web: Node 22, `npm ci`, `npm test`, `npm run build`,
`build:control`, `build:recovery`, `build:insights`, `npm run check:bundles`. CI does not run mypy and does
not check Compose files; `pages.yml` deploys the landing site and `release.yml` builds the image of a tag.

## Hosting in the Kingdom

Estimate only: nothing is provisioned and no provider is chosen. Oracle Jeddah and Google Dammam are
available; Azure and AWS regions in the Kingdom are announced. No in-Kingdom GPU is confirmed. The estimate
recommends Oracle Jeddah at about USD 430 a month with the local model (about USD 210 without). A production
deployment moves there when the first customer signs (see [DECISIONS.md](DECISIONS.md)).

## Known gaps

Open operational items are listed in [BACKLOG.md](BACKLOG.md), section "Operations".
