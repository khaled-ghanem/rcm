# Operating the independent products and Control

These are reviewed local instructions and templates, not a record of deployments or an SLA. The existing demo
continues to use `suite`. No real customer data, external notifications or paid infrastructure were created for this work.

## Deployments and identity

Use a separate hostname, Compose project, private env file, database, encryption/signing/hash keys, file prefix,
backup location and operator/customer accounts for each deployment. Staging uses the same template with a distinct
project name, ports and secrets. Start with synthetic data. A `staging` label alone does not isolate anything.

Create private credentials outside the repository with `docker/products/init_env.py`. Use `--control` for Control.
The file is 0600, printed values are forbidden, existing files are not overwritten. Preserve recovery copies of all
encryption and hashing keys independently of the server. Losing the hashing key breaks patient linkage and API keys;
losing the data key makes encrypted clinical data and backups unrecoverable.

- Recovery/Prediction API: `docker/products/compose.yml`, with `RCM_PRODUCT_PROFILE=recovery` or `prediction`.
- Control: `docker/products/control.yml`, factory `rcm.control.app:create_control_app`.
- Build Recovery at the root of its own domain: `cd web && APP_BASE=/ npm run build:app`.
- Build Control: `cd web && APP_BASE=/ npm run build:control`.
- The Recovery template's UI mount points directly to `web/dist/app`, not its parent directory.
- The Control template points to `web/dist/control`. It is a separate build and uses separate browser session storage.
- `RCM_DEPLOYMENT_NAME`, `RCM_ENV_FILE`, `RCM_API_PORT` and `RCM_WEB_PORT` must be distinct for each environment.

Both templates bind their host listeners to loopback. Put them behind reviewed TLS termination with independent
DNS names. The outer proxy must overwrite `X-Forwarded-For` and `X-Forwarded-Proto`, restrict access to the local
listener, disable logging of raw physician-token URLs and set appropriate TLS/security headers. These templates do
not configure certificates, DNS, firewall rules or cloud access. Do not expose the raw API port publicly.

The API image creates writable database, Control and backup directories for its non-root runtime user. The
maintenance service starts independently of readiness, so a missing PA model cannot prevent failure reporting or
backups. Review resource limits and model readiness before accepting traffic. Compose startup checks do not measure
clinical model validity, throughput or an operational RPO/RTO.

The current SQLite schema has additive bootstrapping and product migration `0031`. Control has a scoped bootstrap
and must not run the clinical Alembic chain. Back up before an upgrade. Do not downgrade by dropping accounting or
privacy tables; use the reviewed pre-release backup and reconcile subsequent writes.

## Connect the deployments

1. Sign into Control using its bootstrap operator account. Complete MFA enrollment before operating production.
2. Register each deployment. The agent credential is returned once; keep it only in that deployment's private file.
3. Set `RCM_CONTROL_AGENT_URL=https://<control-host>/v1/control/ingest` and `RCM_CONTROL_AGENT_KEY` privately.
4. The maintenance worker samples every `RCM_OPERATIONS_INTERVAL_SECONDS` (default 60). It sends bounded counts,
   organization names, service subscriptions, usage, activation and privacy status counts. It sends no patient rows,
   claim references, documents, bodies, full URLs or database credentials. Telemetry rejects unknown fields.
5. Confirm reports are current. The interface marks reports missing after five minutes. Registration does not prove
   a deployment is reachable. Region is operator-entered metadata, not proof of Saudi residency.
6. Register Control itself as another deployment and configure its worker to report to its own HTTPS ingest URL if
   you want its database/backup/host status on the same screen. Monitoring Control only from itself cannot detect
   its complete outage; an independent uptime monitor and delivery channel are required for that case.

For initial filesystem-operator setup before human MFA enrollment, use `python -m rcm.control.provision` inside
the independent Control runtime. Supply `--name`, `--environment`, `--product`, `--region`, `--console-url`,
`--agent-env /private/<deployment>.env`, `--endpoint https://<control-host>/v1/control/ingest` and a recorded
`--reason`. It records `bootstrap:deployment-registration`, shares the HTTP registration service, prints no
credentials, and refuses file overwrite or duplicate active names. It does not create a human token, enroll MFA,
or rotate an existing identity. Ongoing administration uses the authenticated UI/API.

Where only telemetry is authorized, use `docker/products/reporter.yml` with a dedicated agent env file, the existing
product network and a read-only mount of its SQLite volume. `--report-only` uses SQLite `mode=ro` and `query_only`
and skips schema changes, storage setup, backups and cleanup. Its independent validation secrets are unrelated to
product sign-in or encryption keys. It cannot decrypt clinical fields. Postgres requires a separately reviewed
read-only database role; this reporter mode currently supports existing SQLite files only.

`docker/products/control-runtime.yml` adds resource limits and a self-reporting env file to the Control template.
This activation override uses `control-cloudflare.conf`: its loopback listener must be published only through
Cloudflare Tunnel, which supplies the visitor IP. It replaces arbitrary forwarded-IP chains and fixes the outer
scheme to HTTPS. Use the generic proxy template with a reviewed IP policy for a different TLS gateway.
Its image can use `docker/Dockerfile.runtime-overlay` for Python-only changes without changing dependencies; pin
the verified base image and build separately on each target architecture. Start with `up --no-build api web`,
register agents, then start maintenance. The self-report file contains only agent URL/key and must not override
Control's authentication or encryption keys. A reporter is not evidence that backup scheduling is enabled.

Each deployment has its own rotatable, revocable credential. Historical usage is stored centrally per organization,
service and month. The agent republishes the current and two previous months; local usage history is retained. A
control outage longer than that window requires reconciliation from the product ledger before invoicing.

Control tracks licenses reported by products. Provision organizations, service subscriptions, branches, API plans
and workspace ownership through the relevant product's audited owner console. Control does not directly run SQL
against products or accept remote shell commands. Disabling an agent disables reporting, not a customer license.

## API licensing and accounting

Create an organization and explicit service subscription, then set its API plan in that product's owner console.
Production Prediction requires an explicit plan even for unlimited use. The hospital administrator issues a scoped,
expiring key, optionally restricted to a branch. A registered facility/provider ID must match the key and plan.

`POST /v1/score` and `POST /v1/claims/check` count completed service-line checks. Reserved work is displayed separately.
A failed computation releases its reservation. Per-minute limits and monthly limits are SQL-based across workers
and all keys of an organization. Historical completed counters are durable; a restart does not reset them.

Use a stable ASCII `Idempotency-Key` for retries of the same input. A successful retry returns the original encrypted
result for up to 24 hours and adds no usage; different inputs with the same key return 409. Concurrent processing
returns 409. After result expiry, that key returns a conflict instead of silently charging again. A retry after failed
work can run again. Prediction results with a stable patient identifier receive an organization-scoped hashed patient link for rights
requests. In production Prediction, caching clinical responses also requires that identifier. Older unlinked scores
are reported as a privacy coverage gap and need manual reconciliation. A disabled plan also blocks cached replays.

A key identifies the contracted organization and registered provider. It cannot prove that a reseller did not relabel
another hospital's patient input. Use separate facility credentials, HIS integration agreements, request correlation
and volume audits. Do not promise technical proof of source authenticity without a hospital-controlled identity or
signed source integration. Predictive validity and usage accounting are different release gates.

Money is recorded in SAR minor units. Contracted MRR is the current live contract position; outstanding balances
include all invoice periods. Monthly collected cash is recorded payments minus recorded refunds; net cash subtracts
recorded expenses. These are not automatic cloud invoices, payment gateway settlements, statutory accounts or
ZATCA e-invoices. Corrections void entries or record refunds with an audit trail; they do not rewrite collected cash.

## Backups, replicas and restore verification

`python -m rcm.platform.operations.worker` schedules a successful backup every 24 hours by default, retries after
30 minutes and keeps 14 days of older completed artifacts while preserving the newest completed one. The code is
installed by the template; prove execution, retention and notification delivery on each real server before sign-off.

Backups contain an online SQLite snapshot plus associated local files and current object-store files. The entire
archive is authenticated AES-256-GCM ciphertext with file hashes and row counts inside it. Files changed during the
copy cause failure. This is not an atomic distributed snapshot of database plus S3, nor a backup of all S3 versions.
Database and key copies alone do not cover deleted object versions, external processors or files outside the data root.

The worker retains names of failed artifacts, including replica failures, so retention can remove those copies
instead of leaving an orphan that permanently blocks a privacy request. Acquiring the backup filesystem lock marks
an abandoned running backup as interrupted before the next snapshot.

The default backup Docker volume is on the same host. To configure a replica, mount a separately protected target
into both API/maintenance containers and set `RCM_BACKUP_REPLICA_DIR` privately. A copied file count does not prove
independent storage, permissions, immutability or geographic residency. Do not put replicas or live secrets inside the
source data tree. Review backup access and key escrow separately from application-user access.

Commands, executed with the intended deployment's private environment loaded:

```bash
python -m rcm.platform.operations.backups create
python -m rcm.platform.operations.backups restore /protected/backup.tqb /isolated/restore-check
python -m rcm.platform.operations.backups record-verification /isolated/restore-check/.restore-receipt
```

The restore target must not exist. Authentication precedes extraction; traversal, symlinks, duplicates, mismatched
files and corrupt SQLite are refused. Verification checks SQLite integrity, recorded row counts, file hashes and
sample decryption of clinical columns. `record-verification` accepts the encrypted receipt only for a matching
completed source artifact. It proves storage restoration, not successful application acceptance.

Every restored data directory is quarantined. Both application factories refuse to serve it while
`.restore-quarantine` exists. Before promoting a restored product:

1. Stop source ingestion and workers; preserve the latest deletion registry from outside the restored snapshot.
2. In isolation, reconcile the current `privacy/deletion-registry.bin` with restored records and object copies so
   post-backup erasures cannot reappear. Shared legacy files or unindexed uploads need explicit reconciliation.
3. Reconcile writes after the backup, clinical attachments, licenses, API reservations and key revocations. A
   restored identity database can contain an older password or key state; rotate/revoke appropriately.
4. Run the application on synthetic acceptance checks, inspect the intended data/DB paths and record the operator,
   incident/change reference, evidence and results in the release record. The canonical database snapshot restores
   to `db/rcm.db`; Control's normal database path differs and must be explicitly configured before starting it.
5. Release quarantine only after that operator review and the controller's reconciliation have been recorded.

Automated reconciliation and release of quarantine are not implemented. This is an explicit operational gate,
not an instruction to remove the marker to bypass privacy review. Keep the fresh deletion registry independently
protected and recoverable. Test the complete recovery procedure on the chosen hosting setup before contractual RTOs.

For an S3 source, the current implementation downloads full current objects each snapshot. Budget for GET requests,
object storage, archive storage and transfer/retrieval; it is not incremental. Use least-privilege IAM, TLS, server-side
encryption, public-access blocking and reviewed bucket/prefix separation. Protected access logs or CloudTrail data
events plus operational alarms are recommended; logging and monitoring can incur additional cost. No bucket, KMS,
CloudTrail or CloudWatch configuration was created by this work.

## Alerts and delivery

Alert evaluation runs in the Control worker as well as the dashboard. It covers missing reports, API/DB failure,
disk/memory thresholds, stale API reservations, monthly quota thresholds, privacy response deadlines, overdue
invoices, backup age/failure, missing replica reports, old restore evidence and elevated API 5xx rates.
Acknowledgement records responsibility and does not resolve an unhealthy condition. Recovery resolves it.

Set `RCM_CONTROL_WEBHOOK_URL` privately to an approved HTTPS receiver. It receives aggregate alert metadata only,
with a stable `Idempotency-Key` for deduplication. The durable outbox retries failed delivery with backoff and marks
sent only after a successful receiver response. No configured URL is shown as an explicit disabled-channel notice.
The interface shows events without confirmed delivery. After ten failed attempts, the operator can requeue failed
events with an audited reason after repairing the receiver; the event identity stays stable. A webhook acknowledgement
alone does not prove an email, message or pager reached a person. Simulate an incident,
observe delivery at the actual destination and record its evidence before calling notifications operational.

## Privacy and workspace operations

A tenant is one workspace. Owner, admin and member are organizational responsibilities; Recovery preparer,
physician and approver permissions remain separate. An owner must transfer to an active same-organization admin
before being demoted or disabled. Another organization administrator cannot take over ownership by resetting
the owner's password, email or MFA; owner recovery uses the platform operator's audited path. Multi-admin initial ownership requires explicit assignment by the product owner.
Transfers require the current password, workspace identifier and MFA when enabled. Support sessions cannot transfer
ownership or execute privacy requests. Changes are recorded in the product audit log.

The administrator records the signed processing reference, purpose, lawful basis, retention obligations and any
legal hold. Model-training authorization is separate and defaults off. Recording an agreement does not replace
patient consent when required or execute automatic clinical retention erasure. Production independent products
require a recorded processing agreement before new clinical processing.

A rights request needs a stable patient ID, identity verification evidence, independent approval by default and
reauthentication to execute. Exports contain only records linked to that patient and organization, protected and
available for 24 hours. Download is not recorded as delivery. Partial coverage cannot be marked fully delivered.

Live erasure clears linked records/files and encrypted retry responses, creates a hashed tombstone and waits for
backups/processors/version verification. A failed file delete remains a durable retry task. Retained old backups
block final completion. Unindexed batch/training/dictation files and training runs without subject lineage are reported as coverage gaps and block automatic
erasure before deleting live records. The controller must reconcile external copies and record evidence. The UI
remains available to the hospital administrator after subscription expiry so rights requests are not license-gated.

Current limits: automated retention-based clinical erasure, historical training/model unlearning, extended/refused
request correspondence, automated restore reconciliation and third-party erasure integrations are not implemented.
No implementation here establishes complete Saudi compliance, independent security certification or Saudi hosting.

## Primary references

- [AWS SaaS control and application planes](https://docs.aws.amazon.com/whitepapers/latest/saas-architecture-fundamentals/control-plane-vs.-application-plane.html)
- [OpenTelemetry sensitive telemetry](https://opentelemetry.io/pl/docs/security/handling-sensitive-data/)
- [Saudi implementing regulation](https://www.uqn.gov.sa/details?p=23595)
- [S3 security practices](https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html)
- [S3 monitoring](https://docs.aws.amazon.com/AmazonS3/latest/userguide/monitoring-overview.html)
- [S3 pricing categories](https://aws.amazon.com/s3/pricing/)
