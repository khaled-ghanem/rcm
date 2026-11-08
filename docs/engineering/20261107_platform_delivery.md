# Platform and product delivery

Authorized 2026-11-07: implement an independent operator platform, API metering, operations/backups/alerts, privacy,
Recovery workspaces and roles, and clearer product code boundaries. Existing demo remains on `suite`.

Deployment follow-up: [verified existing-stack release on November 9](20261109_release.md).
Standalone product activation remains separate.

[Architecture map](20261107_architecture.md) | [Operating runbook and limitations](20261107_operations.md)

## Delivered locally

| Area | Implementation | Evidence |
|---|---|---|
| Independent Control | Separate API, table allowlist, operator authentication/MFA, frontend build and browser session storage | Control API tests; separate build; desktop/mobile Arabic browser review |
| Usage and licenses | Atomic SQL reservations and limits per tenant/service/month, retry deduplication, encrypted 24-hour responses, scoped expiring keys and provider/branch binding | Concurrent quota and duplicate tests, expiry/revocation, branch-prefix collision and disabled cached retry tests |
| Financial records | Integer SAR contracts/invoices/payments/refunds/costs, deduplicated payment references, atomic balances, audited void/cancellation | Overpayment concurrency, refund reconciliation and correction tests |
| Operations | Allowlisted outbound deployment telemetry, DB/API/host status, usage history, alerts and durable notification outbox | Reordered/repeated report tests, extra patient-field refusal, acknowledgement/recovery and notification retry tests |
| Backups | Authenticated whole-archive encryption, consistent SQLite snapshot, files, checksum replica and isolated restore receipts | Tamper/path traversal refusal, row/file/decryption checks, key rotation and mock object-store tests |
| Workspace | Existing tenant/branch/clinical roles plus explicit ownership, transfers, password/MFA confirmation and owner protection | Multiple-admin ownership refusal, cross-tenant transfer denial and live account-role revocation tests |
| Privacy | Recorded agreement/retention/hold, training authorization, verified requests, independent approval, scoped temporary exports, linked erasure and tombstones | Isolation, identity, four-eyes, hold, legacy coverage, prediction linkage, file cleanup and late-response redaction tests |
| Architecture | Product controllers moved into `rcm/products`; shared administration/security/operations in `rcm/platform`; old imports remain shims | Existing route tests and product dispatch/OpenAPI boundaries |
| Migration and CI | Additive product migration 0031, independent Control bootstrap and third frontend build in CI | Legacy key preservation and idempotent migration test; Compose configuration validation |

## Validation record

- Full backend baseline: 1367 passed, 3 skipped. A later full run after adding prediction-to-patient linkage
  reported 1377 passed, 3 skipped and one failure: the new hashed link was missing from the explicit audit-column
  allowlist. The allowlist was updated and that exact test passed on rerun (1 passed). This is an actual resolved
  failure; the later full-run result is not represented as an uninterrupted green run.
- Final focused backend validation after that correction: 73 passed, covering all platform modules and the scoring
  API, including the actual hashed patient-link write. Additional platform/scoring/product-boundary regression run: 79 passed;
  operation/backup follow-up: 18 passed; ownership/authentication/MFA/session follow-up: 36 passed. These runs overlap; do not add their counts as distinct tests.
- Final frontend: 251 tests passed across 30 files. App, marketing and Control production builds passed. Vite reports
  large-chunk advisories; no bundle size or load-testing claim is made.
- Ruff and mypy passed (295 source files); `git diff --check` passed. Migration tests preserve existing keys and
  score records, add the patient link/index, and tolerate reapplication.
- Local Chrome review used fresh synthetic identities and databases only. Arabic desktop 1440px and mobile 390px:
  no uncaught JavaScript errors or document-level horizontal overflow on the five reviewed screens. English direction
  switching was checked. Browser workflows confirmed self-approval refusal and a payment/refund restoring the original
  synthetic balance. [Review images and record](20261107_preview/README.md).
- Both Compose templates passed `docker compose ... config --quiet` using an empty, nonsecret validation env file.
  No deployment, certificate/DNS change, real customer data access or cloud resource creation was performed.

## Release review

- Product and operator databases are separate. Control has no clinical tables, patient routes, raw log viewer, SQL
  console or remote execution interface. Each reporter authenticates independently; unknown payload fields fail closed.
- Authenticated tenant identity governs access; input tenant IDs do not grant access. Roles and keys are read live.
  New Prediction production requires an explicit subscription and API allowance, including explicit unlimited use.
- Operational logs and request counters use route templates. Unexpected failures count as 500 responses without
  recording their exception text, raw physician links or request values.
- New prediction audit rows have a hashed patient link when the source includes a stable identifier. Unlinked
  historical predictions, shared batch exports, training uploads/models and dictation samples are privacy gaps,
  not silently completed exports or erasures.
- Organization administrators cannot reset the workspace owner's password/email/MFA to take ownership indirectly.
  Recovery of the owner uses the product platform operator's existing audited path.
- Approval, human clinical review and accepted-versus-collected Recovery semantics were preserved. Activation is
  recorded in the existing approval transaction. No synthetic probability was promoted as clinically validated.
- Migration is additive. Existing API keys remain preserved; new independent deployment secrets/volumes must be
  fresh. Restoring a backup is quarantined until deletion, identity and later-write reconciliation is documented.

## Infrastructure and commercial gates still open

Working code and local proof are not deployed infrastructure. Before customer data or an SLA:

1. Approve controller/processor agreements, data purposes, hosting region, retention and AI-provider data flows.
2. Provision genuinely separate staging/product/Control environments and demonstrate isolation, TLS and access rules.
3. Run the scheduler, protect a replica outside the host, preserve keys and the fresh deletion registry independently,
   and test application recovery including post-backup deletions. Automatic quarantine reconciliation is not built.
4. Configure a delivery receiver and independent uptime monitor, induce a fault and prove a person receives it.
5. Connect and reconcile a real merchant account if automatic recurring billing is wanted. The ledger does not
   issue ZATCA tax invoices, debit cards or fetch actual cloud bills automatically.
6. Review historical/unindexed records and trained models before promising complete patient erasure. Automatic
   retention destruction, model unlearning, processor integrations and extended/refused request correspondence
   remain separate work. SQLite application isolation is not PostgreSQL RLS.
7. Complete independent release security review, facility-specific clinical acceptance, load/capacity checks and
   relevant real-data model evaluation before selling predictive performance.

## Sources

- [AWS control and application planes](https://docs.aws.amazon.com/whitepapers/latest/saas-architecture-fundamentals/control-plane-vs.-application-plane.html)
- [OpenTelemetry handling sensitive telemetry](https://opentelemetry.io/pl/docs/security/handling-sensitive-data/)
- [Saudi implementing regulation](https://www.uqn.gov.sa/details?p=23595)
- [AWS S3 security practices](https://docs.aws.amazon.com/AmazonS3/latest/userguide/security-best-practices.html)
- [AWS S3 monitoring](https://docs.aws.amazon.com/AmazonS3/latest/userguide/monitoring-overview.html)
- [AWS S3 pricing categories](https://aws.amazon.com/s3/pricing/)

References informed the design. They do not establish certification, verified residency or configured infrastructure.
