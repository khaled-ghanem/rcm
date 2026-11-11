# MASTER_PLAN: from accumulated prototype to production Teriaq

Owner: Khaled. Orchestrator: Claude (writes each step's prompt and reviews the result).
Executors: **Opus** (Claude Code: judgment, design, cross-cutting refactors, writing, security review),
**Sol** (Codex: precise specs run end to end in the terminal, mechanical moves, CI, Docker, scripts, tests),
**Luna** (Copilot in VS Code: small edits inside a few open files, i18n, CSS, component splits).
Started 2026-11-09. Revised 2026-11-09 with the owner's decisions (five services, one AWS server).

## Executor rules (every prompt points here; read this section only)

1. Open only the files the prompt names. Do not read CLAUDE.md, docs/ or marketing/ unless named.
2. Never print or read `.env`, secrets, `data/raw`, `rcm.db` contents or patient data. Never zip the working folder.
3. Never touch the servers, DNS, Cloudflare or AWS, and never deploy, unless the step says so explicitly.
4. One batch = one branch `batch/<n>` (see "Batches" below); each step is one or more commits on it, and the
   MASTER_PLAN status change goes in the step's last commit, not in a commit of its own. Push the branch; do not
   open a pull request and do not merge (the orchestrator opens one PR when the batch ends). Do not rewrite
   history unless the step says so.
5. Delete code only with evidence (no import, no route, no test that guards an invariant). Keep these invariants:
   one normalizer, no outcome leakage, a person approves every recovery package, EN + AR for every user-facing
   string, clinical text encrypted at rest, tenant + subscription + role checks on every data route.
6. Tests by scope, never the full suite locally: CI runs the whole suite once, on the batch's pull request.
   While working: the tests of the packages you touched (`pytest tests/unit/<package> tests/api/test_<x>.py`),
   ruff, and mypy when Python changed. Once at the end of the step: `make test-fast`. Docs-only steps: no tests.
   Run anything beyond that only when the prompt says so.
7. Finish with this report and nothing else:

```
STEP: <id>    BRANCH: <name>    COMMIT: <sha>
DONE: <bullets, one line each>
CHANGED: <files added / deleted / moved, counts>
CHECKS: <command -> result line (counts)>
NOT DONE / DOUBTS: <bullets, or "none">
```

## Batches (decided 2026-11-10): one branch, one pull request, one CI run per batch

Testing and merging after every small step cost time and tokens. The orchestrator reviews each step from its report
and `git diff`, without re-running tests; the full suite runs once, in CI, when the batch's pull request opens.

| Batch | Steps | Branch | Why together |
|---|---|---|---|
| B1 | 1.6, 1.7 | `plan/1.6` (already open) | finish the cleanup phase |
| B2 | 2.1, 2.2 | `batch/2a` | the design and the profiles it defines |
| B3 | 2.3 | `batch/2b` | Control keys and subscriptions: security-sensitive, reviewed alone |
| B4 | 2.4 to 2.10 | `batch/2c` | boundaries, web builds, CSS layers, and the four items from the 2026-11-10 external review |
| B5 | 3.1, 3.8 | `batch/3` | the code side of hosting; 3.2 to 3.7 are server work with no merge |
| B5d | C.1 to C.6 | `batch/control` | Control as the one console, before the UI work because the owner uses it daily |
| B6 | 4.1 to 4.6 | `batch/4` | one UX pattern across Recovery and Insights |
| B7 | 5.1 to 5.5 | `batch/5` | production; 5.4's security review sees the whole batch |

## What was found (2026-11-09)

| Area | Fact | Consequence |
|---|---|---|
| Agent context | CLAUDE.md is 1,165 lines (~120 KB), mostly history and test logs, loaded in every session | The biggest token cost, before any code is read |
| Docs | 58 Markdown files in docs/ (~700 KB of text): plans, prompts to outside agents, deploy logs, reviews | Most are history; the living truth is spread across them |
| Repo weight | marketing/ is 16 MB in Git (three MP4 videos, PNGs, PDFs); root has logs, a 2 MB zip, stale copies | Clones, searches and agents wade through it |
| Code | 47k lines Python (recovery_agent 11.8k), 32k lines TypeScript, 17k lines of tests (131 files) | Size is reasonable; the tangle is in the layers, not the volume |
| Layers | Product controllers live in `src/rcm/products`, old `api/*_routes.py` are shims; a `suite` profile still runs everything | Two ways to reach the same code; no enforced boundaries |
| Control | Registers deployments, receives heartbeats and usage, keeps the finance ledger; does not issue subscriptions or API keys | Per-service keys and subscriptions in Control need new work |
| Servers | `teriaq-dev-ec2` m7i-flex.large, 8 GB RAM, 4.6 GB used, disk 90% full; `teriaq-demo` t4g.small, 2 GB RAM | Only the large server can host everything; its disk must grow first |
| UI | Two navigation bars, a heading block, a 6-queue side list, three-line table rows; site.css 1,904 lines; TriagePanel.tsx 41 KB | Crowding is structural; it needs a spec before more code |
| Production | SQLite, single instance, backups on the same host, no alert receiver, SSH opened per home address, deploys from the laptop | Not yet production |

## Target architecture (decided 2026-11-09)

- **Modular monolith, separate deployments.** One codebase and one image. Each service runs as its own deployment
  (`RCM_PRODUCT_PROFILE`) with its own database, secrets, keys, subscription and hostname. No network calls between
  services. Boundaries are enforced in CI by import-linter: `platform` is the shared kernel; a product never imports
  another product; `control` imports no product.
- **Five services, each sold, subscribed and metered on its own:**

| Service | Kind | Profile | Address |
|---|---|---|---|
| Denial Recovery | Full web system, own accounts | `recovery` | recovery.teriaqhealth.com |
| Denial Insights + Denial X-ray | Web app, own accounts | `insights` | insights.teriaqhealth.com |
| Prior-auth denial prediction | API for hospital systems (HIS such as Exsys) | `prior_auth` | api.teriaqhealth.com/prior-auth/ |
| Claims prediction and check | API | `claims` | api.teriaqhealth.com/claims/ |
| Documentation and coding (ICD-10-AM, SBS) | API | `documentation` | api.teriaqhealth.com/documentation/ |

  Plus `control` (control.teriaqhealth.com, operator only) and `suite` (demo.teriaqhealth.com, synthetic data only).
  The three APIs sit behind one small gateway container that routes by path prefix.
- **Control is the source of truth** for organizations, per-service subscriptions and API keys. Each deployment pulls
  its own slice from Control over an outbound call and enforces it locally; usage per service and key flows back.
  Control keeps no inbound channel into the products and holds no clinical data.
- **Accounts:** Recovery and Insights each have their own accounts. The three APIs use keys with a per-service prefix
  issued in Control. All current accounts are test accounts and are deleted at the split.

## Hosting (decided 2026-11-09): one AWS server until the first paying customer

| Hostname | Runs | Where |
|---|---|---|
| teriaqhealth.com, www | Landing site, static; scheduling page embedded (Google Calendar or Cal.com) | Cloudflare Pages, built by GitHub Actions |
| demo, control, recovery, insights, api .teriaqhealth.com | One Docker Compose project per deployment, own DB, env file and volume | `teriaq-dev-ec2`, reached only through Cloudflare Tunnel |

- `teriaq-demo` is backed up, verified and then terminated. Monthly saving is about USD 17 of about USD 93, not half:
  the remaining server is the expensive one, and the small one cannot hold everything in 2 GB.
- The kept server needs a larger disk (30 GB to 60 GB), a swap file and per-container memory limits.
- The language model runs as one stateless container on an internal network, used by the demo and the documentation
  API while data is synthetic. A production documentation deployment gets its own model in the Kingdom.
- Every deployment can be moved with its database, files and keys by one rehearsed script, so a production deployment
  goes to a server in the Kingdom as soon as the first customer signs. No real patient data before that.

## Owner decisions (answered 2026-11-09)

- **D1 Booking:** replace our booking backend with an embedded free scheduler. Yes.
- **D2 marketing/:** move it to the parent folder of rcm; remove it from GitHub and from every server. Removing it
  from GitHub's history needs a history rewrite and force push (step 1.4); the owner confirms at that step.
- **D3 Accounts:** Recovery and Insights own accounts; the three APIs keys and subscriptions per service in Control.
- **D4 Current accounts:** all are tests; delete them at the split.
- **D5 Root files** (the zip, the blueprint, the price-list PDF): move to `~/Desktop/teriaq_archive/` then remove
  from Git (step 1.3).

## Phases and steps

Status: `todo` / `prompt sent` / `in review` / `accepted` / `blocked`.

### Phase 0: safe starting point
| Step | Work | Executor | Status |
|---|---|---|---|
| 0.1 | Owner answers D1-D5 | Owner | accepted |
| 0.2 | Check the in-progress readiness work; checks green; commit; tag `baseline-2026-11-09` | Sol | accepted: stopped on 2 failing tests |
| 0.2b | Fix the two failures. Fixed by Claude: a correction's kind now travels on the package action (`ItemAction.correction`), the gate reads it; test row gets an invoice number. 160 passed, ruff and mypy clean | Sol, then Claude | accepted |
| 0.2c | Archive the commercial papers; four commits; full suite and web build; tag `baseline-2026-11-09`; push | Sol | accepted: 1403 passed, web 254, tag on 5d5dc63 |
| 0.3 | Merge PR #2 into `main` with a merge commit (keeps the commit ids that release records cite) once CI is green. Branch protection needs GitHub Pro on a private repo: instead, `main` changes only by PR merge, and a local pre-push hook (step 1.3) refuses direct pushes | Owner | accepted: merged as c8cac95, CI green. CI then failed whenever two runs overlapped; fixed in PR #3 (one run per change, docs-only changes skipped, superseded runs cancelled) |

### Phase 1: token diet and cleanup
| Step | Work | Executor | Status |
|---|---|---|---|
| 1.1 | One instruction file for all three executors: AGENTS.md (at most 200 lines of verified current truth; Codex and Copilot read it), CLAUDE.md a few lines that import it; history stays in Git | Opus, review fixes by Claude | accepted: AGENTS.md 199 lines, CLAUDE.md 12, 100 references checked |
| 1.2 | Docs: 13 living files (README, ARCHITECTURE, OPERATIONS, SECURITY, services/ x5, DOMAIN, DECISIONS, BACKLOG, DATA_REQUESTS; reports/ untouched); delete the rest after their live facts move; repoint every reference | Opus | accepted: 1,939 lines replace about 5,800; 0 dangling references |
| 1.3 | marketing/ to the parent folder; root leftovers to `~/Desktop/teriaq_archive/`; remove from the Git tree; empty packages; a pre-push hook that refuses direct pushes to `main` | Sol | accepted: merged as 8ac03eb (PR #5), CI green. marketing/ is in the parent folder (96 files, 16 MB); 13 files archived in `~/Desktop/teriaq_archive/root_20261110/`; tracked files 23.4 MB to 7.5 MB |
| 1.4 | Git storage. Measured 2026-11-10: GitHub's history holds marketing/ (about 15 MB) and nothing else sensitive; the LeakageCheck zip is only in 36 local `refs/agents/*` checkpoint refs; six `tmp_pack_*` files (800 MiB) are local garbage from 2026-10-26. A history purge would change 135 of 138 commit ids, including ids the docs and release records cite. Local part: delete the checkpoint refs and the garbage packs, then `git gc`. Remote part: delete the merged branches. Purging marketing/ from GitHub's history is the owner's choice | Claude, owner confirms | accepted 2026-11-10, option A (no history rewrite): agent and Codex checkpoint refs and the garbage packs deleted, `git gc`; .git 857 MB to 20 MB, the zip no longer stored; GitHub keeps only `main` |
| 1.5 | Dead code with evidence (vulture + coverage + import graph): API shims, rejected experiments, prototype wrappers | Sol, finished by Claude | accepted: 8 API shims and 1 unreachable line removed; the 4 experiments stay (Makefile targets and tests use them); vulture's other 6 findings are cache keys, table registration imports and an interface parameter; 1403 passed, as before |
| 1.6 | Tests: markers fast / slow / api, duplicates merged, suite time before and after | Opus (Sol is out of credit until 2026-11-12) | accepted: markers slow and api; 3 duplicates merged; make test in parallel (xdist, one thread per worker), 535 s to 195 s; test-fast and CI in parallel too (test-fast 246 s to 105 s) |
| 1.7 | Makefile grouped and pruned; `make help` from comments; MAKE_COMMANDS.md removed | Luna, done by Claude (Copilot ran read-only) | accepted: 6 sections, every target documented by its `##` comment; `up`, `down` and `local-worker` removed (identical recipes to `local-docker`, `local-docker-stop`, `worker`); every other recipe and variable byte-identical (checked with make's database) |

### Phase 2: five services and Control
| Step | Work | Executor | Status |
|---|---|---|---|
| 2.1 | Design: the five profiles' routes, tables, key prefixes, gateway paths; Control entitlement model and pull sync; import-linter contract. Output: ARCHITECTURE section + one decision record | Opus | accepted: section "Service split" in docs/ARCHITECTURE.md (83 tables owned, key prefixes tq_pa_/tq_cl_/tq_doc_, signed pull every 60 s, fail closed after 72 h, import-linter contracts) |
| 2.2 | Profiles: `prediction` split into `prior_auth` and `claims`; new `insights` and `documentation`; route policy, OpenAPI per profile, tests that other services' routes are absent | Opus (Sol is out of credit until 2026-11-12) | accepted: seven profiles, `prediction` retired with a message, one factory (`create_app`); routes per profile: suite 257, recovery 186, insights 96, prior_auth 130, claims 113, documentation 98, control 36; API profiles refuse hospital people (403 `operator_only`); 29 profile tests |
| 2.3 | Control: organizations, per-service subscriptions, API keys issued in Control; the deployments' pull agent; usage per service and key; Control pages | Opus | accepted (batch B3): 2.3a Control organizations, subscriptions and keys, Ed25519-signed pull (restart-safe, 72 h grace), per-service key prefixes; 2.3b Control pages (key shown once, revoke with a reason); 2.3c a Control epoch that survives a restore, every key call limited, documentation metered, owner console defers to Control (409 `managed_by_control`), 18 secrets as SecretStr |
| 2.4 | import-linter in CI; fix violations | Opus (Sol is out of credit until 2026-11-12) | accepted: five import-linter contracts kept, 0 broken, no ignores; `make imports` in lint and CI; kernel pieces moved down (errors, identity, hashing, sandbox, sealing, operations report); Control runs `python -m rcm.control.worker` and `rcm.control.backups` (the live Control container switches at its next deploy) |
| 2.5 | Web: Recovery and Insights as separate builds, each showing only its own service | Opus | accepted: `recovery` and `insights` builds carry only their own pages (`npm run check:bundles` in CI); `app` stays the demo with every service |
| 2.6 | Split site.css into site / app / control layers and tokens | Opus | accepted: tokens, base, app, site and control layers; 2520 selectors before and after, none deleted; site CSS 204 KB to 71 KB, platform 206 KB to 157 KB; 131 rules match no class (to prune in phase 4) |
| 2.7 | Clinical-text guard (moved from 5.4 after the 2026-11-10 external review): dictation text, papers and claim notes never reach an external model provider unless the deployment sets `RCM_ALLOW_EXTERNAL_LLM_CLINICAL` (off by default; the demo's synthetic tenant may); one kernel check before every provider call, with tests | Opus | accepted: `rcm.platform.clinical_text` checked before every Gemini and Claude request; refuses with no tenant, no settings or a new thread; the demo tenant or `RCM_ALLOW_EXTERNAL_LLM_CLINICAL` allow it |
| 2.8 | Insights parity: the service-name map and the saved aliases load without the prediction model, so Insights groups answer files exactly as `suite` does; a parity test on the same file | Opus | accepted: `clean_answers` cleans answer files the same way on suite and insights; names and the service map load without the model |
| 2.9 | Schema per profile: the code that creates only a profile's tables (kernel + its own), tested on every profile, so step 3.5 only runs a tested command | Opus | accepted: `KERNEL_TABLES` and `PROFILE_TABLES` behind `RCM_SCHEMA_SCOPE` (all by default, profile from 3.5); kernel code skips tables a database does not hold |
| 2.10 | Monthly volume: per-minute limits stay hard (429); at 100% of the monthly plan the meter records overage and Control alerts; a hard stop only above 105% of the plan (owner, 2026-11-10) | Opus | accepted: overage recorded past 100% (`api_usage_buckets.overage`, alembic 0032), refused above 105% in one atomic UPDATE; Control alert `monthly_overage` |

### Phase 3: hosting on one server
| Step | Work | Executor | Status |
|---|---|---|---|
| 3.1 | Static landing with no API calls (D1 scheduler embed, settings at build time, Cloudflare Web Analytics); GitHub Action deploys to Cloudflare Pages | Opus | accepted: the site calls no API (checked in `check:bundles`); Google Calendar booking page framed; Cloudflare Web Analytics only with a token; `pages.yml` deploys to Cloudflare Pages when the secrets exist; `_headers` CSP and `_redirects` |
| 3.2 | Cloudflare Pages project and apex/www switch; runs after 3.4. Before it, step 3.2a (Opus): the privacy policy and terms drop PayPal and the old booking service and name Cloudflare Web Analytics and Google's booking page (owner reviews the wording), and old /app/ links redirect to the demo host | Claude and the owner | done 2026-11-11: teriaq-site on Cloudflare Pages (deployed by `pages.yml`), teriaqhealth.com and www attached; old /app/ links go to the demo host |
| 3.3 | Server prep: disk to 60 GB, prune old images and release archives (and any marketing copy), swap, memory limits, `/srv/teriaq/<deployment>/` layout, cloudflared | Claude, owner approves | accepted 2026-11-11: database backup; snapshot snap-0061350d7d48f3519 (delete after 2026-11-18); two unused images and the 5.8 GB build cache removed; disk 30 to 60 GB online, no restart (90% to 34% used). Swap (4 GB) and cloudflared (token tunnel) were already there. Memory is the limit for 3.5: 7.6 GB, the local model 2.6 GB |
| 3.4 | Demo moved to the main server as demo.teriaqhealth.com; booking container dropped; old `/app/` links redirect | Claude, owner approves | done 2026-11-11: demo at demo.teriaqhealth.com from /srv/teriaq/demo on the main server (docker/deployments/demo; ports 8101/8180; no booking container); its env and database moved from the demo server without being shown; tunnel `teriaq-app` route and DNS added; /app/... redirects to the new paths. The old demo stays up until the apex switch (3.2) |
| 3.5 | Retire the subscribers' `suite` stack (app.teriaqhealth.com) and delete its test accounts (D4). Services are deployed only when a client subscribes (owner, 2026-11-11): then one deployment per chosen service under /srv/teriaq/<service>/, keys and subscription from Control, the API gateway when the first API client signs, `RCM_SCHEMA_SCOPE=profile` | Claude, owner approves | retirement done 2026-11-11: database backed up to S3 (encrypted), containers and the local model removed, volumes and images kept until 2026-11-18; app.teriaqhealth.com removed from the tunnel and DNS; memory free 6 GB. Per-client deployment waits for the first client |
| 3.6 | Cloudflare Tunnel for every hostname; no inbound ports; SSH replaced by Session Manager | Claude and the owner | done 2026-11-11: AWS Session Manager (`scripts/ssh_config`, role policy AmazonSSMManagedInstanceCore, plugin on the laptop); security group `teriaq-dev-ssh` has no inbound rule; the old tunnel `teriaq` deleted; the Makefile drives one server |
| 3.7 | Demo server: encrypted backup to S3, verified, instance terminated, address released; volume deleted after 7 days | Claude and the owner | done 2026-11-11: databases to S3 (encrypted), snapshot snap-040baaa8f566cea0a (delete after 2026-11-18), instance terminated by the owner; Control's retired deployments disabled by the owner |
| 3.8 | Releases from CI: tests, image tagged by commit, deploy by tag; cache the OCR apt packages in CI (about 3.5 of 8 to 12 minutes) | Opus | accepted: tesseract .deb files cached in CI; `release.yml` builds and labels the image on v* tags (no push); `scripts/deploy_tag.sh` (not run yet); allow-list `.dockerignore` (context 2.9 MB, no data or .env) |

### Phase 3b: Control is the one console (owner, 2026-11-11)
The owner runs everything from Control: servers, deployments, the demo, data. Control stays on the pull model for
data (it never calls a product's API); actions on the server go through AWS (Session Manager Run Command with a fixed
allow-list of scripts), each one written to Control's audit. Owner decisions: Control moves to a small always-on
server of its own; actions need the owner's sign-in only, no extra two-step check per action (to be added on request).

| Step | Work | Executor | Status |
|---|---|---|---|
| C.1 | Every deployment reports to Control: a reporter for the demo; new deployments registered automatically | Claude | done 2026-11-11: the demo registered in Control as `Demo` (audited) and its read-only reporter running; new deployments get one at C.5 |
| C.2 | Demo keys issued and revoked in Control; the demo pulls them signed, like API keys; the demo's own owner page for them goes | Opus | accepted: control_demo_invites with owner routes (key shown once, SHA-256), a signed demo-keys snapshot the demo pulls every 60 s, the demo's own issue and revoke answer 409 while it pulls, a Demo keys page in Control; 18 new tests |
| C.3 | Control on its own always-on server (smallest type the AWS plan allows), its database moved, its own tunnel route; its role may start, stop and describe the main server and run allow-listed scripts on it | Claude, owner approves | done 2026-11-11: `teriaq-control` (t4g.small, encrypted disk, no inbound port, Session Manager) runs Control from /srv/teriaq/control at release 2c21d63, its own tunnel; database moved intact; signing key made; the old copy on the main server stopped (volumes kept until 2026-11-18). Its own IAM role for server actions comes with C.4 (the owner runs the IAM commands) |
| C.4 | Server actions from Control: start, stop, status, deploy a tagged release to a deployment, restart a service, back up now; fixed scripts under /srv/teriaq/bin, never a free shell; every action audited with who, what, result | Opus | done 2026-11-11: teriaq-action installed on the main server, SSM document teriaq-server-action active, Control's role teriaq-control-ec2 (start and stop the main server, that document only), read-only deploy key and clone at /srv/teriaq/src; Control aec9a85 with the Main server page. Checked: status through SSM, an injected value refused by AWS, a permission outside the role refused |
| C.5 | Deploy a client's service from Control: folder, secrets, agent key, compose up, tunnel route and DNS through the Cloudflare API, registration; and retire | Opus | accepted: service and gateway templates, provision and retire on the server, a one-time enrollment code (HMAC, single use, 15 minutes) so no secret travels through AWS, Cloudflare routes from Control (manual steps without a token), Deploy and Retire on the Main server page; 27 new Control tests. Installed 2026-11-11 (SSM document v2, script b083b55, Control 8bd7625 with the Cloudflare settings); backup and restore drill checked on the demo |
| C.6 | Data from Control: backups and their restore drill, an organization's purge with a receipt (absorbs 5.6) | Opus | accepted: backups listed and kept 14, a restore drill in a throwaway container with counts compared, a 30-day drill alert, an organization's purge (dry run first, name typed again, refused while subscribed) with a receipt of counts only; isolation test on two tenants. Installed 2026-11-11 (SSM document v2, script b083b55, Control 8bd7625 with the Cloudflare settings); backup and restore drill checked on the demo |

### Phase 4: UI and UX
| Step | Work | Executor | Status |
|---|---|---|---|
| 4.1 | UX spec: the roles' daily jobs, one navigation level, split view (list + detail), row anatomy, states; clickable HTML mock on synthetic data; owner approves | Opus | todo |
| 4.2 | Primitives: Table, SplitView, Toolbar, StatusPill, EmptyState, Drawer; tokens only | Luna | todo |
| 4.3 | Rebuild the Recovery work list and line detail on the spec; TriagePanel split into small components | Opus | todo |
| 4.4 | Package review and follow-up on the same pattern | Opus | todo |
| 4.5 | Insights web app on the same pattern | Luna | todo |
| 4.6 | Visual QA: AR / EN, 1440 / 390, light / dark, keyboard, no overflow | Sol | todo |

### Phase 5: production readiness and security
| Step | Work | Executor | Status |
|---|---|---|---|
| 5.1 | PostgreSQL per production deployment; encrypted daily backups to S3; a timed restore drill with evidence | Sol | todo |
| 5.2 | Monitoring and alerts: uptime, 5xx, latency, memory, disk, backup failure, to the owner's email | Sol | todo |
| 5.3 | Secrets in AWS SSM Parameter Store; rotate once | Sol | todo |
| 5.4 | Security review against OWASP ASVS level 2; pip-audit and npm audit in CI; page CSP; proxy log redaction; Cloudflare rate rules; verify the clinical-text guard of step 2.7 | Opus review, Sol fixes | todo |
| 5.5 | One-command move of a deployment to another server, rehearsed; Kingdom host ready before the first real data | Sol, owner | todo |
| 5.6 | Audited purge of an organization's or an upload's data (prospects of the free Denial X-ray once the report is delivered; PDPL requests), with a receipt recorded in Control that names counts and time, never data | Opus | absorbed by C.6 |

Order: phases 0 to 2 done. Phase 3: B5 (3.1, 3.8) done; then the legal texts and redirects (3.2a), 3.3 server
prep, 3.4 the demo on its own host, and only then 3.2 the apex switch (today teriaqhealth.com/app/ is the demo, so
the demo must answer at demo.teriaqhealth.com before the apex leaves the demo server); then 3.5 to 3.7. Then 4, 5.
