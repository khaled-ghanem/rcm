# Teriaq (ترياق)

Revenue-cycle software for Saudi hospitals and clinics: one Python backend (FastAPI), one React web app, five
services that are sold and deployed on their own.

| Service | What it does |
|---|---|
| Denial Recovery | Sorts denied lines, asks for one paper per denial, drafts appeals; a person approves |
| Denial Insights + Denial X-ray | Where and why money is lost, from the payers' answer files |
| Prior-auth denial prediction | Per line: will the payer approve, cut or reject, and why (advisory) |
| Claim Check | The hospital's claims checked before sending (scrubber and risk model) |
| Documentation and coding | Dictation to a clinical form, then ICD-10-AM and SBS codes a doctor ticks |

Control is the operator's application (organizations, subscriptions, keys). The demo runs every service on
synthetic data only.

## Quick start

Agents and engineers start with [AGENTS.md](AGENTS.md): commands, repository map, invariants, conventions.

```bash
python3.12 -m venv .venv && make setup   # editable install with the dev extras
make demo                                # synthetic data and demo models, no real data needed
make local                               # API :8010, platform :5173, marketing site :5175
make test                                # the whole Python suite
cd web && npm test                       # the web tests
```

Docker on one machine: `make local-docker` starts the API on :8001, the web app on :8082 and Postgres on :5433 (plus the
worker and the booking service); `make local-docker-stop` stops them. `make help` lists every target.

## Documents

| File | What it holds |
|---|---|
| [MASTER_PLAN.md](MASTER_PLAN.md) | The target architecture, hosting and the current steps |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Profiles, layers, tenants, access model, web app |
| [docs/SECURITY.md](docs/SECURITY.md) | Sign-in, MFA, SSO, networks, roles, encryption, logging |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Servers, deploys, backups, Control, booking, model runtime |
| [docs/services/recovery.md](docs/services/recovery.md) | Denial Recovery and the change plan index |
| [docs/services/insights.md](docs/services/insights.md) | Denial Insights and the Denial X-ray |
| [docs/services/prior_auth.md](docs/services/prior_auth.md) | Prior-auth: data, models, scoring, rules |
| [docs/services/claims.md](docs/services/claims.md) | Claim Check and SBS codes |
| [docs/services/documentation.md](docs/services/documentation.md) | Dictation, form, ICD-10-AM |
| [docs/DOMAIN.md](docs/DOMAIN.md) | Glossary: payers, NPHIES, reason codes, CHI windows, codes |
| [docs/DECISIONS.md](docs/DECISIONS.md) | The owner's decisions, one line each, open questions last |
| [docs/BACKLOG.md](docs/BACKLOG.md) | Open items by service |
| [docs/DATA_REQUESTS.md](docs/DATA_REQUESTS.md) | Data a hospital provides and where it goes |
| [docs/reports/](docs/reports/) | Generated evaluation reports (written by the `ml/` scripts) |
| [docs/FABLE_5_2_AUDIT_AND_FIX_REPORT.md](docs/FABLE_5_2_AUDIT_AND_FIX_REPORT.md) | The 2026-11-12 audit: findings, fixes, what is open |
