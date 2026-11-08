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

## Evidence to record after activation

Confirm public HTTPS/login rendering, unauthorized API denial, production MFA challenge, current heartbeat
receipts from both servers plus Control, actual backup completion and isolated restore verification. Record
remaining limitations separately. A configured schedule alone does not prove daily execution or off-host backup.

Rollback: stop only the independent Control/reporter Compose projects. Keep their volumes and private key files.
The existing subscriber/demo stacks remain running. Preserve newer commercial/audit records before restoring
any Control snapshot; restoring old credentials can reinstate previously revoked agents.
