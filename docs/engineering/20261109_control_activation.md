# Independent Control activation

Requested on 2026-11-09 (Africa/Cairo). The separate hostname is `control.teriaqhealth.com`. The operator added
its published application route to the existing subscriber Cloudflare tunnel, targeting `http://localhost:8083`.

The deployment uses a separate Compose project, database, data/backup volumes, encryption/signing/hash secrets
and operator identity on the existing subscriber server. Existing subscriber/demo applications remain on `suite`
at their previously verified runtime revision. No new instance or paid cloud resource is requested.

## Reviewed changes

- Audited initial deployment registration writes agent credentials only to protected files, rejects overwrites and
  duplicate active names, and shares the HTTP registration service. It cannot bypass a human MFA challenge.
- Read-only reporters mount only the product database volume, receive no product secrets, expose no ports and
  use SQLite read-only mode plus `query_only`. They do not run schema migrations, backups or privacy cleanup.
- Python-only overlay images reuse each architecture's verified runtime dependencies. Resource limits bound
  Control and reporter memory/CPU use. Existing customer/demo containers do not need replacement.
- Control maintenance retains its own deployment identity and encryption keys when adding a self-reporting key.

Authorization/isolation review: human Control endpoints remain owner-only and production MFA stays enabled.
Each reporter has a separately revocable ingestion identity. The central schema contains operational/commercial
and operator-authentication records, without clinical tables. Telemetry accepts a strict aggregate schema.
There is no clinical database migration or new remote execution channel in this activation.

Validation before activation: 57 platform tests passed, including denied writes, provisioning rollback, identity
separation, existing owner/MFA/telemetry denial tests, privacy, backups and metering. Ruff and mypy passed for
the changed Control/operations paths. No frontend source or dependency changes are included.

## Verified activation

Activated at approximately 2026-11-08 22:58 UTC (2026-11-09 00:58 Cairo).

- Python runtime: `98f9ba7a0e93b8e38da9bd41555a1cd10c5211f3`. Compose/proxy configuration:
  `fb7751c9224c998f2348ad260f875ca33d322386`. Runtime overlays were built and revision-checked on amd64/arm64.
- Subscriber host: `teriaq-control` project, API on loopback 8013 and web on loopback 8083. Separate
  `teriaq-control_control-data` and `teriaq-control_control-backups` volumes; no clinical database mounts.
- Product reporters: `teriaq-subscriber-reporter` and `teriaq-demo-reporter`, with dedicated credentials,
  read-only root filesystems and read-only mounts of the existing DB volumes. No published ports.
- Public Control page and readiness: HTTP 200. Anonymous overview: 401. Clinical/old owner routes: 404.
  Correct initial operator credentials return an MFA enrollment challenge without an access token. A pre-MFA
  ticket receives 401 on the overview. Human MFA enrollment was not automated.
- Fresh Chrome rendered the Arabic sign-in form at desktop/mobile sizes, with RTL, no horizontal overflow and
  no uncaught JavaScript errors. Existing subscriber/demo login pages remained HTTP 200.
- Three current deployment receipts were confirmed: subscriber, demo and Control. All report API/database
  readiness. Product releases remain `ad93276`. Demo/platform organizations are excluded; real customer count
  is currently zero. Money must be entered through audited contracts/invoices/payments, not invented.
- Three initial registrations have operator audit records and recorded reasons. The Control schema has no
  `claims`, `claim_items` or `api_usage_operations` tables. Product database schemas were not changed.
- Control's initial encrypted backup completed, 6,760 bytes. Authenticated isolated restoration passed SQLite
  integrity and file checksums, and its signed verification receipt was recorded. No clinical columns exist to
  sample-decrypt. Quarantine remains on both isolated restore directories; neither was served as an application.
- A protected encrypted artifact and recovery-key copy were transferred to the owner's workstation. A second
  storage restore there passed authentication, SQLite integrity and checksums. This is a manual off-host copy,
  not automatic replication, immutable storage, an application acceptance test or an RTO commitment.
- Observed memory: Control API about 192 MiB, maintenance 115 MiB, reporter 109 MiB and nginx 3 MiB. New
  containers had zero restarts/OOM events. No instance resize or new paid cloud resource was used.

The protected initial access file is outside Git at `~/.config/teriaq/control-access.json` on the workstation;
full recovery secrets are kept separately under `~/.config/teriaq/private/`. Values were not printed or bundled.
Server private files live under `~/teriaq-control/private/` and `~/teriaq-reporting/private/` as applicable.

## Open operational controls

- Control's worker schedules encrypted backups every 24 hours; only the initial execution has been observed.
  Its replica count remains zero because the manual workstation copy is not a configured automatic replica.
- Product reporters do not schedule product backups. Earlier manual deployment snapshots exist, but there is
  no completed run in the new product backup ledger. The resulting backup/restore alerts are intentional.
  Review object-store scope and disk capacity before enabling product backup jobs; the current backup path
  copies all current configured S3 objects, including model artifacts if they share that prefix.
- Subscriber storage was about 89.4% used with 3.17 GB free. The storage alert is a real condition.
- External notification delivery and an independent Control uptime monitor are not configured. Alerts appear
  inside Control; no email/Slack delivery is claimed. Control shares the subscriber host's outage boundary.
- Routine product releases must update each reporter's `RCM_MONITORED_RELEASE` to match the application.
  Runtime-image revision and monitored application revision are deliberately separate.
- No staging, Saudi data residency, payment gateway, full privacy erasure or clinical prediction validation is
  established by this activation.

Rollback: stop only the independent Control/reporter Compose projects. Keep their volumes and private key files.
The existing subscriber/demo stacks remain running. Preserve newer commercial/audit records before restoring
any Control snapshot; restoring old credentials can reinstate previously revoked agents.
