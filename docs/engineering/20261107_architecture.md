# Product code map

This is a modular monolith with separate deployment compositions. It does not introduce network calls between
clinical modules or split a transaction across microservices. `suite` remains the existing demo composition.

| Directory | Responsibility |
|---|---|
| `src/rcm/control` | Independent operator API, identity composition, aggregated telemetry, commercial ledger and alerts |
| `web/src/control` | Independent operator frontend, own build and session storage |
| `src/rcm/products/recovery` | Recovery and desk HTTP controllers and independent Recovery factory |
| `src/rcm/products/prior_auth` | Scoring, model administration, batch/mapping/rule controllers and Prediction factory |
| `src/rcm/products/claims` | Claims HTTP controller; prediction uses stateless checks, Recovery uses scoped storage |
| `src/rcm/products/documentation` | Clinical documentation HTTP controller |
| `src/rcm/products/insights` | Outcome and intelligence HTTP controller |
| `src/rcm/platform/metering` | SQL usage reservations, licensed quotas, encrypted retry responses and reporting |
| `src/rcm/platform/workspaces` | Organization ownership, transfers, administrative safeguards |
| `src/rcm/platform/privacy` | Processing agreements, verified rights requests, export, live erasure and tombstones |
| `src/rcm/platform/operations` | Request aggregates, activation events, encrypted backup/restore and maintenance agent |
| `src/rcm/platform/identity.py` | Platform-owner guard independent of clinical or model-training controllers |
| `src/rcm/api` | Shared authentication, product boundary policy and legacy suite composition |

The established clinical engines remain in `recovery_agent`, `claims`, `models`, `services` and `world`.
These are shared domain libraries, not independent services. Moving them without changing dependencies would not
improve isolation. Old controller import paths are compatibility shims referencing the actual new module, preserving
existing imports and test patch points. New code should import the product module directly.

## Direction of access

1. Browser or partner authenticates to a product with that deployment's own secret and organization identity.
2. Product route policy limits published capabilities. Tenant subscription, live account/key permissions, clinical
   service role and branch scope then authorize individual operations.
3. Usage is reserved in the product database before computation. Successful work settles the original accounting
   period; failed work releases its reservation. Completed retry results are encrypted and expire after 24 hours.
4. An outbound-only agent sends bounded, allowlisted aggregates to Control using its own deployment credential.
5. Control has its own identity and SQL database. It has no clinical read routes, raw log feed, SQL console or remote
   execution channel. A customer cannot gain operator access through a product key or a product session.

A shared database library registers ORM metadata. Control creates an explicit table allowlist, not the clinical
schema. Product schema creation excludes operator tables, even in a process that has imported both factories.
Control bootstrap is independent of the clinical Alembic chain. Product migration 0031 is additive; automated
schema rollback intentionally refuses to discard privacy or accounting evidence.

## Current boundaries and future work

- Application-enforced tenant isolation on SQLite is not PostgreSQL RLS. No claim of RLS is made.
- Backup automation supports SQLite. PostgreSQL operation needs its own reviewed snapshot/PITR adapter.
- The control plane tracks subscription reports; actual license/branch/clinical settings are still managed through
  each product's audited owner console. A registered agent never accepts arbitrary administration commands.
- Controls do not turn an unvalidated claims model into a validated prediction product. Model evaluation, clinical
  evidence quality and hosting agreements remain separate release gates.
- Frontend Recovery and Prediction still share the subscriber shell. Recovery hides unavailable products using
  the server's product list; the Prediction integration is independently published HTTP APIs.
