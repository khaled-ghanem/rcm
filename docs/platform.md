# Teriaq as a business: site, demo and the services platform

Decided with the owner on 2026-10-26, after a discussion of the options (research links at the end).

## The three parts

| Part | What it is | Where it runs | Cost |
|---|---|---|---|
| **Site** | marketing pages, service introductions, booking a meeting | on the demo server (always on): static files at `/` + the small booking service (rcm.booking: Google Calendar, PayPal) | nothing extra |
| **Demo** | the platform code with synthetic data only, demo keys, nightly reset; dictation through the Claude API (synthetic text only) | one small always-on server | ~USD 12-25 a month |
| **Platform** | the services for subscribers: one web app, one API, multi-tenant, a service only for a tenant that subscribed to it | per region, pooled for most hospitals; a dedicated copy (same images + a signed licence) for a hospital that needs its own | by size |

Why one platform and not one website per service: one sign-in, services share data (dictation -> claim check ->
recovery evidence), one thing to secure and update, one API with keys limited to services. Why the demo is separate:
synthetic and real data never mix (CLAUDE.md invariants), and the demo stays cheap.

The platform has no landing page: its first page is the subscriber's workspace (today's work across the services
they have, and the money recovered / at risk). The site keeps the marketing.

## Subscriptions

* The platform owner (Teriaq) manages hospitals: services per hospital with start / end dates, plan, seats, grace
  days, suspension. A hospital's own admin decides which of its people use which of its services.
* The API enforces it: every route belongs to a service; no subscription -> 403 `service_not_subscribed`; ended ->
  read-only for the grace days, then 402 `subscription_expired`. API keys follow the same rule.
* States per service: scheduled -> trial / active -> grace (read-only) -> expired; suspended at any time.
* Reminders 30, 14, 7 and 1 days before the end, at grace and at expiry, to the hospital's admins and the owner
  (Amazon SES), plus a banner in the app. Each notice is sent once.
* Payment: contracts and invoices (annual), recorded by the owner; online payment later for small clinics.
* A dedicated copy (a hospital's own server or region) runs only with a licence file signed by Teriaq (Ed25519):
  hospital, services, expiry, bound to the deployment; checked at start and daily, with a grace window.

## Models per hospital

Already there: data separated by tenant, the model registry with aliases, the training and evaluation pipeline.
To build: a training job per hospital, a promotion gate (the hospital's model replaces the general one only if it beats
it on the hospital's own held-out months), routing by `production@<tenant>` with a cache of loaded models (~0.6 GB a
set), monthly retraining and drift checks. The recovery agent is customised by the hospital's knowledge base (contracts,
payer settings), not by training; dictation by templates and terms.

## Dictation's output

Today: the faithful English form, the codes the doctor ticked, the pre-submission check and the necessity note, stored
encrypted; nothing flows on. Next: link each dictation to its visit so the claim check reads it and the recovery agent
uses it as evidence; later write it back to the hospital system as a draft note for signature (FHIR DocumentReference)
and attach codes + necessity note to the approval request / claim.

## Built so far

* 2026-10-26, step 1 (subscriptions): `rcm/subscriptions/access.py` (states, route -> services map, `enforce` in
  `current_user`, per-person services, seats), `rcm/subscriptions/notify.py` (reminders, SES or log), the owner API
  `rcm/api/owner_routes.py`, alembic 0017; web: the owner console (now `/owner`, docs/admin.md) (hospitals, services with dates,
  new hospital with its first admin, reminders), services per person and an e-mail in `/admin/users`, a banner when a
  service ends within 14 days or is read-only, admin sections shown only for the hospital's services, demo keys owner-
  only. Set `RCM_PLATFORM_TENANT` (the owner's tenant) and `RCM_OWNER_EMAIL`; `RCM_MAIL_FROM` once SES is verified.

* 2026-10-26, steps 2 and 3 (web split + workspace): `web/src/{site,app,shared}`, two builds (`dist/site`,
  `dist/app`), `make local` runs both, one server can serve the site at `/` and a platform at `/app/` (the demo server since 2026-10-27); the
  platform's first page is the workspace (`app/pages/WorkspacePage.tsx`): per subscribed service what is waiting and
  the money (stake, recovered, at risk, denied), each card loading on its own. The site never signs in; it links to
  the platform (`appHref`) and reads the booking settings from the API (`/v1/site`; on separate domains build the site
  with VITE_API_URL and VITE_APP_URL = the platform's address and add the site to RCM_CORS_ORIGINS).

* 2026-10-26, step 5 (models per hospital): `rcm/models/service.py` serves a hospital with `production@<tenant>`
  when both heads have that alias (a few sets kept loaded, `RCM_TENANT_MODELS_MAX`, a context variable per call so
  concurrent hospitals never mix; a broken one falls back to the general model); `rcm/models/tenant_models.py`
  (`judge` = the gate: >= 5,000 held-out lines, PR-AUC +0.01 over the general model on the same lines, ECE <= 0.05 and
  not 0.01 worse; promote / rollback / status; reports in `<registry>/tenants/<tenant>/`); `ml/train_tenant.py
  --tenant X --raw history.csv [--promote]` (cleans into data/tenants/X, deletes it afterwards, never moves the general
  "latest"); owner API `GET /v1/owner/tenants/{id}/model`, `POST .../model/promote|rollback` (409 `gate_failed`) and the
  model line in the owner console. Training runs on the server by Teriaq staff (a history file per hospital).
  Since 2026-10-27 (docs/admin.md) the hospital's admin or the owner uploads the history from the console (kept
  encrypted, deleted after training) and the owner starts the training from the hospital's page.
* 2026-10-26, step 6 (dictation joins claims): `rcm/dictation/link.py`: an approved dictation's form becomes a
  `clinical_note` claim document (sections = what was said, then the approved diagnoses; "Not documented" left out);
  attached when the claim has no answer yet, on file otherwise; the claim itself never changes; the patient's claims
  are proposed by the same keyed patient hash; refused in a sandbox tenant. `GET /v1/dictation/encounters/{id}/claims`,
  `POST .../link` (needs Claim Check or Denial Recovery), `clinical_dictation_encounters.claim_ref` (alembic 0018);
  step 4 of the dictation page. The recovery agent's Toolbox reads claim documents, so it can cite the note.

* 2026-10-26, step 4 (the demo): its own instance `i-0a02a76ff52bf67fb` (`teriaq-demo`, t4g.small arm64, 2 GiB + 2 GiB
  swap, 20 GB gp3 encrypted; the dev instance's key, security group and S3 role: no new IAM or network resource; about
  USD 17.5 a month with disk and IPv4, priced with the AWS Pricing API before creation). Stack `docker/demo/` (api with
  EXTRAS aws,claude and `RCM_LLM_PROVIDER=anthropic`, a nightly `reset` service, nginx serving the platform at `/`). Data:
  `ml/make_demo_export.py` writes a fully synthetic export (encounters, ICD codes, complaints, payer answers with CHI
  codes: all generated; only names and price ceilings come from the model's reference profile), cleaned and built into
  the `sandbox` world by `ml/reset_demo.py` (which also clears visitors' files, packages, dictations, marks, scored lines
  and member history; refuses a tenant with uploaded data). The demo keeps its files on its own disk (no bucket in its
  .env). `make demo-status|demo-start|demo-stop|demo-ssh|demo-tunnel|demo-deploy` (tunnel on localhost:9091). The
  owner signs in at `/admin/login` (tenant `teriaq`, password in `~/teriaq-demo/.env`) and makes demo keys.
  Dictation there needs `RCM_ANTHROPIC_API_KEY` in `~/teriaq-demo/.env` (the owner adds it; text only, no speech model).

* 2026-10-27: the demo's nightly reset also sends two sample files through the demo API (`ml/reset_demo.py --api`):
  the last 45 days as a requests file (prior authorization: correction list) and the last six months as payer answers
  (insights), so every service has data. The demo's model is set in its .env: Gemini's free tier by default
  (`RCM_LLM_PROVIDER=gemini`, `RCM_GEMINI_API_KEY`; synthetic data only: the free tier may be used to improve Google's
  products) or Claude; `make demo-llm-key` asks for the provider and the key (hidden) and writes them over SSH
  (`docker/set_llm_key.py`). The dev server's provider also comes from its .env now (unset = the local Qwen). The
  Makefile has one command set per place (MAKE_COMMANDS.md). The dev server's public link (Tailscale Funnel) is
  https://teriaq.tailf9229b.ts.net; the demo's needs `make demo-public` run by the owner (it signs the demo node in).
* 2026-10-27 (owner): the landing page moved to the demo server. It had been served by the dev server's nginx, so
  stopping the expensive server took it down. The demo server is always on anyway, so it now serves the landing page
  at `/` with its booking service (docs/booking.md) and the demo platform at `/app/` (`make demo-deploy`). The dev
  server serves only the subscribers' platform at `/app/` (`/` redirects there; `docker/ec2/nginx.conf`). Links across
  are set once in the Makefile: `SITE_LINK` (the demo server) and `APP_LINK` (the dev server's `/app`).

## Order of work

1. Subscriptions: enforcement, dates and states, the owner console, per-user services, reminders.
2. Split the web code: `web/site` (marketing + booking) and `web/app` (the platform), shared design system.
3. The workspace: the platform's first page.
4. The demo deployment (small server, Claude API for dictation, nightly reset).
5. Models per hospital.
6. Dictation linked to claims and recovery.

## Sources

AWS SaaS Lens, bridge model: https://docs.aws.amazon.com/wellarchitected/latest/saas-lens/bridge-model.html ·
AWS multi-tenant guidance: https://docs.aws.amazon.com/solutions/multi-tenant-architectures-on-aws/ ·
signed offline licences (design references): https://pkg.go.dev/github.com/openbkn-ai/licverify ·
AWS Saudi region (Dec 2026): https://w.media/aws-saudi-arabia-cloud-region-set-for-december-2026-launch/ ·
AI scribe write-back via FHIR DocumentReference: https://www.capminds.com/blog/ai-scribe-integration-failure-modes-across-openemr-epic-and-oracle-health/ ·
task-first B2B home screens: https://lazylanding-labs.onrender.com/research/are-b2b-saas-products-dashboard-first-or-editor-first.md
