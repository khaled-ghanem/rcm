# AGENTS.md: working on Teriaq

The one instruction file for every coding agent (Claude Code, Codex, Copilot). It holds only what is true
today. History lives in Git (the old notes: `git show baseline-2026-11-09:CLAUDE.md`). The plan lives in
`MASTER_PLAN.md`.

## What Teriaq is

Teriaq (ترياق) is revenue-cycle software for Saudi hospitals: one Python backend, one React web app, five
services.

1. Denial Recovery: sorts denied lines, asks for one paper per denial, drafts appeals; a person approves.
2. Denial Insights and the Denial X-ray: where and why money is lost, from the payers' answer files.
3. Prior-auth prediction (the Auditor): per service line, will the payer approve, cut or reject, and why.
4. Claim Check: the hospital's claims checked before sending (scrubber and risk model).
5. Documentation and coding: a dictation becomes a clinical form, then ICD-10-AM and SBS codes a doctor ticks.

Control is the operator's own application (deployments, heartbeats, usage, finance ledger); it holds no
clinical data; it also issues organizations, subscriptions and API keys that each deployment pulls signed. The
demo is the `suite` profile on synthetic data only. Today: one EC2 server runs the demo
(demo.teriaqhealth.com) and Control (control.teriaqhealth.com); the landing page is static on Cloudflare
Pages; a service is deployed only when a client subscribes (docs/OPERATIONS.md, "Servers").

## The owner

Khaled owns the product and writes Egyptian Arabic: answer him in Arabic. Code, comments and docs are in
English. Every user-visible string exists in English and Arabic, with RTL preserved. Never write em dash or en
dash characters.

## Commands

```bash
python3.12 -m venv .venv && make setup      # editable install with the dev extras
# optional extras: pip install -e ".[postgres,claude,aws,local-llm,dictation,ocr]"
make test                                   # whole suite in parallel (pytest-xdist), about 4 minutes
make test-fast                              # without the slow tests, in parallel, about 2 minutes
make test-api                               # only tests/api (marked api by tests/conftest.py)
.venv/bin/python -m pytest tests/unit/rules/test_rules.py -q -k name   # one test
make lint                                   # ruff, then make imports (the layer contracts, import-linter)
make typecheck                              # mypy src (keep it at zero errors)
make local-api                              # the API on :8010 (port 8000 is taken on this machine)
make local                                  # API :8010 + platform :5173 + site :5175
make worker                                 # queue worker, only with RCM_BATCH_MODE=queue
make help                                   # every target, read from the ## comments in the Makefile
make hooks                                  # once per clone: refuses direct pushes to main
cd web && npm run dev                       # platform; dev:site, dev:control, dev:recovery, dev:insights
cd web && npm test                          # vitest
cd web && npm run build                     # app + site; also build:control, build:recovery, build:insights
cd web && npm run lint                      # tsc --noEmit; npm run check:bundles after the two service builds
```

Another API port with a dev sign-in: `RCM_API_TARGET=http://localhost:8010 VITE_DEV_TENANT=sandbox npx vite`
in web. CI (`.github/workflows/ci.yml`) runs pytest on Python 3.12 and the web test and build on Node 22.

## Repo map

`src/rcm/`, one line per package:

- `adapters/`: CanonicalRequest to the raw export layout; NPHIES FHIR messages to claim decisions.
- `admin/`: branches and network ranges, invitations, two-step sign-in, SSO, support sessions, history
  uploads.
- `advice/`: LLM advice per line (evidence, prompt, clients, verifier); `json_text` strips Markdown fences.
- `api/`: `create_app` factory, sign-in, admin and owner routes, profile route policy (`products.py`).
  Each service's routes live under `src/rcm/products/`, not here.
- `batch/`: Excel/CSV upload, scoring jobs, result workbook, worklist, encrypted file storage (`storage.py`).
- `booking/`: the marketing site's booking service (Google Calendar, PayPal, Paymob, page views).
- `claims/`: claims uploads, column mapping, claimed amount (`money.py`), scrubber, risk model, ClaimsService.
- `codes/`: SBS V3 and ICD-10-AM catalogues, name matcher, code mapping review queue, dental charting (FDI).
- `config/`: `settings.py`, every `RCM_*` setting.
- `control/`: the Control application (`create_control_app`), its own database, provisioning, alerts.
- `data/`: `claims_parser.py` (the one normalizer), schema and leakage list, datasets, file and national
  checks.
- `db/`: SQLAlchemy models, encrypted JSON columns (`crypto.py`), `session.py` (schema, ADDED_COLUMNS),
  aliases.
- `decision/`: `composer.py`, probabilities + alerts + rules + checks to a traffic light.
- `dictation/`: transcriber, clinical form and its verifier, facts, store, DictationService.
- `explain/`: explanation templates, NPHIES reason codes, `strings_en.py` / `strings_ar.py` (same names).
- `features/`: `spec.py` (the single feature list), pipeline, vocabulary, feature blocks.
- `localize/`: payer, department and service names in Arabic (glossary, stored translations, translator).
- `models/`: LightGBM heads, calibration, thresholds, registry, Predictor, ScoringService (`service.py`).
- `outcomes/`: adjudicated answers, Insights intelligence, recovery cases, payer memory, Denial X-ray.
- `platform/`: shared kernel: errors, identity (auth, keys), accounts, metering, operations, privacy.
- `products/`: one folder per service (recovery, prior_auth, claims, documentation, insights) with its routes.
- `recovery_agent/`: the recovery agent (triage, router, sufficiency, playbooks, verifier, readiness, desks).
- `rules/`: rule engine, operators, per-tenant store and lifecycle, measurement on history, mining.
- `services/`: the one local LLM engine (`llm_engine.py`), S3 or local file store.
- `subscriptions/`: service access (`access.py`), roles per service, pricing, expiry notices.
- `worker/`: the batch queue worker. `world/`: the synthetic claims world and the knowledge base.

`web/src/`: `app/` (the platform), `site/` (the marketing site), `control/` (the Control UI), `shared/` (API
client, i18n, brand, styles, products), `test/` (vitest); `main.tsx` picks the build from `VITE_TARGET`. Other
folders: `ml/` (training, evaluation, world and report scripts), `scripts/` (S3 and Hugging Face sync, backup,
`deploy_tag.sh`), `docker/` (images, compose files per server and per product), `alembic/` (migrations),
`rules/` (`rules.yaml` seeds tenants; `candidates.yaml` is never loaded), `tests/` (unit, api, integration,
leakage; `synth.py`, `helpers.py`, `conftest.py`).

## Architecture in brief

- One image, one entry point `rcm.api.app:create_app` (Control: `rcm.control.app:create_control_app`).
  `RCM_PRODUCT_PROFILE` (`suite` default and demo, `recovery`, `insights`, `prior_auth`, `claims`,
  `documentation`, `control`) decides routes and start-up (`src/rcm/api/products.py`, tested in
  `tests/api/test_profiles_split.py`); API profiles take keys and operator accounts; prod needs subscriptions.
- Layers (enforced, `make imports`): `platform` is the shared kernel, `products` hold each service's HTTP
  layer, `control` imports no product.
- Every path that reads a claims export goes through `clean_claims` in `src/rcm/data/claims_parser.py`.
- Scoring: `ScoringService.prepare` (clean, name aliases, file checks, repeat features) then `score_clean`
  (reference checks, models, outlier penalty, tenant rules, `decision.compose`, reason family).
- Recovery agent: deterministic first. Playbooks per NPHIES reason code turn each denied item into a finding
  with assertions backed by evidence ids from the Toolbox; the triage sorts lines (ready, one paper, close,
  review); the sufficiency gate reads the one paper or writes a question to the doctor; `verify.py` rejects
  any unsupported statement; `readiness.py` blocks stale drafts and records correction reviews. A language
  model may only read free text and polish letters. A person approves every package before it is sent.

## Invariants (do not break)

**Data and models**
- One normalizer: `clean_claims` for training, API, Excel and adapters; new inputs convert to the raw layout.
- No outcome leakage: a `LEAKY_COLUMNS` entry is never a feature or rule field (`assert_no_leakage`). Never
  train, tune, calibrate or pick thresholds on holdout months.
- A feature spec change changes the pipeline signature: retrain before serving.
- An unseen payer or service is not assessed (no probability shown).
- Hard rules need measured precision >= 0.98 on >= 200 lines; info rules never change the light.
- Never present a synthetic probability as a validated prediction. Real-data evaluation is a release gate.
- Synthetic and real data never mix: a sandbox tenant refuses uploads, a tenant with uploads refuses a world.

**Recovery**
- A person approves every package; every sent statement is an assertion backed by evidence ids; edited letters
  are re-verified; keep the four-eyes policy and preserve partially paid claims.
- Never cancel a claim that has a paid item: partial approvals are answered by a Communication per item.
- A recovery agent change ships only with zero invented statements and no less money recovered than the
  version it replaces (`ml/evaluate_agent.py`).
- A payer's acceptance is not cash collected; keep the money states apart.
- Every model output passes a verifier and has a template or empty fallback. Every agent note and task has an
  Arabic twin. ICD-10-AM and SBS codes are suggestions a doctor ticks; nothing unapproved is used.
- Similar-name suggestions are never applied automatically; only saved aliases and formatting-only matches
  are.

**Security and privacy**
- Every authenticated data operation checks tenant, branch, subscription and role. Never accept a caller's
  tenant field as authorization. API clients carry their own organization identity. Test denied access when
  changing this.
- A new route stays unavailable on restricted profiles until added to its product's route policy; check
  dispatch and OpenAPI when changing a boundary. Production deployments deny services without explicit
  subscriptions.
- Secrets stay out of Git, output, frontend bundles and logs. Never print `.env`, tokens, patient data or
  credentials. Never read `data/raw` or database contents, never zip the working folder.
- Clinical text is encrypted at rest (`RCM_DATA_KEY`); production refuses claim uploads without it. Patient
  ids become per-tenant HMACs. Prediction stores hashes, flags and probabilities, never raw clinical inputs.
- Batch files go through `src/rcm/batch/storage.py`, never a plain `open`; uploads are deleted after
  processing.
- Logs use route templates and exception type names, never messages with data, doctor links or claim
  references.
- Each service deployment has its own database, file store, secrets and domain. Keep the demo on `suite`
  with synthetic data; it is never staging for real patient data.
- Before a release, review authorization, isolation, sensitive data and migration impact; test approvals,
  outcomes and financial reconciliation when those flows change.
- Do not claim backups, restores, staging, monitoring, Saudi hosting or compliance without operational
  evidence.
- Routine changes go through audited administration flows; emergency access needs a recorded reason, minimal
  scope and follow-up, and is never hidden from the audit trail.

**Schema and text**
- A new column on an existing table needs both an entry in `session.ADDED_COLUMNS` and an alembic revision.
- `web/src/shared/i18n/en.ts` and `ar.ts` keep exactly the same keys (a test checks); backend `strings_en.py`
  and `strings_ar.py` keep the same names.

## Conventions

- Python 3.11+ syntax, `from __future__ import annotations`, a module docstring that explains the why.
- Pure functions over DataFrames, UPPER_CASE constants at the top, dataclasses for value objects.
- ruff rules E, F, I, B, UP, SIM, line length 110; `claims_parser.py` and `eda_claims.py` are exempt.
- Comments are plain sentences about intent and edge cases.
- Tests: pytest with synthetic data from `tests/synth.py`, frames from `tests/helpers.py`, session fixtures in
  `tests/conftest.py`, API clients and tokens from `tests/api/conftest.py`.
- Web: React 18 + TypeScript + Vite, hooks, no state or UI library; CSS layers `shared/tokens.css`, then
  `shared/base.css`, then `app/app.css` or `site/site.css` (+ control.css); logical properties; Latin digits.
- Errors are always `{"error": {"code", "message", "details"}}`. Commit only when asked; never commit to
  `main`.

## Gotchas

- `pytest.ini` overrides the pytest section of `pyproject.toml`; `-q` prints the count line, `-qq` hides it.
- Rule values compare against the cleaned frame, where text columns are upper-cased (`INVESTIGATIONS`).
- Test files may not share a basename: `tests/` folders are not packages, so pytest's imports collide.
- pandas 3 string columns keep NaN under `.where(notna, None)`: call `.astype(object)` first.
- The API's CSP is `default-src 'none'`: printable pages come back as HTML in JSON and print from a blob tab.
- `make api` uses port 8000, which is taken on this machine; use `make local-api` (8010).
- A new make target needs a `##` comment on its line, or `make help` will not list it.
- React effects use block bodies: `window.scrollTo` returns a Promise in new Chrome and React calls it as a
  cleanup.
- Regex written through a shell heredoc needs raw strings; a plain `\b` becomes a backspace character.

## Read more

- `MASTER_PLAN.md`: the target architecture, hosting and the current steps; `README.md`: the document map.
- `docs/ARCHITECTURE.md`, `docs/SECURITY.md`, `docs/OPERATIONS.md`: how it is built, protected and run.
- `docs/services/`: one file per service (recovery, insights, prior_auth, claims, documentation);
  `docs/services/recovery.md` holds the change plan index (C1 to C57) that code comments cite.
- `docs/DOMAIN.md` (glossary), `docs/DECISIONS.md` (the owner's decisions), `docs/BACKLOG.md` (open work).
- `docs/DATA_REQUESTS.md`: the data a hospital provides; `docs/reports/`: generated evaluation reports.
