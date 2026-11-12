# Operations

How Teriaq runs today: servers, deployments, environment files, backups, Control, monitoring, the booking
service and the language model runtime. The target hosting (one server, one Compose project per deployment) is
in [MASTER_PLAN.md](../MASTER_PLAN.md), section "Hosting". Security rules are in [SECURITY.md](SECURITY.md).

Never claim backups, restores, monitoring, staging, Saudi hosting or compliance beyond what this file shows as
tested. There is no staging environment, no Saudi hosting and no real patient data on any server.

## Servers

Two servers since 2026-11-11, both AWS EC2 in us-east-1, neither with an inbound port:

- `teriaq-dev-ec2` (`INSTANCE` in the Makefile, ssh alias `teriaq`): m7i-flex.large, 2 vCPU, 8 GiB, 60 GB disk,
  4 GiB swap. It runs the demo (demo.teriaqhealth.com) and, later, a client's services, deployed only when the
  client subscribes (docs/DECISIONS.md, 2026-11-11). The owner may stop it when unused.
- `teriaq-control` (ssh alias `teriaq-control`): t4g.small (ARM), 2 GiB plus 2 GiB swap, 20 GB encrypted disk,
  always on. It runs Control (control.teriaqhealth.com) from `/srv/teriaq/control` with its own tunnel
  `teriaq-control`, so stopping the main server never stops Control. Control's signing public key is
  `AoR2JkGNebTsf3Jv0rjX7T2zux8yFfWAsKwhSEnyByI=`; the private key is in `/srv/teriaq/control/private/control.env`.
- The landing page is on Cloudflare Pages and does not depend on either server.

- No inbound port is open: security groups `teriaq-dev-ssh` and `teriaq-control` have no inbound rule. The
  public hostnames come through remotely managed Cloudflare Tunnels (`teriaq-app` on the main server for the
  demo, `teriaq-control` for Control); their routes are managed in Cloudflare, not in the repo.
- The laptop reaches the server through AWS Session Manager: `scripts/ssh_config` runs ssh over
  `aws ssm start-session` (the role `teriaq-dev-ec2` has `AmazonSSMManagedInstanceCore`; the laptop needs
  session-manager-plugin). The host key is pinned as `teriaq-dev`. The internet address of the laptop no
  longer matters.
- There is no Elastic IP; nothing depends on the public address.
- Every Compose file binds host ports to 127.0.0.1. nginx is the only way in, so the API sets
  `FORWARDED_ALLOW_IPS: "*"`.
- `make server-tunnel` opens the demo on localhost:9090 through Session Manager.
- nginx access logs are off, so doctor-link tokens never reach proxy logs.
- The Control proxy (`docker/products/control-cloudflare.conf`) takes the visitor address from
  `CF-Connecting-IP`. The demo nginx trusts `X-Forwarded-For` from Docker's gateway only.
- Retired on 2026-11-11: the subscribers' `suite` stack (app.teriaqhealth.com; database in S3 under
  `backups/retired-subscriber-app-20261111/`, volumes kept on the host until 2026-11-18) and the demo server
  (terminated; its databases in S3 under `backups/retired-demo-server-20261111/`, a snapshot kept until
  2026-11-18).

## Stacks

| Project | File | Folder on the host | Services (memory, loopback port) |
|---|---|---|---|
| `teriaq-demo` | `docker/deployments/demo/compose.yml` | `/srv/teriaq/demo` | `api` (1600m, 8101), `reset` (900m, nightly), `reporter` (384m), `web` (64m, 8180) |
| `teriaq-control` | `docker/products/control.yml` + `control-runtime.yml` | `/srv/teriaq/control` on the Control server | `api` (512m, 8013), `maintenance`, `web` (8083) |
| product template | `docker/products/compose.yml` | per client, from step 3.5 | `api` (8011), `web` (8081), `maintenance` |
| `teriaq-<service>` | `docker/deployments/service/compose.yml` | `/srv/teriaq/<service>` (from Control) | `api`, `maintenance`, `reporter` (384m), `web` (64m, recovery and insights) |
| `teriaq-gateway` | `docker/deployments/gateway/compose.yml` | `/srv/teriaq/gateway` | `gateway` (64m, 8190, host network) |

The five services' ports and memory (`src/rcm/control/slots.py`, the same table in the script and the
gateway): recovery api 8111 (1600m) and web 8211, insights api 8112 (900m) and web 8212, prior_auth 8113
(1200m), claims 8114 (1000m), documentation 8115 (900m), all behind the gateway at api.teriaqhealth.com.

Control's runtime overrides (image, limits, proxy, self-report agent) are in
`docker/products/control-runtime.yml`.

- Demo `api`: profile `suite`, `RCM_DEMO_TENANT=sandbox`, `REQUIRE_MFA=0`, SQLite on a volume, inline batches.
- Dictation in the demo runs on the server's own models (2026-11-12): `llm` (llama.cpp, Qwen 2.5 7B Q4) writes the
  form and Whisper turbo in `api` transcribes recordings; `RCM_LLM_PROVIDER=local_qwen` in compose.env. Nothing
  leaves the server. About a minute or two per dictation on 2 vCPU.
- Pausing the nightly reset during a prospect's trial: `touch /srv/teriaq/demo/flags/reset-paused` on the server
  (a deploy never wipes the trial then). Resume: delete the file, then `make demo-reset` runs a reset now.
- Trial spaces (2026-11-12): at sign-in a demo key opens the shared sample demo or its own private space (tenant
  `trial-<key id>`, rcm.api.demo_trials). A trial space accepts uploads in every service; each uploaded original is
  kept encrypted under `<data_dir>/trial-files/<tenant>/` and listed in `trial_files`. The owner lists and downloads
  a key's files (one, or all as a zip) on the demo's Admin, Demo keys page. A space is purged
  `RCM_DEMO_TRIAL_KEEP_DAYS` (30) after its key expires or is revoked; the nightly sample reset never touches it.
- The owner downloads the dictations made with demo keys (CSV, a period of at most 92 days, one key or all) from
  the demo's Admin, Demo keys page; the download is audited without its content.
  `reset` runs `ml/reset_demo.py` every night (see BACKLOG: its two sample files fail to post). The demo has no
  local model; its provider is set by `make demo-llm-key` (Gemini by default, synthetic data only).
- The demo's `reporter` sends heartbeats and host, database and backup reports to Control as deployment `Demo`
  (agent identity in `/srv/teriaq/demo/reporter.env`, made by `rcm.control.provision`).
- Product template: LLM off, reviewer off, `REQUIRE_MFA=1`, no demo tenant, SQLite, models mounted read-only.
  It needs `RCM_DEPLOYMENT_NAME`, `RCM_ENV_FILE` and `RCM_PRODUCT_PROFILE`. It starts no reminder worker.
- `make local-docker` (`docker/docker-compose.yml`) is for a laptop only: Postgres :5433, API :8001, web
  :8082, worker, optional `llm` profile. Its ports are not bound to loopback.
- `docker/ec2/` and `docker/demo/` describe the retired stacks and are kept until their volumes are deleted.

## Images

- One image, `docker/Dockerfile.api`: python:3.12-slim with tesseract (Arabic and English), non-root user
  `rcm`, uvicorn with `--no-access-log`. Build arg `RCM_RELEASE` becomes an env var and the image's
  `org.opencontainers.image.revision` label. `.dockerignore` is an allow-list: the build context holds only
  what the image copies.
- `docker/Dockerfile.runtime-overlay` copies only `src` onto a verified base image, for Python-only changes.
- `docker/entrypoint.sh` pulls models from S3 only when a bucket is set and `RCM_PULL_MODELS_ON_START=1`;
  every server Compose file sets it to 0.
- The web nginx serves hashed assets as immutable, HTML as `no-cache, must-revalidate`, and a missing
  `/assets/*` file as 404 with `no-store`.

## Deploying

Deploy from a clean Git worktree at a pushed commit. The Makefile rsyncs the working tree and labels it with
`git rev-parse --short HEAD`, so a dirty tree ships unrecorded changes.

- `make demo-deploy`: builds the demo platform for the root path (`APP_BASE=/`), rsyncs the code and the
  build to `/srv/teriaq/demo`, backs up the demo database (`docker/backup_db.sh`), then runs
  `docker/deployments/demo/deploy.sh` (models and reference data from S3, `docker compose up -d --build`).
  `/srv/teriaq/demo/compose.env` must exist; the script never creates secrets.
- Helpers: `make server-status`, `server-start`, `server-stop`, `server-ssh CMD=`, `server-ps`,
  `server-tunnel`, `demo-backup`, `demo-logs SVC=`, `demo-restart SVC=`, `demo-reset`, `demo-llm-key`.
- No make target deploys Control or a client's service: run `docker compose -f docker/products/...` on the
  host, or `scripts/deploy_tag.sh` for a tagged release (below).
- Rule for web assets: never delete old hashed chunks during a deploy and publish `index.html` last. A cached
  page that asks for a removed chunk gets HTML instead of JavaScript and stays blank after sign-in. The app
  reloads once on a preload error (`web/src/app/chunkRecovery.ts`) and has an error boundary.
- After a release, test sign-in from an older cached entry page, not only signed-out pages and asset hashes.
- Rollback: keep volumes; source archives sit in `~/teriaq-releases/` on the host.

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

### Server actions (from Control)

Control's "Main server" page starts and stops the main server and runs five actions on a deployment: Check
(`status`), Restart, Back up now (to `/srv/teriaq/<deployment>/backups`), Reset the demo (`demo-reset`, the
demo only) and Deploy (a `vX.Y.Z` tag). Stop and Deploy ask for a confirmation; the owner's sign-in is the
only other check (docs/DECISIONS.md, 2026-11-11). Control sends each action through AWS Systems Manager with
the document `teriaq-server-action`, which runs only `/srv/teriaq/bin/teriaq-action <action> <deployment>
[<tag>]`; one action runs per deployment at a time; every request and result is in Control's Activity. Long
output stays on the server in `/var/log/teriaq-action`. Deploy fetches the tag into `/srv/teriaq/src`, backs
up, copies the code to `/srv/teriaq/<deployment>/app`, builds the web pages when the deployment has `web-dist`
(old chunks kept, `index.html` last), runs the deployment's `deploy.sh` (or `docker compose up -d --build`)
and waits up to 180 s for `/readyz`.

One-time setup, by the owner:

1. The read-only clone on the main server, with a GitHub deploy key (read access only). Add the printed public
   key in GitHub (the repository's Settings, Deploy keys, write access off) before the clone, and check
   GitHub's host key fingerprint on the first connection. Nothing edits the clone; Deploy checks a tag out
   with `--force` and cleans it.

   ```bash
   sudo ssh-keygen -t ed25519 -N "" -C teriaq-server-deploy -f /root/.ssh/teriaq-deploy
   sudo cat /root/.ssh/teriaq-deploy.pub
   sudo git clone -c core.sshCommand="ssh -i /root/.ssh/teriaq-deploy -o IdentitiesOnly=yes" \
       git@github.com:khaled-ghanem/rcm.git /srv/teriaq/src
   ```
2. `make server-install`: the script to `/srv/teriaq/bin/teriaq-action` (root, 0755). Run it again after a
   change to `scripts/server/teriaq-action`.
3. The SSM document and Control's role `teriaq-control-ec2`, and the switch of the Control server to that
   role: `docker/iam/README.md`, "Control's server actions".
4. Control's settings in its private env file: `RCM_CONTROL_SERVER_INSTANCE_ID=i-016f35b58bffb5e84`, and when
   they differ from the defaults `RCM_CONTROL_SERVER_REGION` (us-east-1), `RCM_CONTROL_SERVER_DOCUMENT`
   (teriaq-server-action) and `RCM_CONTROL_SERVER_DEPLOYMENTS` (demo). No AWS key: boto3 takes the role.
   Restart Control's `api`.

Data actions, on the same page and through the same document:

- List backups (`backups`) and Restore drill (`restore-drill`): see "Backups".
- Purge an organization (`purge-org <deployment> <tenant>`): for a prospect once the free Denial X-ray is
  delivered, or an organization's data request. Control asks for the organization's name typed again and a
  reason, and refuses while it still has a trial or active subscription to that service (the next entitlement
  pull would bring it back; a cancelled one only brings back its name). On the server the image's own command
  (`python -m rcm.platform.privacy.purge`) counts first, then deletes every row of the tenant in every table
  the deployment's database holds, in one transaction, then its files (batch files, history uploads, its own
  models, papers, audio, privacy exports, and their S3 copies). It refuses the demo and platform tenants, an
  unknown tenant and an organization under a retention hold. Control keeps the receipt: counts per table,
  files removed and failed, the backups that still hold it and when they age out, who, when and why; never a
  row.
- These actions end with one `RESULT {json}` line that Control reads strictly (names, counts, times; anything
  else is refused whole). The output kept with an action and in the audit leaves that line out.
- After this change the SSM document needs its new version (docker/iam/README.md) and `make server-install`.

### Deploying and retiring a service (from Control)

When the first client subscribes to a service, the owner deploys it on the Main server page (Services, Deploy
service, a `vX.Y.Z` tag). One deployment serves every client of that service; organizations, subscriptions and
keys reach it through Control's signed pull. Control refuses a service no organization has an active
subscription to. The steps, each in Control's Activity and none with a secret in it:

1. Provision: Control makes the service's deployment (disabled until it enrolls) and a one-time enrollment
   code (15 minutes, single use). `teriaq-action provision <service> <code>` makes `/srv/teriaq/<service>/`
   with `deployment.env` (profile, ports, hostname, memory; not secret), `compose.env` (the service's secrets,
   made on the server by `docker/products/init_env.py`, kept on a later provision), `reporter.env` (the
   reporter's own secrets), `web-dist/` for recovery and insights, then exchanges the code over HTTPS at `POST
   /v1/control/enroll` for `agent.env` (Control's address, the agent key, Control's public key). An API
   service also starts the gateway.
2. Address: Control adds the hostname to the main server's tunnel (`teriaq-app`) and its DNS CNAME through
   Cloudflare's API, keeping every other route; the three APIs share api.teriaqhealth.com, added once. Without
   a token the page shows the exact step to do by hand in Cloudflare Zero Trust.
3. Release: `teriaq-action deploy <service> <tag>` copies the tag, builds `build:recovery` or `build:insights`
   into `web-dist`, syncs the models from S3, starts the stack and waits for `/readyz`. The service then shows
   Running, and Restart, Back up now and Deploy (a new tag) work on it as on the demo.

Retire backs up and stops the service (`compose down`; its volumes and folder stay, the output says where),
removes its address (the gateway's with the last API service only) and disables its deployment in Control.
Deploying it again later reuses its secrets and data.

What the owner does once:

- After this change, the SSM document's new version and `make server-install` (docker/iam/README.md,
  "Control's server actions"); no IAM change.
- In Control's private env file: `RCM_CONTROL_CLOUDFLARE_TOKEN` (a Cloudflare API token with only "Cloudflare
  Tunnel: Edit" on the account and "DNS: Edit" on teriaqhealth.com), `RCM_CONTROL_CLOUDFLARE_ACCOUNT_ID`,
  `RCM_CONTROL_CLOUDFLARE_ZONE_ID`, `RCM_CONTROL_CLOUDFLARE_TUNNEL_ID` (the `teriaq-app` tunnel), and
  `RCM_CONTROL_PUBLIC_URL` when Control is not at https://control.teriaqhealth.com. Restart Control's `api`.
  Without the token, deploys still work and the page lists the Cloudflare steps.
- After the first deploy of recovery or insights, sign in with the bootstrap admin of that service: its
  password is in `/srv/teriaq/<service>/compose.env` on the server (read it there, never copy it out), then
  set up two-step sign-in.

### Deployed release

Both suite stacks run runtime commit `ad93276` (profile `suite`, `/readyz` 200). Control runs Python runtime
`98f9ba7` with Compose and proxy configuration `fb7751c`. Control's build is also copied to both suite servers
but is not routed there: Control API paths answer 404 on the customer app.

## Environment files

- `/srv/teriaq/demo/compose.env` (the demo): mode 600, moved from the retired demo server on 2026-11-11 without
  being shown. JWT and hash secrets, Fernet data key, the first admin, the model provider; no bucket.
- A product or Control env file: `docker/products/init_env.py <path> [--control]` writes fresh keys, user
  `owner` and tenant `teriaq` or `teriaq-control`, refuses to overwrite and prints only the path.
- Control's signing key: `python -m rcm.control.keys --env <Control env file>` adds `RCM_CONTROL_SIGNING_KEY`
  (mode 600; a file that already holds one is left unchanged) and prints only `RCM_CONTROL_PUBLIC_KEY=...`.
  The public key goes into every single-service product env file; the private key never leaves Control's.

- `docker/set_env.py` accepts only booking and site keys on stdin (`RCM_GOOGLE_*`, `RCM_PAYPAL_*`,
  `RCM_PAYMOB_*`, `RCM_BOOKING_*`, contact and site settings) and refuses any other key.
- `docker/set_llm_key.py` reads a provider and key on stdin (`make demo-llm-key`,
  `local-llm-key`), hides the key at the prompt and recreates the API.
- `RCM_SCHEMA_SCOPE` (`all` default; `profile` from step 3.5): a single-service database holds only the kernel
  and its own tables.
- Keep a separately protected copy of the data key and the hash secret. Losing the hash secret breaks patient
  linkage and API keys; losing the data key makes encrypted clinical text and backups unrecoverable.

## Backups

| Kind | Tested |
|---|---|
| Pre-deploy copy (`docker/backup_db.sh`) | Runs on every deploy and on Back up now; same host only, not an off-host backup |
| Restore drill (`teriaq-action restore-drill`) | From Control, on the newest copy: integrity and row counts against live |
| Encrypted backup (`rcm.control.worker`) | Control only: one run, one isolated restore |
| Off-host replica (`RCM_BACKUP_REPLICA_DIR`) | Not configured anywhere |

- Pre-deploy copy: SQLite online backup inside the container, then `integrity_check`. From Control (Back up
  now, and before every deploy) copies go to `/srv/teriaq/<deployment>/backups`; `make demo-backup` still
  writes `~/teriaq-backups`. Both: dir 700, files 600, newest 14 kept. Control lists each deployment's copies
  (List backups): names, sizes and times only.
- Restore drill (Control, Main server page): the newest copy restored into a throwaway container of the
  deployment's own image with no network, no published port, a read-only root and no privileges; an integrity
  check and every table's row count, compared with the live database's (opened read-only); the copy removed.
  Control keeps the time, the copy's name, ok or not, the duration and the counts, and raises
  `restore_drill_overdue` for a deployment with no successful drill in 30 days. Run one at least monthly.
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
- Purging an organization does not edit any backup: the receipt lists the encrypted backups that still hold it
  (each ages out `RCM_BACKUP_KEEP_DAYS` after it was made) and the server's copies (each goes after 14 newer
  ones). Restoring such a backup brings the organization back; purge it again after a restore.
- The drill proves a copy opens and is complete; no full application recovery is rehearsed and no RTO or RPO
  is defined.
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
- Demo keys are issued in Control (page "Demo keys"). The demo's `api` pulls them every
  `RCM_ENTITLEMENT_SYNC_SECONDS` once it has three settings, all set in `/srv/teriaq/demo/compose.env` (the
  file the `api` already reads): `RCM_CONTROL_AGENT_URL` and `RCM_CONTROL_AGENT_KEY`, the two lines of
  `/srv/teriaq/demo/reporter.env`, and `RCM_CONTROL_PUBLIC_KEY`, Control's public key (the one the service
  deployments verify with). The demo must be registered as product `suite`, environment `demo`. To switch:
  append the three lines, run `docker compose up -d api` for the demo, issue a key in Control, and wait for
  "The demo last pulled its keys" on the page. Until then the demo keeps its own keys and its own page. After
  it: the demo's page only lists, keys made on the demo before work until they expire and cannot be revoked
  from Control (they are not Control's), and a revocation in Control stops the key at the next pull (a session
  already open lasts up to `RCM_SESSION_MINUTES`). Rotating the agent key in Control means changing it in both
  files. To go back, delete the three lines and restart `api`.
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

## Booking service (retired)

- `rcm.booking` (Google Calendar free times, PayPal, Paymob, page views) served the old landing page. Since
  2026-11-11 the site is static on Cloudflare Pages and books through a free Google Calendar booking page;
  the booking container is gone with the demo server, and its database is in S3. The package, its routes
  and `docker/set_env.py` are still in the code until a cleanup step removes them (BACKLOG).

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
