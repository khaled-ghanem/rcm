# CLAUDE.md — RCM pre-submission denial prediction

Project memory for Claude. Read this first; it was written from a full read of the code (2026-10-22).
The user (Khaled) writes in Egyptian Arabic; answer in Arabic unless asked otherwise. Code, comments and docs are English.

Current product separation and B2B review (2026-11-07): [product deployments](docs/product_deployments.md) and
[readiness review](docs/commercial/20261107/b2b_readiness_ar.md). `RCM_PRODUCT_PROFILE` defaults to `suite`, preserving
the demo; `recovery` and `prediction` restrict routes and startup dependencies. Restricted production requires explicit
service subscriptions. These changes are local foundations, not an operational staging environment or a declaration
of commercial readiness. Read `AGENTS.md` for current engineering safeguards. Historical synthetic-world experiments
below are not permission to export clinical data to external providers.

Deployment follow-up (2026-11-09): [verified subscriber/demo release](docs/engineering/20261109_release.md),
runtime `ad93276`. Existing stacks stay on `suite`; [independent Control activation](docs/engineering/20261109_control_activation.md)
is live at `control.teriaqhealth.com`, with separate identity/DB and read-only reporters on both hosts. DB/batch volumes were
retained, API runtime files moved into persistent parent volumes, and earlier hashed web assets remain available.

Current implementation map (2026-11-07): [architecture](docs/engineering/20261107_architecture.md),
[operations and limitations](docs/engineering/20261107_operations.md), and [delivery evidence](docs/engineering/20261107_platform_delivery.md).
`control` uses `rcm.control.app:create_control_app` with a separate database and `web` build target. Actual product HTTP
controllers live in `src/rcm/products`; former `api/*_routes.py` paths are compatibility shims. Durable API usage,
workspace ownership, verified privacy workflows and encrypted maintenance backups live in `src/rcm/platform`.
Do not describe templates as deployed monitoring, daily backups, working external notifications or complete erasure.

**How a human denial specialist works and how the agent copies it: [docs/denial_specialist.md](docs/denial_specialist.md)**
(2026-10-28; the plan: shadow specialists, triage card, clinical reviewer for medical necessity, talk-to-payer kit).
**The two-stage intake (2026-10-29, the owner's blueprint): [docs/recovery_two_stage.md](docs/recovery_two_stage.md)**:
every denied line in ready / one paper / close / review with its NPHIES pathway; the one paper read (PDF/Word/text) ->
the justification + a re-adjudication Communication, or a question to the doctor; where the blueprint was corrected.
**Marketing (2026-11-03): [marketing/02_strategy.md](marketing/02_strategy.md)** (three segments, Recovery first, the free Denial X-ray then a launch price) and the LinkedIn campaign in `marketing/campaign/` (section 31).
**Recovery backlog (2026-11-03): [docs/recovery_backlog.md](docs/recovery_backlog.md)**: the changes still to make to
the recovery agent and its intake (the owner is testing and adding items); read it before touching recovery_agent/.
**Recovery redesign (2026-11-03, under discussion): [docs/recovery_redesign.md](docs/recovery_redesign.md)** (real denial
mix, the AI clinical reviewer for MN-1-1, on-demand scoped inputs, decisions to take) and the brief for the outside
expert [docs/recovery_redesign_argon_prompt.md](docs/recovery_redesign_argon_prompt.md).
**The change plan to build from (2026-11-03, for review): [docs/recovery_change_plan.md](docs/recovery_change_plan.md)**
(seven rounds with the outside expert, C1-C57, owner decisions, sprints); **to approve first: the one-page
[docs/recovery_decisions_sheet.md](docs/recovery_decisions_sheet.md)**. Fact: partial approvals are answered by a
Communication per item; never cancel (WI) a claim with a paid item (the NPHIES guide; sheet.py is wrong today, C23).
**Decisions record: [docs/decisions.md](docs/decisions.md)** (what was decided, when, why; open questions). The
2026-10-27 service review and what came of it: [docs/service_review.md](docs/service_review.md); hosting in the Kingdom:
[docs/hosting_ksa.md](docs/hosting_ksa.md) (estimate only, nothing provisioned).
**Business shape (2026-10-26): [docs/platform.md](docs/platform.md)** (static site + cheap demo + the subscribers'
platform; subscriptions; models per hospital; work order). **Product direction lives in [docs/roadmap.md](docs/roadmap.md)** (brand Teriaq | ترياق, two rule layers, phases,
decisions). Read it before planning any feature. The SGH file is most likely prior-authorization data, not claims.
Claims + the recovery agent (the user's most important component): [docs/claims_and_recovery_architecture.md](docs/claims_and_recovery_architecture.md)
(steps A-H, all built 2026-10-23): world + knowledge base [docs/claims_world.md](docs/claims_world.md), agent
[docs/recovery_agent.md](docs/recovery_agent.md), claims data / check / model / workbench [docs/claims.md](docs/claims.md).
**Administration (2026-10-27): [docs/admin.md](docs/admin.md)**: Teriaq's owner console `/owner` (control plane) apart
from each hospital's `/admin`; branches with network ranges (off / monitor / enforce, anti-lockout, owner break-glass);
invitations instead of passwords; support sessions only with the hospital's permission (administration only, audited);
per-hospital history uploads -> training. Phases 2 (two-step sign-in, TOTP) and 3 (the hospital's own sign-in through
OpenID Connect; each branch's data) built the same day. Since 2026-11-02 (section 30) two-step sign-in is required
by default only in prod (`REQUIRE_MFA`; the demo sets 0), a browser can be trusted for 30 days, and sessions renew
silently from an HttpOnly refresh cookie for 30 days of use.
**Service review (2026-10-27): [docs/service_review.md](docs/service_review.md)**: each service judged against how
the Saudi revenue cycle really runs (research + hands-on): Recovery and Insights lead; the Auditor belongs in the
approvals desk (API), its batch is a back-test; Claim Check folds into Recovery for now; Documentation becomes a
coder/CDI assistant; NPHIES bundles as the one data path; real data only in the Kingdom; a ranked work plan.
**Who sees what (2026-10-27): [docs/access_model.md](docs/access_model.md)**: entitlements (owner: subscriptions per
service with a number of branches the customer's admin picks, the price book with "from" prices and smart discounts,
the contract price) apart from roles (organization admin, branch admin, staff with a role per service: recovery
viewer < preparer < approver, documentation viewer < coder < clinician, others viewer < user); optional four eyes on
recovery packages. Customers are organizations of a kind (hospital, medical complex, clinic, ...), not only hospitals.

## 1. What the system is

A Saudi hospital Revenue-Cycle-Management tool with five services on one backend (each sold alone; the web app is a
marketing front door at `/` with the services as cards, section 13):

1. **Claim Auditor** (pre-submission): for each claim *service line*, predict whether the payer (insurer) will approve,
   partially approve or reject it, and why. Output is a traffic light per line (green / yellow / red / grey) with an
   explanation, next steps and an Excel result. Advisory only: "the payer decides".
2. **Denial Intelligence**: from *adjudicated* files (with the payers' answers) rank where money is lost and why.
3. **Denial Recovery** (`/recovery`, the flagship service since the 2026-10-24 redesign; sections 20-21, 29): it opens
   on the **denied lines** sorted into buckets (section 29); the **claim-recovery agent** on the hospital's own claims (playbooks + tools + verifier; a person approves every
   package; negotiation over rounds up to the CHI settlement center), plus `/recovery/cases`: denied lines of the payer
   answer files grouped into appeal cases with status tracking and letter drafts.
4. **Claim Check** (`/claims`, section 21): the hospital's own claims (uploads, encrypted clinical text) checked before
   sending (scrubber + decomposed risk model).
5. **Documentation & coding** (`/documentation`, section 27): a doctor's recording or text -> a faithful English clinical
   form (verified) -> ICD-10-AM and SBS suggestions a doctor ticks -> the pre-submission check (+ necessity note).
   One local Qwen model (`services/llm_engine.py`) serves dictation, the advice and the recovery agent.

Domain words: payer = insurer (`CategoryName`); request = `SubRequest` prefix + visit time; NPHIES/CHI codes such as
`MN-1-1` (families MN medical necessity, SE supporting evidence/documentation, CV coverage, BE billing, AD administrative).
"cut" = partial OR rejected. Bilingual EN/AR everywhere (RTL UI).

## 2. Commands

```bash
source .venv/bin/activate         # Python 3.12 venv already exists; package installed editable (pip install -e ".[dev]")
make test                         # pytest tests -q   (slow: session fixtures train small LightGBM models on synthetic data)
make lint                         # ruff check src tests      (line-length 110; claims_parser.py & eda_claims.py exempt)
make typecheck                    # mypy src
make clean-data                   # data/raw/approval_data_sent_to_cand.csv -> data/processed/claims_clean.parquet (+service_code_map.json, clean_issues.json)
make train [PARAMS=models/tuning/best_params.json]   # trains full + no_clinical + reason, sets alias "production"
make evaluate                     # docs/reports/holdout_report.{md,json}
make tune | mine-rules | tradeoff | text-experiment | text-supervised | pseudo-member | reason-weights | coverage-doc
make world [WORLD_ARGS="--claims 20000 --no-db"]   # synthetic claims world -> data/world/<id>/ + tenant "sandbox" (~40 s, ~3 GB)
python ml/build_world.py --hard --no-db           # hard variant (30% shorthand records, 30% approvals off the hospital system)
python ml/evaluate_agent.py [--agents playbook,appeal-all,no-action,hybrid]   # docs/reports/agent_evaluation.{md,json}
python ml/denial_xray.py --raw answers.csv --out xray.html [--lang ar|en] [--organization N] [--synthetic]   # Denial X-ray
python ml/train_claims_model.py                   # decomposed claims model on the newest world -> models/registry/claims
make demo                         # synthetic data + demo models (no real data needed)
python ml/build_icd10am.py --from-package | --from-file <licensed list>   # data/reference/icd10am.json.gz
python ml/evaluate_dictation.py [--gguf <model>] [--every-scenario 3] [--tenant <id>]   # docs/reports/dictation_eval.md
python scripts/aws_sync.py pull-hf | push-s3 [--dry-run] | pull-s3    # models + reference data <-> Hugging Face / S3
pip install -e ".[aws,local-llm,dictation]" --extra-index-url https://abetlen.github.io/llama-cpp-python/whl/cpu
make api                          # uvicorn rcm.api.app:create_app --factory :8000 (--reload)
make worker                       # queue worker (only when RCM_BATCH_MODE=queue)
make web                          # cd web && npm install && npm run dev   (:5173, proxies /v1 -> :8000)
make / make help                  # every running command; the table is MAKE_COMMANDS.md (keep the two in step)
make local | local-api | local-app | local-site | local-docker | local-demo-data | local-llm-key | local-booking-google
make server-<start|stop|status|deploy|logs|restart|ssh|tunnel|public|link|llm-key>   # dev server = subscribers' platform
uvicorn rcm.booking.app:create_booking_app --factory --port 8100   # the site's booking alone (container `booking`)
python -m rcm.booking.visits [--days 30]   # the site's page views by source and page, and the meetings booked
make demo-<same> | demo-reset | demo-booking-keys   # the demo server = landing page + booking + demo (/app/), always on
make cloud-<start|stop|status|deploy|links>   # both servers at once
python ml/make_demo_export.py; python ml/reset_demo.py   # a fully synthetic export -> the demo's sandbox world (nightly there)
python ml/train_tenant.py --tenant X --raw history.csv [--promote]   # a hospital's own model, compared, gated
#   RCM_API_TARGET=http://localhost:8010 VITE_DEV_TENANT=sandbox npx vite   -> other API port; dev sign-in into the sandbox world
#   (port 8000 on this machine is taken by another project: run this API with --port 8010)
make up / down                    # docker compose: api :8001, web :8082, postgres :5433, worker (README says 8080: stale)
cd web && npm test                # vitest;  npm run build = tsc -b && vite build;  npm run lint = tsc --noEmit
```
Single test: `.venv/bin/python -m pytest tests/unit/rules/test_rules.py -q -k name`.
CI (.github/workflows/ci.yml): ruff + pytest on py3.12; web npm ci/test/build on node 22.
Sign-in: accounts (`user_accounts`) with scrypt hashes; the web app signs in at `/login` (staff) or `/admin/login` (the
admin console). Local dev: `.env` (git-ignored) makes the admin `khaled` (tenant demo) at API start, its password is
`RCM_BOOTSTRAP_ADMIN_PASSWORD` there; `.venv/bin/python -m rcm.api.accounts create|password --username ...` (asks for the
password). No open demo: visitors book a meeting at `/book` (our own booking: Google Calendar free times + PayPal, Confirm
works only once paid; RCM_BOOKING_FEE_USD 0 = free; its own service `rcm.booking`, docs/booking.md), then the admin
makes a demo key at `/admin/demos` that opens RCM_DEMO_TENANT (synthetic) until it expires. `POST /v1/dev/token` still
exists in dev for scripts.

## 3. Repo map

```
src/rcm/
  data/        claims_parser.py (THE normalizer, 980 lines), schema.py (labels, splits, leakage), targets.py, dataset.py
               (partitions), file_checks.py (chk_* columns), member_key.py (repeat features), name_mapping.py (aliases),
               privacy.py (HMAC, small-cell suppression), clean_cli.py, eda_claims.py (offline EDA report),
               national_checks.py (PA category / payer threshold / SBS validity columns), membership.py (`is_in`)
  adapters/    canonical.py  CanonicalRequest/Line -> raw export layout (so clean_claims stays the only normalizer);
               nphies.py  NPHIES FHIR messages (ClaimResponse, CommunicationRequest) -> claim decisions + info requests
  features/    spec.py (single list of features), pipeline.py (FeaturePipeline), vocabulary.py, chunking.py,
               blocks/{core,clinical,request,price,target_enc,text}.py  (@register_block)
  models/      lgbm.py, train.py, calibrate.py, thresholds.py, build.py, registry.py, predict.py (Predictor/routing),
               reference.py (novelty/outlier profile), service.py (ScoringService = the one scoring path),
               explain_model.py (LightGBM contributions -> top factors), reason.py (reason-family model),
               evaluation.py, metrics.py, tuning.py, tradeoff.py, pseudo_member.py, text_supervised.py (experiments)
  rules/       engine.py (Rule/Scope/RuleSet), operators.py (@register_operator), store.py (per-tenant rules in the DB,
               lifecycle), measure.py (test on history + what-if), mining.py (candidate mining)
  decision/    composer.py  probabilities + alerts + rules + checks -> light/confidence/borderline/assessment
  explain/     templates.py (explain_line), notes.py (data notes), strings_en.py / strings_ar.py (SAME names),
               lang.py, nphies.py + data/nphies_reasons.json (71 official codes EN/AR), code_coverage.py
  batch/       excel.py (read_upload, process_file, result workbook), report.py (summary json + lines parquet), jobs.py
  outcomes/    ingest.py, store.py, intelligence.py, recovery.py, appeal.py, reasons.py, words.py, xray.py (Denial X-ray
               report), memory.py (payer memory: payer x service denial rate and codes from the org's own answers)
  advice/      evidence.py, prompt.py, llm.py (GeminiClient), verifier.py, service.py              (untracked/new)
  localize/    glossary.py, translator.py (NameLocalizer, deep_translator), factory.py              (untracked/new)
  world/       the claims world (section 19): base.py (what is taken from the export), contracts.py, documents.py,
               mechanisms.py (mechanisms, routes, assertions, remarks), synthetic.py (generator + answer key), checks.py,
               report.py (validation report), bundle.py (world folder), evidence.py (evidence ids), official.py
               (NPHIES / CHI sections, PA categories), kb.py (knowledge base in the DB: world writer, uploads, reads)
  db/          models.py (SQLAlchemy), world_models.py (knowledge base + claims tables + recovery_packages), crypto.py
               (EncryptedJSON, RCM_DATA_KEY), session.py (create_schema + ADDED_COLUMNS), aliases.py, review.py
  recovery_agent/  types.py (actions, routes, Package), tools.py (Toolbox: evidence-returning reads), intake.py, reader.py,
               playbooks.py (Investigator), agent.py (PlaybookAgent, rounds), drafting.py (EN/AR letters), verify.py,
               service.py (RecoveryService: queue, packages, review, answers), llm_assist.py + llm_agent.py (HybridAgent),
               factory.py (model clients from settings), evaluation/{truth,payer,staff,harness,metrics,baselines}.py,
               sheet.py (NPHIES action sheet), triage.py (two-stage intake: buckets, evaluate, workbook), router.py
               (the one paper per denial), sufficiency.py (the gate, CDI query, justification, Communication), extract.py
  codes/       sbs_parse.py (CHI PDF -> catalogue), sbs.py (SbsCatalog, validity), matcher.py (name -> SBS candidates),
               mapping.py (review queue), data/sbs_v3.json.gz, icd.py (ICD-10-AM catalogue + matcher), search.py (both)
  dictation/   form.py (sections, verify_form, gaps), engine.py (Transcriber, structure, suggest_codes), synthetic.py
               (54 dictations), store.py (samples upload, synthetic seed), service.py (DictationService)
  services/    llm_engine.py (UnifiedRCMModelEngine, LocalLlmClient, clients()), s3_storage.py (FileStore: LocalStore /
               S3Store, configure, mirror), dictation_coding.py + data/saudi_codes_index.py (the prototype's names, thin)
  claims/      context.py (ItemContext mechanism columns), scrubber.py (problems EN/AR), model.py (ClaimsModel heads),
               ingest.py (claims/approvals/coverage/documents uploads), service.py (ClaimsService: check, list, delete)
  api/         app.py (create_app factory), batch_routes.py, mapping_routes.py, outcome_routes.py, rule_routes.py,
               kb_routes.py, recovery_routes.py, claims_routes.py, code_routes.py, api_keys.py, dictation_routes.py,
               accounts.py (scrypt hashes, first admin, CLI), auth_routes.py (sign-in, demo, admin users), security.py,
               schemas.py
  booking/     the site's booking, its own service (docs/booking.md): hours.py, google.py (Calendar OAuth), paypal.py
               (Orders v2), store.py (own SQLite), service.py (hold -> capture -> meeting), routes.py, app.py, google_auth.py
  worker/run.py  config/settings.py  logging.py  jsonutil.py  api/errors.py (ApiError, RateLimiter; light)
ml/            train_final.py, evaluate_holdout.py, tune.py, mine_rules.py, make_demo_bundle.py, build_world.py, evaluate_agent.py,
               train_claims_model.py, build_sbs.py, evaluate_sbs_matcher.py, build_icd10am.py, evaluate_dictation.py,
               experiment_*.py, configs/costs.yaml
scripts/       aws_sync.py (pull-hf | push-s3 | pull-s3, allowlist)    Notebooks/ (Kaggle training; reference/ = prototypes)
rules/         rules.yaml (loaded), candidates.yaml (mined, NEVER loaded; 803 candidates, all soft)
web/           React 18 + TS + Vite + react-router 6, no UI lib, vitest + testing-library (site redesign: docs/app.md)
docker/ec2/    docker-compose.yml + deploy.sh: the dev stack on the EC2 instance (llm, api, web; ports on 127.0.0.1)
alembic/       0001..0015 (0004-0015 untracked); docs/ (reports, rule_coverage.md, advice_layer.md, outcomes.md, arabic_names.md,
               rules_engine.md, claims_and_recovery_architecture.md, claims_world.md, recovery_agent.md, claims.md, codes.md,
               live_api.md, app.md, roadmap.md)
models/registry/<full|no_clinical|reason|claims>/<version>/   data/{raw,processed,batches,tmp,demo,world}  (git-ignored)
tests/         unit/*, api/*, integration/*, leakage/*, synth.py (synthetic CSV generator), helpers.py (make_frame)
```
Root leftovers: `rule_coverage.md` (stale copy of docs/rule_coverage.md), `UPDATE_CHANGES.md`, `DELETE_OLD_FILES.sh`, `rcm.db` (dev sqlite).

## 4. Data: the raw export and the cleaner

Raw CSV columns (`RAW_COLUMNS`, 22): VisitDateTime, CategoryName (payer), CompanyName, Grade, DoctorDepartmentName,
ServiceCategory, SubRequest ("31518-OTH"), SubRequestFollowupFrequency, ServiceCode, ServiceName, ServiceDate,
RequestQuantity, RequestAmount, ApprovedQuantity, ApprovedAmount, LastStatus, LastApprovalDateTime,
LastApprovalStaffRemarks, rejection_reason, ICDCODE, ChiefComplains, Age. Optional patient id: PatientID/MRN/FileNo...

`claims_parser.clean_claims(raw, ...)` is the ONLY normalization path (training, API, Excel, adapters). Highlights:
- dates: detects MDY/DMY by parts > 12; MIXED raises DateOrderError; serving forces `date_order="MDY"`. Supports 2-digit years.
- payer: `normalize_payer` via ordered `PAYER_RULES` regexes -> canonical (e.g. "AL RAJHI", "TAWUNIYA", "BUPA");
  `PAYER_TYPES`: government (MOH, GOSI), **internal** (EXPENSE ACCOUNT, DIRECT ACCOUNT, CHARITY, RED CRESCENT / EMERGENCY,
  PRINCE CATEGORY), else commercial. Internal payers are excluded from training and never scored. **NCCI = TAWUNIYA**
  (its old name; merged 2026-10-23 in every use and model, incl. "NCCI - SGH STAFF POLICY").
- text columns are UPPER-CASED (`department`, `service_category` -> "INVESTIGATIONS", "PHARMACY", "OTHER PROCEDURES").
- service identity: `service_name_canonical` (initialism/alias rules, `SERVICE_ALIASES`) -> `service_key` via the learned
  `service_code_map` (ServiceCode -> most frequent canonical name). The map is saved with each model and reused at serving.
- grade -> grade_class / copay_pct / cap_sar / grade_key ("A|20|100"). Age parser handles EN/AR units, refuses ambiguity.
- ICD: n_icd, icd_primary, icd_category (3 chars), icd_categories ("E11|I10", all codes), icd_format_ok.
- `request_key` = request_group_id + "|" + visit timestamp. `event_dt` = service_dt or visit_dt; `event_month` "YYYY-MM".
- outcome: from status (APPROVED / PARTIAL... / REJECT|DENIED|DECLINE), fallback from amounts. Values:
  `approved_full`, `approved_partial`, `rejected`, `unknown`. Approved < requested is co-pay/contract price, NOT partial.
- reasons (only for cut lines): reason_text, chi_code(s), chi_family, `reason_group` in
  history_dependent | medical_necessity | documentation | coverage_billing_admin | free_text_only | no_reason | not_cut.
  `HISTORY_DEPENDENT_CODES` (AD-2-4, CV-3-2, CV-1-8, CV-4-8, CV-1-9, CV-3-1, CV-3-3, CV-3-4, CV-1-6, CV-1-7).
- `exclude_reason` / `train_eligible`: unknown_outcome, non_insurance, internal_payer, status_amount_conflict, stale_denial, stale_text.
- clinical defect months: months whose ICD fill rate < 0.5 x median -> `clinical_defect`; clinical model columns are NaN'd.
  `trust_clinical=True` at serving (defects describe the training export, not today's patient).
- time split: `split` = train / valid (last 3 healthy months) / test_no_clinical (defect months) / dropped (small edge months).
- **LEAKY_COLUMNS** (raw + derived post-decision columns) must never be features or rule fields; `assert_no_leakage` enforces.

`dataset.make_partitions`: fit = train minus its last month; **calib = last train month** (early stopping, isotonic
calibration, thresholds); valid and test_no_clinical are only for evaluation. Targets: y3, `y_cut` (partial|rejected), `y_rej`.

## 5. Features (`features/spec.py` is the single source)

Groups: core, clinical, request, price, target_enc, text. `DEFAULT_GROUPS` = all but text (full model);
`NO_CLINICAL_GROUPS` = core, request, price. Each `FeatureSpec(name, kind cat|num|bool, group, sources)`; sources are
checked for leakage. `FeaturePipeline` fits blocks, CategoryVocabulary (min_count 50 -> rare = "OTHER"), saves state +
`signature` (hash of names/kinds; changing the spec invalidates saved models -> retrain). Target encoding uses 5-fold
GroupKFold OOF by request in training (smoothing 50). Transform is chunked by request (never splits a request).
Add a feature: add FeatureSpec rows + logic in a `@register_block` block; update `FEATURE_LABELS` in strings_en/ar.

## 6. Models

- Two binary LightGBM heads per model: `cut` and `reject`, bagged over seeds (42..46), early stopping on calib.
- Isotonic calibration -> p_reject <= p_cut, p_approved = 1-p_cut, p_partial = p_cut-p_reject.
- Two models: `full` and `no_clinical`. `predict.route_lines`: full model only if the line has ICD or complaint text and
  no clinical defect; `clinical_quality` ok | missing_fields | defect_month.
- Thresholds (`thresholds.py`, chosen on cross-fitted calib scores): `p_cut_min` = max(precision floor
  `min_precision_yellow`, alert-share cap `max_alert_share`); per-payer stricter `payer_p_cut_min` (payers with >= 1000
  calib lines; 1.01 = never alert). Alert iff p_cut >= threshold AND recovery_rate*p_cut*amount > alert_cost_sar AND
  amount >= floor. Costs in `ml/configs/costs.yaml` (min_precision_yellow 0.7, max_alert_share 0.25, alert_cost 5 SAR, recovery 0.5).
- ReferenceProfile (`reference_profile.json` per version): known payer/department/service names (>=5 lines), 99.9%
  unit-price/qty limits per service, amount cap 150k SAR, service->category, internal payer approval stats.
  `apply_outlier_penalty`: implausible lines get p_cut += (1-p_cut)*0.25 (RCM_OUTLIER_CUT_BOOST).
- Reason model (`reason.py`): multiclass LightGBM on cut lines with a CHI code whose family matches reason_group; classes
  are sub-codes with >= 300 lines plus "<FAMILY>-other"; per-family/per-code reporting thresholds from calib (precision
  0.6 / 0.5). Trained with `--reason-weight-power 0.5`. Only asked for yellow/red scored lines with no fired rule.
- Registry: `models/registry/<name>/<version>/` {boosters.joblib, calibrators.joblib, feature_pipeline/, thresholds.json,
  costs.json, metrics.json, metadata.json, service_code_map.json, reference_profile.json}; `aliases.json` (latest, production).
  Version = `YYYYMMDD-HHMMSS-<gitsha>`. Current production (retrained after the NCCI merge, 2026-10-23): full
  `20261023-034236-02599f7`, no_clinical `20261023-040315-02599f7`, reason `20261023-041050-02599f7`; alias
  `previous_production` = the 20261022 versions. Claims model: `models/registry/claims` `20261023-042719` (section 21).
- Current hold-out (valid, 319k lines, cut rate 0.255): PR-AUC 0.6832, ROC 0.8277, ECE 0.0177, recall@P70 0.509,
  lift@10% 3.28 (equivalent to before the merge); baseline (service cut rate) PR-AUC 0.49. test_no_clinical PR-AUC 0.648.
  Text features and pseudo-member history were tested and rejected (gain too small). Reason model accuracy ~0.70 (0.84 when shown).

## 7. Scoring path (`models/service.py` ScoringService)

`prepare(raw, aliases)`: clean_claims(MDY, service_map, trust_clinical) -> apply_name_mapping (saved alias > formatting-only
match; difflib suggestions are never auto-applied) -> add_file_checks (chk_*) -> add_repeat_features (rep_*, member key =
hashed PatientID else pseudo key company|grade|age|department; in memory only).
`score_clean(clean, tenant_id, rules=None)`: reference checks -> Predictor -> outlier penalty -> alert flags ->
rules.evaluate -> `decision.compose` -> reason family (first fired soft/hard rule's family, else reason model).
Rules are **per tenant**: `service.rules_for(tenant_id)` asks `rule_source` (the app/worker wire
`RuleStore.active_ruleset`); no source or no tenant -> `service.rules` (the YAML file); a failing source falls back to the
file with an error log. A batch fetches the rule set once (`process_file`) and passes it down.
`compose` light logic: alert | any soft/hard rule | outlier -> yellow; novel payer/service or internal payer ->
`not_assessed` (grey unless a soft/hard rule or outlier fires); internal payer -> green, or yellow if historical approval
< 0.90; any **hard** rule -> red. **info rules only appear in rules_fired** (never light, borderline, grey or reason).
borderline = |p_cut - threshold| <= 0.05. confidence low if no_clinical/missing/novel, else high/medium by band.
Entry points: `score_request` (API JSON, returns ScoreResponse), `score_frame` (batch; adds data_notes_<lang>, factors_<lang>),
`mapping_report` (pre-check of unknown names). `reload()` loads everything then swaps (failed reload keeps old model).

## 8. Rules (engine v2, per tenant in the database — full doc: [docs/rules_engine.md](docs/rules_engine.md))

Rule definition: id (starts with family), title(+_ar), family (MN/SE/CV/BE/AD), action hard|soft|info, message(+_ar),
optional chi_code, `when: {all: [{field, op, value}]}`, optional `scope {payers, effective_from, effective_to}`,
`pack` national|payer|learned|custom, `source`, `validation` (deterministic official check). Operators: eq ne in not_in
gt gte lt lte is_true is_false is_null not_null contains has_token. **hard** needs measured precision >= 0.98 on >= 200
lines. **info** never changes the light. Fields must exist in the prepared frame and not be leaky.
`rules/rules.yaml` only SEEDS tenants (`RuleStore`): first seen -> enabled rules active, others paused; rules added to the
file later arrive as drafts. Lifecycle per version: draft -> measured -> approved -> active <-> paused, retire; edits of a
measured version open a new version; activation retires the previous serving version; every change -> `rule_events`
(the newest id = tenant revision = cache key). Measurement (`rcm/rules/measure.py`, background): on the `valid` months of
`RCM_HISTORY_PATH`, baseline = model alerts on assessable lines + outliers + other active soft/hard rules; stores
precision, lift, overlap/added, simulation (current / warning / note), by_payer, by_department, verdict. Model flags are
cached in `<data_dir>/cache/`. Admin API under `/v1/admin/rules` (section 12).
National pack (2026-10-23, `validation: true`): AD-PA-NOT-REQUIRED (info; `pa_not_required` = no line in a CHI PA
category and request total < the payer's `pa_threshold_sar` from kb settings, applied per tenant in `score_clean` via
`ScoringService.threshold_source`), AD-SBS-NOT-ACTIVE (soft; `chk_sbs_not_active`). Columns from
`rcm/data/national_checks.py` (prepare + measure.prepare_lines).
Shipped: AD-DUP-SERVICE-IN-REQUEST (soft, lift 2.06),
SE-NO-CLINICAL-DOCUMENTATION (disabled, see section 17), AD-MISSING-FIELD, BE-INVALID-QUANTITY, BE-INVALID-AMOUNT, AD-DATE-INCONSISTENT,
AD-ICD-FORMAT-INVALID (info), AD-REPEAT-SAME-DAY (info), CV-REPEAT-14D (disabled), MN-PALLIATIVE-CARE.
`ml/mine_rules.py` measures them and writes candidates.yaml + docs/reports/rule_mining.md. No hard rules exist today.

## 9. Batches, reports and files

Upload `POST /v1/batches?lang=&kind=audit|adjudicated` -> `data/batches/<id>.input.{csv|xlsx}` (deleted when the batch
ends; `batch/storage.py` encrypts it and the result workbook with RCM_DATA_KEY when set) -> run inline
(BackgroundTasks) or by the worker (status queued -> claimed -> running -> done|failed; stale running requeued after 30 min).
Audit output: `<id>_result.xlsx` (original columns + RCM_* columns, formula-injection sanitized, localized sheet/column
names, Summary + Unmapped names sheets), `<id>_summary.json` (dashboard numbers), `<id>_lines.parquet` (one row per line,
texts stored in BOTH languages: rules_json_en/ar, advice_json_*, notes_json_*, explanation_json_*, factors_json_*, plus
*_ar name twins). `read_upload` blanks the payer-answer columns (LEAKY_RAW_COLUMNS) unless keep_response.
Required upload columns: VisitDateTime, CategoryName, ServiceCategory, SubRequest, ServiceCode, ServiceDate,
RequestQuantity, RequestAmount. Max 500k rows / 50 MB. `detect_file_kind`: adjudicated if >= 50% lines have a status.
Adjudicated output: `<id>_outcomes.parquet` + `<id>_outcomes_summary.json` (outcomes table, plus a blind Auditor score
of the same lines for the back-test).

## 10. Outcomes, advice, localization (newer, untracked code)

- `outcomes/store.combine`: all done adjudicated batches of a tenant, deduped by (request_key, service_code, service_name).
- Intelligence: KPIs with Wilson CIs, monthly trend, by reason group (owner/fixability/action from `reasons.INFO`),
  hotspots & by_reason opportunities ranked by `what_if` (segment shown only with >= 30 lines and Wilson low > baseline),
  back-test of the Auditor. Recovery: case = request + first CHI code (or reason group); status saved in `recovery_cases`
  keyed by HMAC(case_id). Appeal letters: Gemini draft verified, else fixed EN/AR template. Words in `outcomes/words.py`.
- Advice (`/v1/batches/{id}/lines/{row}/advice`): evidence (no patient data, no amounts) -> Gemini JSON -> deterministic
  verifier (language, no new numbers/codes, no promises, no links) -> optional judge call -> `advice_cache` per tenant.
  Any failure -> standard template steps (`source: template`, `fallback_reason`). Change prompts => bump `PROMPT_VERSION`.
- Name localization: glossary -> `name_translations` table -> deep_translator Google (time budget 90 s/batch). Only
  payer/department/service/category names (and top reason texts) leave the server.

## 11. Database (`db/models.py`)

tenants, batches (lang, kind audit|adjudicated), scored_lines (hashes/flags/probs only, from /v1/score), unseen_names
(review queue), name_aliases (tenant, field, source_key=normalize_key), advice_cache, name_translations, recovery_cases,
feedback (unused), audit_log, **rules** (tenant, key, pack, source), **rule_versions** (number, definition JSON, status,
stats JSON, measure_state/error, approved_by/at, activated_at), **rule_events** (audit trail; max id = tenant revision).
Knowledge base + claims world (`db/world_models.py`, every row has `origin` synthetic|uploaded|official|curated):
kb_payers (settings JSON), kb_contracts (terms JSON) + kb_contract_prices + kb_contract_clauses, kb_regulation_sections
(tenant NULL = shared), members (HMAC key, policy dates), pa_records (one row per approval x service), claims (pa_refs,
attachments, diagnoses JSON) + claim_items + claim_decisions (round, reason_codes, remark, info_request) + claim_documents
(sections JSON, never the answer-key facts); **recovery_packages** (tenant, claim_ref, round, status draft|approved|sent|
rejected|superseded, agent, payer, at_stake, priority, deadline, sending, body JSON = package + evidence, reviewed_by/at,
sent_on); **recovery_resolutions** (tenant, claim_ref, item_seq, doc_type, doc_ref, sufficient, body EncryptedJSON =
the reading: quotes, missing, justification / CDI query / Communication; alembic 0024; never for a synthetic tenant,
section 29); **code_mappings** (internal code -> SBS, section 22); **api_keys** (tenant, name, prefix, key_hash = HMAC,
role viewer|operator, last_used_at, revoked_at; section 23); **worklist_marks** (tenant, batch, issue_key, request,
kind, rule_id, status done|dismissed, reason code; section 24); **member_events** (tenant, member_key = HMAC, key_source,
service_key, event_date, request_hash = HMAC; cross-request repeats, section 25); **user_accounts** (tenant, username
unique across tenants, display_name, role, password_hash = scrypt, active, last_login_at; alembic 0015; section 13);
**demo_invites** (admin's tenant, prospect name / organization / email, prefix, key_hash = HMAC, expires_at, uses,
last_used_at, revoked_at; alembic 0016); **subscriptions** (tenant, service unique, plan, starts_on, ends_on,
grace_days, seats, suspended_at, note) + **subscription_notices** (sent once per tenant/service/kind/ends_on) +
`user_accounts.email` / `.services` (alembic 0017); **sites**, **invitations**, **support_sessions**, **training_runs** +
`user_accounts.sites`, `api_keys.site_id`, `audit_log.detail` (alembic 0019; docs/admin.md); `user_accounts.mfa_*`
(alembic 0020); **sso_connections**, **sso_logins** (0021); `batches.site_id`, `claims.site_id` (0022);
`tenants.kind`, **platform_settings** (price book), `user_accounts.service_roles`, `invitations.service_roles`,
`subscriptions.sites_limit` / `site_ids` / `monthly_price` / `billing` (0023, docs/access_model.md). **auth_grants** (refresh and
trusted-browser grants, HMACs only) and the composite indexes of `session.ADDED_INDEXES` (0025, section 30). `claims.diagnoses` and `claim_documents.sections` are `EncryptedJSON` (db/crypto.py: {"enc": token} with
RCM_DATA_KEY, plain JSON without). `session.py` and `alembic/env.py` import world_models to register them.
SQLite by default (`./rcm.db`), Postgres in docker. Schema is created by `create_schema` (create_all + `ADDED_COLUMNS`
ALTERs for old DBs) at API/worker start; alembic 0001-0017 mirror it idempotently.
**Adding a column to an existing table needs both**: an entry in `session.ADDED_COLUMNS` and an alembic revision.

## 12. API (`api/app.py` factory; roles viewer < operator = branch_admin < admin, plus a role per service
(`subscriptions/roles.py`, 403 `service_role`); every route tenant-scoped by the JWT or the API key)

| Method & path | Role | Notes |
|---|---|---|
| GET /healthz, /readyz | - | readyz 503 if model not loaded |
| GET /v1/me | viewer | also tenant_name and products (tenants.config_json["products"], all when unset) |
| POST /v1/score?lang= | operator | CanonicalRequest (<=500 lines), rate limit 60/min per user or `RCM_API_KEY_PER_MINUTE` per key, writes scored_lines |
| GET /v1/models | viewer | metrics, thresholds, rules |
| POST /v1/admin/reload | admin | audit-logged |
| GET /v1/admin/rules?pack=&status=, /meta, /{key} | operator | tenant's rules, builder metadata, detail + versions + events |
| POST /v1/admin/rules; PUT /{key}/draft | admin | create (draft) / edit (new version once measured) |
| POST /v1/admin/rules/{key}/versions/{n}/measure | admin | 202, background test on history; poll the rule |
| POST /v1/admin/rules/{key}/versions/{n}/approve\|activate\|pause\|retire | admin | 409 `lifecycle` when not allowed |
| GET /v1/admin/kb/summary, /payers, /contracts, /contracts/{ref}, /regulations | operator | knowledge base (docs/claims_world.md) |
| PUT /v1/admin/kb/payers/{payer}; POST/DELETE /contracts[/{ref}]; POST /contracts/{ref}/prices/upload, /clauses; POST /regulations | admin | uploads; 409 `sandbox_tenant` in a synthetic tenant; POST /clauses/split (operator) proposes clauses from pasted text |
| GET /v1/review/names | operator | unseen names queue |
| GET /v1/reference/options?field=&q= | viewer | dropdown of known names |
| GET/PUT /v1/mapping, DELETE /v1/mapping/{id}, POST /v1/mapping/check | operator | aliases; check = names pre-check of a file |
| POST /v1/batches?lang=&kind= | operator | 202 + batch_id |
| GET /v1/batches?kind=, /v1/batches/{id}, /{id}/result, /{id}/summary | viewer | result = xlsx |
| GET /v1/batches/{id}/lines?view=&family=&code=&payer=&service=&department=&light=&q=&sort=&order=&lang=&page= | viewer | |
| GET /v1/batches/{id}/lines/{row}/advice?lang= | viewer | LLM advice, rate limit advice_per_minute |
| GET /v1/batches/{id}/requests?kind=&risk=&q=&open_only=&lang=&page= ; PUT /v1/batches/{id}/marks | viewer / operator | correction list (batch/worklist.py); marks done / dismissed+reason / open |
| GET /v1/outcomes/intelligence | viewer | from_month,to_month,payer,reason,department,service,category,min_lines,top; + breakdowns |
| GET /v1/outcomes/lines | viewer | the denied lines of the same filters, most money first (no payer remark) |
| GET /v1/outcomes/recovery/cases, /summary; PUT /status; POST /letter | viewer / operator | |
| GET /v1/recovery/queue?payer=&status=&limit=&offset=, /summary, /patterns?min_total= | viewer | queue rows carry deadline / payer_due; total, at_stake, payers over all matches |
| POST /v1/recovery/claims/{ref}/prepare (201); GET /v1/recovery/packages/{id} | operator / viewer | the agent's draft package |
| POST /v1/recovery/packages/{id}/approve\|reject\|sent; POST /v1/recovery/claims/{ref}/responses (201) | operator | edited letters re-verified; 409 `recovery_state` |
| GET /v1/recovery/triage?bucket=&payer=&owner=&q=&limit=&offset=, GET /v1/recovery/triage.xlsx?lang= | viewer | the two-stage intake (section 29): summary over every line in reach, lines most urgent first, `synthetic` |
| POST /v1/recovery/claims/{ref}/items/{seq}/evaluate (multipart file \| text \| doc_ref) | operator | the paper read; 422 `unreadable_document` (details[0].ar), 409 `no_paper_needed`, 422 `invalid_request`, 503 `data_key` |
| GET /v1/claims?state=draft\|answered\|cut&payer=&q=&limit=&offset=, GET /v1/claims/{ref} | viewer | stored claims |
| POST /v1/claims/check (JSON, nothing stored); POST /v1/claims/{ref}/check?as_of= | viewer | scrubber + risk model + notes |
| POST /v1/claims/upload?kind=claims\|approvals\|coverage&replace= (201); POST /v1/claims/{ref}/documents (201) | operator | 422 `invalid_upload` with the row; 409 `sandbox_tenant` |
| DELETE /v1/claims/{ref} | admin | uploaded claims only; 503 `data_key` when encrypted rows cannot be read |
| GET /v1/codes/sbs/search?q=&category=, GET /v1/codes/sbs/{code}?on= | viewer | SBS V3 candidates; validity on a date |
| GET /v1/codes/mappings?status=&q=; POST /v1/codes/mappings/suggest; PUT /v1/codes/mappings/{internal_code} | viewer / operator | review queue; 422 `invalid_mapping` |
| GET/POST /v1/admin/api-keys, DELETE /v1/admin/api-keys/{id} | admin | POST answers the key once (section 23) |
| GET/DELETE /v1/admin/member-history | admin | rows / members / oldest / keep_days; delete the tenant's history (section 25) |
| GET /v1/auth/options; POST /v1/auth/login {username, password, console app\|admin}; POST /v1/auth/demo {key} | anyone | 401 `invalid_credentials` (same for a wrong name or password), 403 `not_admin` at the admin door, 429 after 8 failed tries per name / 40 per address in 5 min (successes never count); demo = a demo key (401 `invalid_demo_key` / `demo_key_expired`), session never longer than the key |
| GET /v1/site | anyone | public site settings: linkedin_url, contact_email, whatsapp (digits), booking_fee_usd, booking {open, currency, slot_minutes, paypal_client_id} |
| POST /v1/site/visit | anyone | {path, source?} -> 204: a page view, kept only as a daily total per page and source (rcm.booking.visits) |
| GET /v1/booking/slots; POST /v1/booking; POST /v1/booking/{id}/confirm\|release | anyone | the site's booking (rcm.booking, docs/booking.md); served by rcm.booking.app on the server |
| GET/POST /v1/admin/demo-invites, DELETE /{id} | admin | demo keys `tq_demo_...` (HMAC, shown once, 1-60 days; 409 `no_demo` without RCM_DEMO_TENANT) |
| GET/POST /v1/owner/tenants, PUT/DELETE /v1/owner/tenants/{id}/services/{service}, POST /v1/owner/reminders/run | owner | Teriaq's owner console (admin of RCM_PLATFORM_TENANT via the admin sign-in, else 403 `not_owner`): hospitals, dated subscriptions, reminders |
| GET/POST /v1/admin/users, PUT /v1/admin/users/{id} | admin | the tenant's accounts; 422 `invalid_account`, 409 `last_admin` |
| GET /v1/admin/settings; PUT /settings/network, /settings/support; GET/POST/PUT /v1/admin/sites[/{id}]; GET/POST/DELETE /v1/admin/invitations; GET /v1/admin/support-sessions (+ POST /{id}/end); GET /v1/admin/audit; GET /v1/admin/model, POST /model/history, DELETE /model/runs/{id} | admin | docs/admin.md; 409 `network_lockout`; a support session gets 403 `support_scope` on data |
| GET /v1/owner/tenants/{id}; PUT /{id}/network; POST/PUT /{id}/sites; POST/DELETE /{id}/invitations; POST /{id}/support (+ /{sid}/end); POST /{id}/history, /{id}/training; DELETE /{id}/history/{run}; GET /{id}/audit, /v1/owner/audit | owner | the hospital page of the owner console; the owner's acts are written as `teriaq:<user>` |
| GET/POST /v1/auth/invitations/{token} | anyone | see / accept an invitation (user name + password) -> signed in; 409 `invitation_used` |
| POST /v1/auth/mfa, /v1/auth/mfa/setup, /activate; GET/POST /v1/me/mfa[/setup\|activate\|recovery-codes\|disable]; PUT /v1/admin/settings/mfa; POST /v1/admin/users/{id}/mfa/reset; POST /v1/owner/tenants/{id}/users/{aid}/mfa/reset | see api/mfa_routes.py | two-step sign-in (login answers {mfa, mfa_token} first); 401 `invalid_code` / `mfa_ticket`, 409 `mfa_required` / `mfa_self` |
| GET/PUT/DELETE /v1/admin/sso; PUT /v1/owner/tenants/{id}/sso; POST /v1/auth/sso/start; GET /v1/auth/sso/callback | admin / owner / anyone | the hospital's own sign-in (api/sso_routes.py); 403 `sso_required` at the password door for staff when enforced |
| GET /v1/me/sites | viewer | the branches whose data this person sees (`all` = the whole hospital); lists take `site=`, uploads `site_id=` (422 `site_required`, 403 `site_scope`) |
| GET/PUT /v1/owner/pricing, POST /pricing/quote; PUT /v1/owner/tenants/{id} {name, kind} | owner | price book and quotes (api/plan_routes.py) |
| GET /v1/admin/subscription; PUT /v1/admin/subscription/{service}/sites; PUT /v1/admin/settings/recovery {four_eyes} | admin (GET: branch admin too) | 409 `sites_limit` / `sites_all`; approving one's own package with four eyes on: 409 `four_eyes` |
| POST /v1/auth/refresh; POST /v1/auth/logout; DELETE /v1/me/sessions; DELETE /v1/me/trusted-browsers; PUT /v1/owner/tenants/{id}/mfa | refresh cookie / person / owner | section 30: a new session from the HttpOnly refresh cookie (401 `session_ended`), sign out, sign out everywhere, forget trusted browsers, policy `admins\|all\|optional` |
| POST /v1/dev/token | dev only | |
**Subscriptions** (`rcm/subscriptions/access.py`, 2026-10-26): `current_user` calls `enforce`: every route maps to
services (`ROUTES`, shared routes need any one); a tenant with `subscriptions` rows gets only those: active / trial,
read-only GET during `grace_days` after `ends_on` (402 `subscription_read_only`), then 402 `subscription_expired`; 403
`service_not_subscribed` / `subscription_suspended`; a person whose account lists `services` gets only those (403
`service_not_assigned`; hospital admin sets them, seats enforced: 409 `seats_full`). A tenant with NO rows is legacy:
`config_json["products"]` (all when unset), never expires (dev, tests, sandbox). Cached 60 s (`clear_cache`). `/v1/me`
returns products (usable and the person's), `subscriptions`, `platform_owner`. Reminders: `python -m
rcm.subscriptions.notify` daily (d30/d14/d7/d1/grace/expired, once each, `subscription_notices`; SES when
RCM_MAIL_FROM, else logged); EC2 runs it in the `notifier` service.
Errors are always `{"error": {"code", "message", "details"}}`. JSON bodies > 1 MB rejected (multipart uploads and paths
ending /upload are limited by their routes). docs at /docs (not prod). App start seeds the shared regulation sections.

## 13. Web (`web/src`; the site redesign of 2026-10-24: docs/app.md; split 2026-10-26: docs/platform.md)

**Two builds from one project (2026-10-26):** `src/site/` = the marketing site (home, `/services/<slug>`, `/book`; no
sign-in; static, `vite build --mode site` -> `dist/site`), `src/app/` = the platform (sign-in, the workspace at `/`,
services, admin console; `--mode app` -> `dist/app`, also the demo), `src/shared/` = api client, i18n, brand, icons,
hooks, `products.ts`, styles (both builds import `styles.css` + `site.css`). `src/main.tsx` picks the half from
`VITE_TARGET` (`.env.site` / `.env.app`). Links across: `shared/links.ts` (`appHref` / `siteHref`, VITE_APP_URL /
VITE_SITE_URL; empty = same address). One address for both (the demo server since 2026-10-27, the web Dockerfile): the
site at `/`, the platform at `/app/` (`APP_BASE=/app/`, router basename = BASE_URL); on their own domains both stay at `/`.
`make local` runs the API, the platform (:5173) and the site (:5175). Platform first page: `app/pages/WorkspacePage.tsx`
(per subscribed service what waits today and the money; cards load independently). App header `app/components/AppHeader.tsx`
(service switcher); site header `site/components/SiteHeader.tsx`. The text below describes the pages before the split
(paths are now under site/ or app/).

No side panel. One header (`components/site/SiteHeader.tsx`: logo, Services link, upload, language, account / book a
demo; a menu sheet under 900 px) over three frames: the public site (`/` HomePage, the marketing front door; `/login` and
`/admin/login` LoginPage), the signed-in services (lazy chunk `SignedInRoutes.tsx`) and the admin console
(`pages/admin/AdminLayout.tsx`, dark bar + tabs, only for a session from the admin sign-in: `me.console === "admin"`).
Services (`products.ts` SERVICES, `components/site/ServicePage.tsx` header + view tabs): `/recovery` (the denied
lines, TriagePanel; +`/queue` the claims queue, RecoverPanel; +`/cases`),
`/prior-auth` (+`/worklist[/:id]`, `/live`, and `/batches/:id`), `/claims`, `/documentation` (+`/codes`), `/insights`;
since 2026-11-02 each service takes its own file in its own intake (section 30); `/upload?type=` and other old paths
redirect. Public pages: `/services/<slug>` introduces a service to a visitor (header menu, home cards and footer lead
there when signed out; `products.serviceLink`), `/book` books the meeting + demo (settings from `/v1/site`,
`useSiteSettings`). The logo's Latin "ia" flips to "AI" on load and hover. **Since 2026-11-03 the site names Saudi
Arabia and NPHIES** (the user reversed the 2026-10-24 "no country" rule for the campaign); standards chips NPHIES ·
HL7 FHIR R4, ICD-10-AM, SBS V3, Excel / CSV. **Home page since 2026-11-03 (the campaign, section 31):** Recovery
first; since the same evening (the owner: "show the other services better") the hero carries the category line
"An AI platform for the healthcare revenue cycle" above the promise and a moving tour of the five services drawn in
HTML (`site/components/HeroTour.tsx`: Recovery first and longest, tabs to jump, pauses under the pointer / off screen,
stands still with reduced motion; synthetic, says so) instead of a screenshot; sections hero, #problem, #how, #paper,
#solutions (the whole platform: Recover with Recovery as the core card + Insights, Prevent with the three others; the
header's first link "Services"), #who (three segments), #start, #trust, #faq, closing band; `Cycle.tsx` is gone. The way in everywhere is the free Denial X-ray (`book.cta` "احصل على
أشعة الرفض مجانًا", `/book`, the session's length from the booking service). WhatsApp (`RCM_SITE_WHATSAPP` via `/v1/site`): a corner button on every page + beside the calls to
action (`site/components/WhatsApp.tsx`). Page views: `site/visits.ts` beacon -> `rcm.booking.visits`. Share previews:
`public/og-image.png` + Open Graph tags written by a Vite plugin (`vite.config.ts`, absolute with `VITE_SITE_URL`,
which `make demo-deploy` passes). Service pages: the solution they belong to (a pill + crumb), hero, bento grid of 4
features (`svc.<id>.f1-4`), without/with Teriaq (`svc.<id>.b1-3`), the diagnosis session + WhatsApp, other services
in the solutions' order. `useReveal` also watches sections added later (MutationObserver). The header links to
#how, #who, #start and #faq. Owner console (2026-10-27, docs/admin.md): `/owner` (hospitals), `/owner/hospitals/:id`
(subscription | branches | admins | model | support | activity), `/owner/demos`, `/owner/activity`; the old
`/admin/tenants` and `/admin/demos` redirect there. Admin: `/admin`, `/admin/security` (branches, network, support
access), `/admin/activity`, `/admin/users` (accounts with email + services + branches, two-step state, invitations, API keys),
`/account` | `/admin/account` | `/owner/account` (two-step sign-in), `/sso` (the hospital sign-in's return),
`/owner/pricing` (price book + quote), `/admin/subscription` (what was bought, branches covered, four eyes); a branch
admin (`auth.isManager`) gets accounts, branches and activity only; buttons follow `shared/roles.ts`; the
header's branch switcher (`app/components/Branch.tsx`, `shared/api/branchState.ts`), `/admin/payers`, `/admin/rules`, `/admin/names`
(+ saved mappings), `/admin/samples`, `/admin/model`. Auth (`auth.tsx`): sign-in / demo -> JWT in localStorage
`rcm.session` with expiry; a 401 on a signed-in call signs out (`setUnauthorizedHandler`). Design system: tokens in
`styles.css` `:root` (teal action, gold = money won back and the flagship, night tones for brand surfaces, dark scheme),
the site and vignettes in `site.css`; mark in `brand/Logo.tsx` + `public/favicon.svg`; Readex Pro (headings) + IBM Plex
Sans Arabic (text), self-hosted. Logical properties only. API calls in `api/client.ts` (+ outcomes, claims, codes,
live, worklist, rules, kb), types mirror the server.
i18n: `i18n/en.ts` defines the keys, `ar.ts` must have exactly the same keys (a test checks); `useT()`,
`enumLabel`, Arabic interpolations wrapped in FSI/PDI; numbers use Latin digits (`i18n/format.ts`); names inside Arabic
text go in `<bdi>`. Server errors are re-worded in Arabic via `API_CODE_KEYS` / `serverMessage` (keep in sync when
server messages change). Language stored in localStorage `rcm.lang`. Visual QA: headless Chrome screenshots at 1440 and
390 px, both languages, light and dark, plus a sideways-overflow sweep of every page (scripts lived in the session
scratchpad: shot.py, plan_site.py).

## 14. Configuration (env `RCM_*`, `.env` supported; `config/settings.py`)

env dev|test|prod (prod rejects default jwt/hash secrets, hides docs), database_url, registry_dir, rules_dir, data_dir,
jwt_secret, hash_secret, cors_origins, batch_mode inline|queue, worker_poll_seconds, worker_stale_minutes,
outlier_cut_boost, gemini_api_key (empty = no LLM), llm_model (gemini-2.5-flash), llm_judge, translate_names,
translate_budget_seconds, advice_per_minute, history_path (labelled history for rule measurement; tests set None so they
never measure on the real export), data_key (Fernet key(s) for claims clinical text; required to load claims in prod),
llm_provider local_qwen|anthropic|gemini|none (LLM_PROVIDER), llm_gguf_path, local_llm_base_url (LOCAL_LLM_BASE_URL),
llm_n_ctx/n_gpu_layers/threads, whisper_model/device/compute_type, icd_catalog_path, s3_bucket (AWS_S3_BUCKET),
s3_prefix, s3_kms_key_id, aws_region (AWS_REGION), dictation_per_minute, database_url also as DATABASE_URL,
recovery_llm auto (= llm_provider)|local_qwen|anthropic|gemini|none, anthropic_api_key, recovery_reader_model (claude-haiku-5-5),
recovery_writer_model (claude-opus-5-5), api_key_per_minute (600), member_history_days (120; 0 = keep none),
session_minutes (720), bootstrap_admin_username/password/tenant (first admin at start; password from the environment
only), demo_tenant (empty = no demo keys), demo_invite_days (7), site_linkedin_url, site_whatsapp (the site's WhatsApp
number; empty = no button), contact_email, booking_fee_usd (0/unset = free; the demo server is 0 since 2026-10-27), booking_timezone/hours/slot_minutes (30: the diagnosis session)/days_ahead/min_notice_hours/hold_minutes/database_url,
google_client_id/secret/refresh_token/calendar_id, paypal_client_id/secret/env (docs/booking.md), platform_tenant (owner console),
owner_email, mail_from (SES sender), app_url (also the hospital sign-in's redirect origin: set it on every server),
mfa_required (REQUIRE_MFA / RCM_MFA_REQUIRED; unset = on only with env prod), refresh_days (30), trusted_device_days (30),
mfa_issuer, dictation_async (202 + background work, for
CPU servers). No LLM key is configured on this machine (checked by presence, never printed). Declared but unused: llm_enabled, llm_base_url, advise_timeout_ms,
alert_webhook_url, redis_url.

## 15. Invariants — do not break

- One normalizer (`clean_claims`) for every path; new entry points convert to CanonicalRequest / raw layout.
- No leaky column as a feature or rule field. Thresholds/calibration never touch valid. Tuning never touches valid.
- Prediction does not persist raw clinical inputs: its DB stores hashes/flags/probabilities and its batch outputs
  omit raw patient fields. Recovery and Documentation store necessary clinical content through the existing encrypted
  columns and protected file storage. Do not log PHI, credentials or secret link URLs; operational access logs use
  route templates (log exception type names, not messages containing data). Review proxy logs separately.
- ICD-10-AM codes are only ever suggestions a doctor ticks (dictation; the user changed the old "never suggest ICD"
  rule on 2026-10-23); nothing is used unapproved. Every model output passes a verifier (agent `verify.py`, advice
  verifier, `dictation/form.verify_form`: no stock sentences, no unsaid numbers) and has a template / empty fallback.
- Similar-name suggestions are never auto-applied; only aliases and formatting-only matches are.
- Unseen payer/service => not assessed (no probability shown). Hard rules need measured precision >= 0.98 / support >= 200.
- Every user-facing string exists in EN and AR (backend strings_en/ar same names; web en/ar same keys; outcomes/words.py).
- Feature spec change => pipeline signature changes => retrain before serving.
- Recovery agent: every statement sent is an assertion backed by evidence ids its tools returned (verify.py); edited
  letters are re-checked; a person approves every package; release gate = zero invented statements and more money than
  the version replaced. Every agent note and task has an Arabic twin (`note_ar`, `text_ar`).
- Claims clinical text (diagnoses, document sections) is encrypted at rest; prod refuses claim uploads without RCM_DATA_KEY.
  Patient ids become per-tenant HMACs; a JSON claim check stores nothing. The member history keeps only (HMAC member,
  service, date, HMAC request) per tenant for member_history_days. Batch uploads are deleted after processing;
  batch files go through `batch/storage.py` (read_file / write_file), never plain `open`, so the key applies.
- Synthetic and real data never mix: a sandbox tenant refuses uploads, a tenant with uploads refuses a world.

## 16. Code conventions

Python 3.11+ syntax, `from __future__ import annotations`, module docstring explaining the "why", pure functions over
DataFrames, constants UPPER_CASE at the top, dataclasses for value objects, ruff rules E,F,I,B,UP,SIM. Comments are plain
sentences about intent and edge cases. Tests: pytest, synthetic data from `tests/synth.py`, frames from
`tests/helpers.make_frame`, session fixtures `registry_with_models` / `predictor` (tests/conftest.py), API tests via
`tests/api/conftest.py` (client, token(role, tenant)). Web: function components, hooks, no state library, CSS in styles.css.

## 17. Current state & known issues (as of 2026-10-23)

- Git: 2 commits ("Initial commit", "initial backup"); everything since is uncommitted (advice, localize, outcomes, world,
  recovery_agent, claims, migrations 0004-0009, new web pages). Backup via `make backup REMOTE=...` (private repo).
  Commit only when the user asks.
- Python test suite all green on 2026-10-23 (section 18); web 112 vitest tests, tsc and build clean.
- 2026-10-23 claims workbench checked in headless Chrome against the sandbox (EN + AR): queue paging, drawer, letters,
  check report, uploads. Found and fixed: the queue capped at 1,000 claims (now server paging with totals); a 1px
  overflow scrollbar on the shared `.tabs` in Arabic; claims open in the drawer closed when a change moved them to
  another page. `pandas 3` string columns keep NaN under `.where(notna, None)`: convert with `.astype(object)` first.
- Open with the user: AD-DUP-SERVICE-IN-REQUEST and AD-MISSING-FIELD as info rules?; meaning of
  SubRequestFollowupFrequency; real contracts and denied claims with appeal outcomes; PA request timestamps (deemed
  approval, art. 90-6); an LLM API key (RCM_ANTHROPIC_API_KEY or RCM_GEMINI_API_KEY) to measure the hybrid agent.
- FIXED 2026-10-22: `internal_payer_stats` counted `"approved"` instead of `OUTCOME_APPROVED` ("approved_full"), so every
  internal payer had approval_rate 0 and all its lines turned yellow. Code + test fixed; the production profiles
  (full 20261022-034718, no_clinical 20261022-040026) were patched in place from claims_clean.parquet (originals kept as
  `reference_profile.json.bak`). Now CHARITY 96.8%, DIRECT 93.2%, EXPENSE 94.9% -> green; RED CRESCENT 84.7% -> yellow (< 0.90 by design).
- FIXED 2026-10-22: rule SE-NO-CLINICAL-DOCUMENTATION compared `service_category` to "Investigations" but the cleaner
  upper-cases it; now `INVESTIGATIONS`, with a test. Lesson: rule values must match the CLEANED frame (upper-case text).
  Once fixed it fired on 12.4% of valid lines at precision 0.34 (lift 1.34). The production model already alerts 20% of
  them (precision 0.79); the other 31,757 are cut only 23% of the time (base 25.5%). As soft it would take the alert share
  15.4% -> 25.3% and alert precision 74% -> 54%. Its cut lines are mostly MN-1-1 (70% of codes), not SE. Strong only for
  TAWUNIYA (valid precision 0.59) and IM/endocrinology/family medicine; ~0 for MOH/GOSI. Decision with the user:
  **disabled** until its conditions are reviewed; SE-1-3 is now kind "model" in code_coverage.py. Analysis scripts were
  in the session scratchpad (se_rule.py, se_overlap.py), not in the repo. docs/reports/rule_mining.md is stale (re-run `make mine-rules`).
- Lesson for any new rule: measure precision on valid AND overlap with model alerts; a rule that only re-flags what the
  model already alerts adds noise. Phase 1 (2026-10-23) made this the built-in measurement (`rcm/rules/measure.py`).
- FIXED 2026-10-23: `info` rules turned lines yellow (composer counted every fired rule; ACTION_INFO was never used), so
  AD-ICD-FORMAT-INVALID (lift 0.71) and AD-REPEAT-SAME-DAY put false alerts on lines. Info rules also named the reason
  family and added an unrelated family next step. All fixed, with tests.
- FIXED 2026-10-23: `score_frame` dropped `internal_account` / `internal_approval_rate`, so in batch reports hospital
  internal accounts were listed as unmapped names and their explanation missed the internal-account text.
- Phase 1 done 2026-10-23: rules engine v2 (per tenant, versions, lifecycle, audit, scope, test on history, what-if).
  No UI yet (phase 5); the API is complete.
- Real measurement 2026-10-23 (valid, 319,483 lines; history build 124 s once, then ~0.1 s per rule; peak RSS 3.1 GB):
  model alone flags 15.4%. Info bug impact: with info rules counted 20.2% flagged at precision 0.587; fixed 16.0% at 0.713.
  AD-DUP-SERVICE-IN-REQUEST (soft, lift 2.06) adds 1,421 lines at precision 0.219 (< base 0.255: the model already uses
  the duplicate feature) -> verdict note_only; AD-MISSING-FIELD adds 320 at 0.178 -> note_only. Both still active as
  soft pending the user's decision. CV-REPEAT-14D (paused) would add 8,044 at 0.131. Never fire on SGH data:
  BE-INVALID-QUANTITY, BE-INVALID-AMOUNT, AD-DATE-INCONSISTENT, MN-PALLIATIVE-CARE.
- Memory: building the history in the API process peaks ~3 GB on the SGH export. Consider moving measurement to the
  worker if the API host is small.
- MN-PALLIATIVE-CARE fired on 0 of 1.8M lines (Z51.5 never present); file checks fire ~0 on exported (post-NPHIES) data.
- README docker UI port (8080) is stale; compose maps web to 8082 and api to 8001.
- `Feedback` table and `SHADOW_MESSAGE` string are unused.
- FIXED 2026-10-23: the 1 MB body cap exempted only paths ending in /upload, so a real Excel/CSV over 1 MB sent to
  POST /v1/batches or /v1/mapping/check got 413 before reaching the route (which allows 50 MB). Multipart is now exempt
  (test in tests/api/test_kb_routes.py).
- mypy: clean on all of `src` since 2026-11-03 (the 21 old errors in explain_model, metrics, thresholds, words,
  notes, name_mapping, worklist, service, link, admin_routes, worker, app were typing only; fixed without behaviour
  change). Keep it so: `mypy src` must stay at zero.

## 18. Test run log

- 2026-10-22: `.venv/bin/python -m pytest tests -q -x` -> all ~719 tests passed (exit 0), on the uncommitted working tree.
  Only warnings: starlette TestClient/httpx deprecation, sklearn TruncatedSVD divide-by-zero on tiny text data.
  Note: `-q` in addopts plus `-q` on the CLI hides the "N passed" line; use `pytest tests -o addopts=""` to see counts.
- 2026-10-22 after the two bug fixes: ruff clean, `792 passed, 5 warnings in 241s` (~4 min for the whole suite).
- 2026-10-23 after phase 1 (rules engine v2): ruff clean, `820 passed, 5 warnings in 255s` (28 new tests in
  tests/unit/rules/test_engine_v2.py, test_store.py, test_measure.py, tests/api/test_rule_routes.py).
- 2026-10-23 after step A (claims world + knowledge base): ruff clean, `852 passed, 5 warnings in 274s` (32 new tests in
  tests/unit/world/test_world.py, test_kb.py, tests/api/test_kb_routes.py).

- 2026-10-23 after phases 4-6 and Insights: 985 passed + 1 adapter layout test updated (passes), ~6 min; ruff clean on
  everything except the user's two new dictation files; web 125 vitest tests, tsc and build clean.
- 2026-10-24 after the redesign (accounts, sign-in, async dictation, recovery product): `1026 passed` (~7 min) plus the
  new decoding test; ruff clean on changed files; web 140 vitest tests (new: site.test.tsx), tsc and build clean.

- 2026-10-27 after the site's own booking (rcm.booking: Google Calendar + PayPal, Confirm only once paid), Arabic as the
  default language and the demo-key link to the demo server (VITE_DEMO_URL): ruff and mypy (booking) clean,
  `1074 passed in 428s`; web 158 vitest tests, tsc and both builds clean; checked in headless Chrome (AR/EN, 1440/390,
  dark) against a fake booking service.

- 2026-10-27 hosting (owner): the landing page + its booking + the demo platform (/app/) run on the always-on demo
  server (docker/demo: nginx.conf, booking container, `make demo-deploy`, `make demo-booking-keys`); the dev server is
  the subscribers' platform only (docker/ec2/nginx.conf, `/` -> /app/, `absolute_redirect off` because Funnel ends
  HTTPS in front of nginx). Links: Makefile `SITE_LINK` / `APP_LINK`.

- 2026-10-27 later: site `/privacy` + `/terms` (LegalPage, legalText.ts, both languages; Google's consent screen links
  them), `/signin` (checks the platform answers before leaving the site), PayPal `commit=false` + `/v1/booking/{id}/approved`
  safety net, COMPLIANCE_VIOLATION = decline + owner mail; web 165 vitest tests; booking 27 Python tests.

- 2026-10-27 Paymob card payment (rcm/booking/paymob.py: intention, eg.checkout page, HMAC SHA-512 over Paymob's 20
  fields checked against the docs' own string; notify + signed return; /book/return/:id): `1086 passed in 384s`, web
  168 vitest tests; deployed to the demo server (card hidden until RCM_PAYMOB_* + RCM_PAYMOB_AMOUNT are sent).

- 2026-10-27 after administration phase 1 (docs/admin.md: owner console, branches + network ranges, invitations,
  support sessions, audit, history uploads): ruff clean, mypy clean on rcm/admin + admin_routes, `1092 passed in
  405s`; web 181 vitest tests (new: admin.test.tsx), tsc and both builds clean; checked in headless Chrome against a
  QA API (58 pages: AR/EN, 1440/390, light/dark, no sideways overflow, no console errors).

- 2026-10-27 after phases 2-3 (two-step sign-in, the hospital's own sign-in, each branch's data): ruff clean, mypy
  clean on the new modules, `1115 passed in 434s`; web 198 vitest tests (new: mfa, sso, branch), tsc and both builds
  clean; headless Chrome against a QA API (56 screens, no overflow, no console errors). Found in QA: segno's
  `svg_inline` has no xmlns, so an <img> showed nothing (now `svg_data_uri`); the support verdict cache kept a
  session number's old answer across databases (cleared when a session opens).

- 2026-10-27 after the access model (docs/access_model.md: price book + quotes, organization kinds, subscriptions by
  branch, branch admins, roles per service, four eyes): ruff clean, `1127 passed in 537s`; web 205 vitest tests (new:
  access.test.tsx), tsc and both builds clean; headless Chrome QA (40 screens + re-shots, no overflow, no console
  errors). Found in QA: the web's admin guard let `admin` only (a branch admin bounced to sign-in), fractional smart
  prices, "1 branches", a quote whose year was not 12 x its rounded month (lines now rounded before adding).

- 2026-10-27 landing page on the PM's and marketer's review (two solutions, the cycle picture, fitted-to-you, how we
  start, the free 30-minute diagnosis session with no person named, WhatsApp via RCM_SITE_WHATSAPP, cookie-less page
  views in rcm.booking.visits, Open Graph image): ruff clean, `1128 passed in 499s`; web 207 vitest tests, tsc and both
  builds clean; headless Chrome QA of home, three service pages and booking (AR/EN, 1440/390, light/dark, no sideways
  overflow, no console errors).

- 2026-10-28 after the service-review work (section 28: review fixes, NPHIES action sheet and importer, Denial X-ray,
  payer memory, offers): ruff clean, mypy clean on the new modules, `1178 passed in 445s`; web 216 vitest tests, tsc and
  both builds clean. Found by the full run: two test files named `test_nphies.py` (adapters, explain) broke collection;
  the importer's is now `test_nphies_messages.py`. No headless-Chrome pass this time (only the X-ray page was shot).

- 2026-11-03 audit before deploying section 30: mypy zero on all of src (21 fixed), the all-routes sweep test (no
  500), the migrations on SQLite and Postgres, the 42-page browser sweep (see section 30); results below.
- 2026-11-02 after section 30 (sessions, per-service intake, hardening): ruff clean, mypy clean on the changed modules,
  `1230 passed, 2 skipped in 545s` (new: tests/api/test_auth_sessions.py, tests/unit/data/test_hardening.py, a
  cross-tenant test in tests/api/test_recovery_routes.py); web 225 vitest tests, tsc and both builds clean; headless
  Chrome QA of the workspace and the five services (AR/EN, 1440/390, light/dark): no sideways overflow, no console
  errors. Found by tests and QA: a trusted-browser cookie of one account opened another (now checked); `.worklist-head`
  already belonged to the prior-auth list (renamed `tri-work-head`); the platform rules lost to site.css (now its last
  block); white text on the dark scheme's bright teal (now `--accent-ink`); the workspace's pale red figure on white.
- 2026-10-29 after the two-stage intake (section 29): ruff clean, mypy clean on recovery_agent + recovery_routes,
  `1204 passed in 520s` (new: tests/unit/recovery_agent/test_two_stage.py, two-stage tests in
  tests/api/test_recovery_routes.py); web 221 vitest tests (new: triage.test.tsx), tsc and both builds clean; headless
  Chrome QA of /recovery, the line drawer, a paper on file and a pasted note (AR/EN, 1440/390, light/dark): no sideways
  overflow, no console errors. Found in QA: the reason code wrapped ("BE-1-" / "4"), the payer's note split into
  columns, the examination quote took a history sentence that mentions "swelling" (an "O/E" sentence is now preferred),
  Latin service names jumbled inside Arabic sentences (now isolated with FSI/PDI, `router.iso`).

## 19. Claims world and knowledge base (step A of the recovery plan; full doc docs/claims_world.md)

- User decisions 2026-10-23: REAL payer names in the world; the admin uploads real contracts / prices / settings /
  regulations; with nothing uploaded the agent decides and negotiates with what is available; external LLM API now
  (send everything, no patient data exists), local model later; a person approves every submission; agent first.
- Synthetic rows live only in a sandbox tenant (`origin=synthetic`, contracts `SYN-...` with a "not the real contract"
  clause 1.1). `kb.write_world` refuses a tenant with uploads; uploads refuse a sandbox tenant (409 `sandbox_tenant`).
- World build: real encounters of the 8 largest commercial payers (NCCI merged into TAWUNIYA by the cleaner) -> contracts from
  real median prices + drawn terms + a price amendment on 2025-07-01 -> 22 mechanisms (defects caught with p 0.92, payer
  errors always) + MN from the real payer x service rate -> one case per claim with a cut item. Answer key per issue:
  mechanism, route, recoverable, needs / false assertions (`mechanisms.ASSERTIONS`), evidence_sets (any one wins,
  `on_file` = readable by the tenant), basis, deadline. Document facts and the answer key never reach the DB.
- `checks.check_world` must return [] (it does, and tests prove it catches a wrong label and a dangling id).
- First world `v1-s7-n6000-de6b82` (written to tenant `sandbox` of ./rcm.db): 6,000 claims, 1,623 cases (979 dev / 490
  test / 154 sealed), 2,348 issues, MN 29% of issues, SAR 1.02 M at stake / 0.53 M recoverable; TAWUNIYA and MEDGULF have
  no contract on file (tests the "decide with what is available" path). Report: docs/reports/world_validation.md.
- Lessons from building it: real complaint lines can be junk ("1-1-25") or already argue for the service, so they are
  filtered and replaced when a case must have no justification; companions (the earlier claim of a duplicate or
  follow-up) must fall inside the contract; the answer key must use the claim's own approval (`approval_ref`), not any
  approval of the member; templates must fit the encounter (acute wording in emergencies, tests that match the service).
- Current worlds (2026-10-23, after the NCCI merge): standard `v1-s7-n6000-fc569d` (5,996 claims, 1,638 cases: 1,007 dev /
  478 test / 153 sealed; in tenant `sandbox` of ./rcm.db) and hard `v1-s7-n6000-fc569d-hard` (1,556 cases). Hard mode
  (`WorldConfig.shorthand_share`, `pa_visible_share`) is guarded so the default world is unchanged for a seed.

## 20. The claim-recovery agent (steps B-E; full doc docs/recovery_agent.md)

- Deterministic first: Toolbox reads -> playbooks per reason (BE-1-4/5, AD-2-6, BE-1-3, AD-2-5, CV-2-1/AD-2-3, CV-1-4,
  AD-2-4, CV-1-9, SE, MN) -> Finding (action, route, assertions + evidence, corrections, confidence, tasks) -> letters
  (drafting.py, [n] markers) -> verify.py. LLM (HybridAgent) only reads shorthand / free text and polishes letters.
- Negotiation: rounds; escalation resubmission -> contract dispute -> CHI settlement center when confidence >= 0.6 and
  worth it (SAR 20 / 200) or the same payer+reason totals >= SAR 1,000 (bulk); tasks instead of guesses (portal lookup,
  contract upload, clinician addendum, ask the reason under art. 98). Deadline: payer setting -> contract clause -> 15 days.
- CHI Executive Regulation verbatim in the KB as `CHI-EXEC` (90-4, 90-6, 90-7, 90-13, 90-14, 90-15, 94, 97, 98, 103, 109,
  124 ...); `official.FILING_DAYS=30, RESPONSE_DAYS=15, PAYER_REVIEW_DAYS=15, COMPLAINT_DAYS=90`.
- Evaluation (ml/evaluate_agent.py, simulated payer + staff doing 80% of tasks): test split recovered 100.0% (standard)
  / 96.5% (hard); playbook alone 99.8% / 82.1%; appeal-all 2.7% / 3.1%; zero invented statements, zero wasted appeals.
  Upper bounds on synthetic worlds. Report docs/reports/agent_evaluation.md.
- The queue dates every denial (Toolbox.resubmission_windows) and sorts: live deadlines, late payer answers (art.
  90-14), awaited answers, lapsed deadlines.

- 2026-10-27 (service review, docs/service_review.md): `RecoveryService.refine` — the rules make the package at once
  (`PlaybookAgent` in the request), the model-assisted agent (`factory.refiner_factory`, None without a model) refines it
  in BackgroundTasks and replaces it only while it is a draft nobody reviewed; the drawer polls and takes it (or offers it
  when letters were edited). `sheet.action_sheet` adds `Package.sheet`: NPHIES steps per route (new Claim related to the
  original as "prior" with ALL its services, approved ones too, per the IG; a cancel-request first when content changes;
  `insurance.preAuthRef`, `supportingInfo` attachments; Communication answering a CommunicationRequest;
  dispute / settlement / ask-reason outside NPHIES), every value from the package. Letters: `drafting.summary_ar` writes
  Arabic evidence lines, `payer_ar` the glossary name; `_reason` quotes the payer's words when the code was read from
  them (the verifier used to drop those item lines: 32 of 300 claims, now 0). Queue, patterns and packages carry `payer_ar`.

## 21. Claims data, check, model and workbench (steps F-H; full doc docs/claims.md)

- Uploads (claims/ingest.py): ISO dates only, row-numbered errors, nothing half-loaded, replace=true to reload, member_id
  -> HMAC(secret:tenant). Drafts = claims without an answer (checked as of today).
- Check: claims/context.py (mechanism columns via the agent's tools) -> scrubber.py (high/medium/info, NPHIES code, EN/AR
  fix; names the approval to add) -> ClaimsModel heads (P(cut) = 1 - prod(1 - head)) -> notes on what could not be checked.
- Claims model 20261023-042719 on world fc569d: combined test ROC-AUC 0.864 / PR-AUC 0.707 (single model 0.884 / 0.717);
  heads authorization 0.965, billing 0.894, coverage 0.735, administrative 0.925, documentation 0.876, necessity 0.856;
  scrubber high flags precision 0.87, recall 0.32. Synthetic: indicative only until retrained on a client's claims.
- Not built: readiness gate per head (needs client data), underpayment detection (needs patient share), whole-item
  BE-1-5 recovery of the approved quantity (no world variant yet).
- 2026-10-27: the check shows NO risk number while `claims.model.trained_on_real_claims()` is False (every head's
  PROVENANCE is synthetic today): `ClaimsService(show_risk=None)` hides `risk`/`expected_cut`, `model.numbers_shown`
  false, note `risk_hidden`; the rules' problems stay. SE-1-6 names the missing documents (`ItemContext.missing_docs`,
  `glossary.document_name`) in both languages. NPHIES messages in: `POST /v1/claims/upload?kind=nphies`
  (`rcm.adapters.nphies`, tested on the IG's CC0 examples in tests/data/nphies; our 71 reason codes equal the official
  CodeSystem); answers become claim decisions (new round when different, never twice), info requests land on held items.

## 22. Standard codes: SBS V3 (roadmap phase 2; full doc docs/codes.md)

- Catalogue `src/rcm/codes/data/sbs_v3.json.gz` built by `python ml/build_sbs.py` from CHI's official Tabular List PDF
  (needs pdftotext; the PDF goes to data/reference/, git-ignored): 9,937 active codes (appendix list = official count),
  descriptions, synonyms/inclusions (never exclusions), block titles, chapters from page headers; 48 `partial`.
  `codes.sbs.catalog().validate(code, on)` -> active | not_active (+ stem suggestions) | bad_format | not_checked (< 2026).
- Matcher `codes/matcher.py` (`default_matcher()` cached per process, ~2 s to build): BM25 + both-side abbreviations
  (`PHRASES`), name-only synonyms at half weight (`QUERY_PHRASES`, also short ambiguous ones: na/k/cl/ca/mg/ag/ab),
  penalties for specimen / setting / panel / modality / negation / Unlisted, views counted, `rerank()` (LLM, candidates
  only). Labelled sets tests/data/sbs_{gold,holdout,test,final}.csv; report docs/reports/sbs_mapping.md: untouched final
  top-1 71.7% (69.8% before the 2026-10-27 ECG fix, which came from the dictation review, not from `final`: one of its
  names was "12 LEADS E.C.G."), top-5 90.6%; "high" right 21/22. Do not tune on `final` (it is the honest number).
  2026-10-27: "12/15/18 lead" and "lead" beside an ECG are electrodes (QUERY_PHRASES, ECG_LEADS); a candidate reached only
  through inclusion terms (`Candidate.by_inclusion_only`, e.g. "Resting ECG" under the stress test) is never "high".
- Review queue table `code_mappings` (+ `claim_items.sbs_code`, alembic 0010): suggest never overwrites confirmed /
  rejected; confirm accepts only active V3 codes. API `/v1/codes/...` (section 12 list); UI tab "Service codes" in /claims.
- Claim check: problems `NPHIES-VALIDATION` (retired / malformed, high) and `CODING` (name contradicts code, medium);
  note `sbs_unknown`. Drugs: SFDA/GTIN not done (no public downloadable list).

## 23. Teriaq Live: API keys, latency, console (phase 4; full doc docs/live_api.md)

- Keys `tq_live_...` made by an admin (`/v1/admin/api-keys`), shown once, stored as an HMAC; header `X-API-Key`. A key
  may call only `security.MACHINE_PATHS` (/v1/score, /v1/claims/check, /v1/codes/sbs..., /v1/me), else 403
  `api_key_scope`; role viewer|operator only. Lookups cached 60 s (`clear_key_cache` on revoke). Key principals have
  user_id `key:<prefix>` (first 12 characters) and use `app.state.key_limiter`. Every response has `X-Response-Time-Ms`.
- `/v1/score` latency (production models): 1 line p50 247 ms (was 1,108), 20 lines 412 ms, 100 lines 512 ms. Gains came
  from dict lookups in target encoding, cached frozensets + `is_in`, one LightGBM matrix shared by the bagged boosters,
  building the feature frame from a dict, a one-request fast path for repeat features, and numpy-prefiltered memoized
  "did you mean" suggestions (`ReferenceProfile.suggest`, identical to difflib). Each was verified to give identical
  output. Left alone: `clean_claims` (~68 ms for one line, no single hotspot).
- Per-tenant models are BUILT (2026-10-26, docs/platform.md step 5): `production@<tenant>` aliases served by
  `ScoringService.models_for` (context variable per call, LRU of `RCM_TENANT_MODELS_MAX` sets, ~620 MB each),
  `ml/train_tenant.py` + `rcm/models/tenant_models.py` (gate, promote, rollback), owner console model line.
- Benchmark scripts lived in the session scratchpad (bench_score.py, steps.py), not in the repo.

## 24. Phase 5: the app on the brand (docs/app.md)

- Products per tenant: `tenants.config_json["products"]` (prior_auth, claims, insights; all when unset) via `/v1/me`.
- Correction list: `rcm/batch/worklist.py` groups the lines file by request; issues from soft/hard rules (+ the
  PA-not-required info rule), the outlier check (new `outlier` column of the lines file) and the model (first actionable
  factor, else the family); each carries its source and measured precision. Marks in `worklist_marks` (reason codes
  only). Risk high = red or p_cut >= 0.5, mid = flagged, skip = does not need approval.
- Rules studio and payers pages are the UI of the phase 1 rules API and the kb payer settings.
- Checked in headless Chrome (EN + AR) against the dev API on port 8010.

## 25. Phase 6: cross-request repeats (docs/rules_engine.md, "Cross-request rules")

- `rcm/db/member_history.py` MemberHistory: `apply(clean, raw, tenant)` (in `ScoringService.prepare` when a tenant is
  given) merges the tenant's stored events into the rep_* fields via `member_key.merge_history`; `record` (after
  scoring, `ScoringService.remember`) writes (HMAC member, service, date, HMAC request) and prunes past the retention.
  Errors in either are logged by type and never stop scoring. The app and the worker build it (`member_history(settings,
  sessions)`); a service passed in by the caller (tests) has none unless set.
- Keys: `build_member_key(clean, raw, secret)` HMACs with `f"{hash_secret}:{tenant}:member"`; without a secret the old
  in-memory sha256 digest is used (training, measurement). API lines accept `patient_id`; `RequestRef` (the caller's
  request_id) is the request identity of an API call, since the adapter numbers requests 1, 2, ... per call.
- FIXED 2026-10-23: the queue worker built its ScoringService without `threshold_source`, so batches run by the worker
  never applied the payers' PA thresholds (AD-PA-NOT-REQUIRED never fired there).

## 26. Insights made interactive (docs/app.md, "Insights")

- `outcomes/intelligence.py`: `apply_filters(..., **segments)` with SEGMENT_FILTERS; a **reason** filter keeps every line
  and counts only that reason's denials (and late approvals via `stale_group`) so rates keep their denominator; `breakdown`
  (groups >= MIN_CELL 20 lines, most money lost first); `denied_lines` (LINE_COLUMNS, never payer_remark); the trend
  ignores the month filters. Web: IntelligencePage keeps the filters in the URL; month bars, reason bars, "where" rows and
  opportunities are buttons that set them; chips remove them.
- A local tenant `insights-check` in ./rcm.db holds a 32,500-line slice of the SGH answers (uploaded 2026-10-23 for the
  visual check; delete the batch or the tenant's rows if not wanted).
- 2026-10-23 the user added a dictation prototype (`services/dictation_coding.py`, `data/saudi_codes_index.py`) and
  the Kaggle notebook; on the user's go-ahead it became the Documentation & coding product (section 27). The
  prototypes are kept unchanged in `Notebooks/reference/`; the two module names now wrap the product code.

## 27. Local AI, dictation & coding, AWS (2026-10-23; docs/local_ai.md, docs/dictation.md, docs/aws.md)

- One model for every language task: `services/llm_engine.py` (in-process llama.cpp GGUF or an OpenAI-compatible
  server), `clients(settings)` picks by `llm_provider` (default local_qwen); the agent factory, the advice layer and
  dictation use it. Weights: `models/qwen2.5_7b_instruct_base_gguf/` (base Qwen2.5-7B-Instruct Q4_K_M, from
  bartowski/Qwen2.5-7B-Instruct-GGUF). The user's QLoRA fine-tune was deleted from the laptop, S3 and EC2 on 2026-10-24
  (worse than the base model, below); it remains only in the user's Hugging Face repo. CPU here: ~10 s per short call,
  ~100 s per dictation.
- The fine-tune's data is mostly stock-sentence targets (docs/local_ai.md); the verifier removes those sentences.
  Measured 2026-10-24 (docs/local_ai.md): on 18 dictations both models score the same after the verifier, but the
  fine-tune needed 21 removals/flags and the base model none; the agent recovers the same with either (98.7%, no
  invented statements). Recommendation: serve the base model or retrain the fine-tune on faithful targets.
- ICD-10-AM: `ml/build_icd10am.py` -> data/reference/icd10am.json.gz (git-ignored; licensed list --from-file, dev seed
  --from-package marked unofficial-seed). `codes/search.py` is the one suggestion shape (code, code_type,
  official_english_description, confidence, score, doctor_approved False).
- Dictation tables (alembic 0014): clinical_dictation_encounters (EncryptedJSON content, member_id = HMAC),
  dictation_samples (measuring set; synthetic only in a sandbox, uploads only in a real tenant).
- Storage: `services/s3_storage.configure(settings)` at API and worker start; S3 when a bucket is set. Batch files go
  through `batch/storage` (write_file / read_file / mirror_file / fetch_file / remove_file), never a plain open, so they
  reach S3 and stay encrypted. `scripts/aws_sync.py` moves models and reference data (allowlist; never raw data).
- Products: recovery, prior_auth, claims, documentation, insights (`/v1/me`, `web/src/products.ts`; a config naming
  `claims` also gets `recovery`).
- Data still needed from a hospital, with where the admin uploads each: docs/data_requests.md.
- 2026-10-24 EC2 dev stack (docs/aws.md, `docker/ec2/`): llama.cpp server with the base Qwen 7B (2.2 tokens/s on
  2 vCPU; a text dictation ~80 s end to end, `RCM_DICTATION_ASYNC=1` so the page waits on a progress card), api (prod,
  SQLite volume, inline batches, faster-whisper int8), nginx; ports on 127.0.0.1, SSH tunnel; instance role
  `teriaq-dev-ec2` (bucket-only). Found and fixed there: named volumes start root-owned unless the image makes the
  folders (Dockerfile.api now does); PyAV 16+ breaks faster-whisper 1.2 (`metadata_errors`): pinned `av<16`, with a
  decoding test.
- FIXED 2026-10-27: every recording failed on the laptop with "the recording could not be transcribed": the whisper
  device `auto` picks the Quadro T2000 but the CUDA 12 libraries (libcublas.so.12) are not installed, and the error
  only comes when the model first runs. `Transcriber` now falls back to the CPU once (and for later calls) when
  `auto` meets missing CUDA libraries; any other error, or an explicit `cuda`, is still raised
  (tests/unit/dictation/test_transcriber_device.py). To use the GPU: install the CUDA 12 cuBLAS + cuDNN 9 libraries.
- FIXED 2026-10-27: on this laptop (NVIDIA Quadro T2000, no CUDA 12 toolkit) `RCM_WHISPER_DEVICE=auto` picked the
  GPU and every recording failed with `libcublas.so.12 is not found` (shown as "could not be transcribed"). The
  Transcriber now falls back to the CPU once (`engine.CUDA_MISSING`, tests/unit/dictation/test_transcriber_device.py).
  For GPU speed: `pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12==9.*"` and put their lib folders on LD_LIBRARY_PATH.
- FIXED 2026-10-24 (web): `useEffect(() => window.scrollTo(0, 0), ...)` returned the Promise newer Chrome gives back from
  scrollTo, and React called it as a clean-up: the whole app crashed on the first page change (dev crashed at once
  under StrictMode). Effects use block bodies; a test stubs scrollTo with a Promise. The headless-Chrome screenshot
  tool now prints console errors and exceptions, which is how it was found.

## 28. After the service review (2026-10-27; docs/service_review.md, docs/decisions.md)

- Demo honesty: `rcm.models.measured.holdout` reads the Auditor model's real hold-out from its registry metrics
  (`valid.policy` precision / recall / alerts per 1000, `valid.cut.n` lines; NaN -> None); in a synthetic tenant
  (`kb.is_sandbox`) the batch summary and Insights drop the back-test on drawn answers (`actual` / `backtest` None) and
  return `measured` instead (web `MeasuredCard`).
- Auditor wording: Arabic factor bullets are "label: عامل يرفع/يخفض احتمال الرفض" (a verb after the label cannot agree
  with masculine and feminine labels); the borderline note no longer suggests changing the amount.
- Names: `localize.glossary.arabic_name` (exact, else without a city prefix and a "clinic / dept / - NU" suffix, the city
  kept: "JEDDAH ER - NU" -> "الطوارئ (جدة)"); 87 hospital department spellings and missing payers added (SGH departments
  without Arabic: 628,666 lines -> 11); `NameLocalizer` uses it before memory and machine translation;
  `document_name(doc_type, lang)` for letters, checks and the action sheet. Web `useNameIn()` shows `payer_ar` in Arabic.
- Dictation: `rcm.dictation.facts` — `with_vitals` adds dictated BP / pulse / temperature / SpO2 / respiratory rate the
  examination lacks (Arabic or Latin digits, sane ranges), so no false "examination" gap; `known_conditions`
  (hypertension, diabetes types, asthma, dyslipidaemia, hypothyroidism, CKD; negation-aware, "عسكري" is not "سكري") as
  `structured["conditions"]`, coded with `source: "history"` and left out of the working-diagnosis gap. Prompt (4) also
  asks the model for known chronic conditions. Web: "From the history:" and a low-confidence warning in the code picker.
- Denial X-ray (`rcm.outcomes.xray`, `ml/denial_xray.py`): Insights' numbers (KPIs with Wilson CI, reasons with owner /
  fixability / action, payer / department / service breakdowns, the payers' first reason codes with the usual way back,
  what-if opportunities, months) on one self-contained printable HTML page, AR/EN, aggregates only (MIN_CELL 20), a
  "synthetic" banner with `--synthetic`. Sample: `python ml/make_demo_export.py --out x.csv` then the command (4 s).
- Payer memory (`rcm.outcomes.memory`): per (payer, service code; else service name) at the organization: lines, denied,
  Wilson interval, the first two codes and their share, months covered; groups >= MIN_CELL; built from the tenant's answer
  files (`store.batch_files` is the cache key, LRU 64 tenants). Added at read time to `/v1/batches/{id}/lines`
  (`payer_memory`) and to every `/v1/score` line (`LineResult.payer_memory`); shown in the line drawer. Organization-wide
  by default (docs/decisions.md).
- Offers in the price book: `pricing.OFFERS` recover / prevent; `PriceBook.offers` extra % per offer (default 0) applied
  after the bundle when a selection is exactly an offer; `quote` returns `offer`, `offer_pct`; `QuoteIn` takes
  `{offer, branches}`; the owner's pricing page edits the two percentages and prices an offer in one click.
- Commits on `teriaq/platform-2026-10`: 3e7ac78 (review fixes, action sheet, X-ray), 1af06ee (NPHIES import), 8b85cef
  (payer memory), 99574ee (offers), then docs. Not pushed.

## 29. The two-stage intake (2026-10-29; docs/recovery_two_stage.md)

- Stage 1 `rcm/recovery_agent/triage.py`: the Investigator's finding per denied item -> bucket ready | document | close
  | review + pathway (re_adjudication, cancel_reissue, information_submission, dispute, settlement, ask_reason,
  fix_resend, none) + owner (where it started) + deadline + the claim's package; numeric NPHIES error codes -> fix and
  resend; AD-1-1..AD-1-4 / SE-1-7 / CV-1-3 -> coder fix + cancel (WI). `TriageService.items` caches per data `revision`
  (~6 s for the sandbox's 2,385 lines, then ~10 ms). `router.request_for`: the payer's words, the code, then for MN the
  service kind (SBS chapter) and visit class (AMB/EMER/IMP) -> ONE paper (`DocRequest`: groups = needed, extras =
  quoted if there). Labels "Upload the X only" / "ارفع X فقط" (`glossary.DOCUMENT_TYPES`).
- Stage 2 `extract.sections_of` (pypdf text layer, docx, txt incl. cp1256; scans refused, 15 MB / 60 pages) ->
  `sufficiency.assess` (negation-aware; MN needs a statement of need naming THIS service with a reason in it or the
  sentence before, like `reader.py`; another service's name is removed first; quotes verbatim; a model's quote kept only
  word for word, never in the API path or a sandbox) -> `cdi_query` or `justification` (4 parts, `unsupported` tokens) +
  `communication` (reasonCode re-adjudication, about Claim; no underscore keys) + `communication_notes`; an approval
  notice -> `correction` (cancel WI + preAuthRef). Measured on world fc569d: precision 1.000, recall 0.840 (263 MN lines).
- Real tenant: the paper's text -> ClaimDocument `DOC-<claim>-U<n>` (encrypted) + RecoveryResolution; the Investigator
  (`_uploaded`, SE and MN) then appeals with the quoted sections as evidence. `Toolbox.resolution`. Sandbox: nothing kept.
- Changed elsewhere: `sheet.py` follows the NPHIES re-submission guide (justified -> Communication re-adjudication, kind
  `re_adjudication`; corrected -> cancel WI + new claim "prior"; information -> Communication basedOn the request);
  `_documents` uses ROUTE_JUSTIFIED unless the payer asked (info_request); letter route titles; `explain.nphies`
  `error_name` / `is_error_code` (100 adjudication-error codes); pyproject adds `pypdf`.
- Web: `/recovery` = TriagePanel (bucket cards, close owners, filters, Excel) + TriageDrawer (the paper, upload / paste /
  on file, the reading); `/recovery/queue` = RecoverPanel; PackageDrawer takes a `DrawerRow`; i18n `tri.*`.
- Test bench `rcm/recovery_agent/evaluation/bench.py` (29 designed lines `SAMPLE-..`, 22 sample papers: PDF / Word /
  text / Arabic / scan, each with the expected answer): `python -m rcm.recovery_agent.evaluation.bench --tenant sandbox
  --write [--report docs/reports/intake_evaluation.md]`; written by the nightly demo reset; `GET /v1/recovery/bench[?run=
  true]`, `/bench/papers/{key}` (synthetic tenant only, 409 `not_synthetic`); web BenchPanel + the drawer's sample papers
  (i18n `bench.*`); CI runs it whole (test_bench.py). 29/29, 22/22. Also in `./rcm.db` tenant sandbox (2026-10-29).
  `--export data/samples/recovery` (2026-11-03) writes the same cases as the files a hospital uploads (1_claims.csv,
  2_approvals.csv, 3_coverage.csv), the papers named `<claim>_<key>` (+ the note on file as a paper: no screen puts
  one on file) and an Arabic README with the expected sort per line, for trying the intake in a real tenant (the
  sandbox refuses uploads); dated from today, so regenerate after the 15-day window; test_bench uploads them.
- Gate details since the bench: `NOT_NEGATION` ("without contrast"), `LOOK_BACK` 2 sentences, labels "Requested for:" are
  not a need, `unsupported` knows the code's official meaning; `extract._reflow` joins PDF lines wrapped mid-sentence.


## Recovery Agent Two-Stage Intake & NPHIES Alignment (2026-10-29 Patch)

Correction 2026-11-02: the commit of this patch (1d382e0) changed only this file. The medication regex with MCG/GM/IU and
the fence stripping became real code on 2026-11-02 (section 30: `advice.llm.json_text` in every client); the triage code
mapping was already there. Recent updates and invariants for Claude to keep in mind when working on `src/rcm/recovery_agent/`:

1. **Two-Stage Conditional Document Intake (`router.py`, `triage.py`, `sufficiency.py`)**:
   - **Stage 1 (Triage & Single-Paper Routing)**: Never ask the user to upload the full clinical record for every denied claim. Lines are sorted into `ready` (argue immediately from existing approvals/contracts/rules or fix coding via Cancel `WI` & Re-issue), `document` (request **one specific paper** via `DocumentRouter` based on payer note + NPHIES code `SE-1-*`/`BE-1-*`/`MN-1-*` + `SBS` service category + encounter class `AMB`/`EMER`/`IMP`), `close` (non-recoverable/duplicate/expired), or `review`.
   - **Stage 2 (Sufficiency Gate & NPHIES Re-adjudication)**: When the requested paper is uploaded (`extract.py`), `sufficiency.py` checks that each criterion group requested by the router is evidenced verbatim in the text (supporting both English and Arabic clinical terms). If insufficient, it generates a bilingual `CDI Query` (`cdi_query`) for the treating physician requesting a dated addendum rather than guessing or hallucinating. If sufficient, it drafts a 4-part bilingual justification (`justification`) and builds an NPHIES `Communication` resource with `reasonCode = "re-adjudication"`.
2. **Regex & NPHIES Code Alignment Fixes Applied**:
   - `router.py`: `MEDICATION_NAME` regex uses `\b\d+(?:\.\d+)?\s?(?:MG|ML|MCG|GM|IU)\b` so dosage strings like `500MG` or `10ML` classify accurately as `medication`.
   - `triage.py`: Official NPHIES code families (`AD-1-*`, `AD-3-*`, `BE-1-3`, `BE-1-6`, `BE-1-7`, `CV-1-*`, `CV-2-1`, `CV-3-*`, `SE-1-*`) are explicitly mapped alongside legacy codes.
   - Model answers: every client (`GeminiClient`, `ClaudeClient`, `LocalLlmClient`) strips a Markdown fence (` ```json `) through `advice.llm.json_text`, and the readers skip answers of the wrong shape.
   - `verify.py`: `PackageVerifier` enforces zero hallucination—every assertion must cite a tool-returned `evidence_id` and every token (date, code, number) in the drafted letter must exist in the case or cited evidence pool.
3. **Deployment to Both AWS EC2 Servers (`Makefile`)**:
   - `make server-deploy`: Builds the web app and deploys backend + frontend to the **Dev / Subscribers EC2 server** (`docker/ec2`).
   - `make demo-deploy`: Builds the landing site + demo app and deploys to the **Demo EC2 server** (`docker/demo`).
   - `make cloud-deploy`: Deploys sequentially to **both** `server` and `demo` EC2 instances (`make server-deploy && make demo-deploy`).

## 30. Sessions, one intake per service, a calm platform, hardening (2026-11-02)

- **Sign-in** (docs/admin.md, "Sessions"; `rcm/api/grants.py`, table `auth_grants`, alembic 0025): `REQUIRE_MFA`
  (alias of `RCM_MFA_REQUIRED`) is on by default only with `RCM_ENV=prod`; `docker/demo` sets 0; the owner may set an
  organization's policy to `optional` (`PUT /v1/owner/tenants/{id}/mfa`). "Trust this browser for N days" on the code
  step (`trusted_device_days`, cookie `tq_dev_<hash>` per account; ends with a new password, a reset second step,
  deactivation or `DELETE /v1/me/trusted-browsers`). Every sign-in sets `tq_refresh` (HttpOnly, SameSite=Lax, path
  `/v1/auth`, Secure in prod; `refresh_days` after last use; rotated on use with 60 s grace, reuse after that revokes;
  checked like a sign-in: active, same password, network, SSO, newly required MFA; role and console as they are now).
  The web client renews once on a 401 (shared by concurrent calls) and retries; on opening the app with an ended
  session it renews first. Demo and support sessions are never renewed. Tokens are random and stored as HMACs.
- **Each service its own workspace** (docs/app.md): the upload centre and the header's upload button are gone;
  `IntakeCard` + `ClaimsFileDrop` + `shared/templates.ts`. Recovery: step 1 the denied claims file (ClaimResponse JSON
  or Excel / CSV, by extension; approvals and coverage optional), step 2 the worklist (four numbers from the data,
  tabs ready / one paper / not recoverable, one action per row; the drawer leads with the one paper or the fix).
  Prior auth, Claim Check and Insights each take their own file on their own page. Header: teal-navy, services as tabs.
- **One restrained system (2026-11-03, the owner: "the colours are not coherent; number boxes look AI-made")**: in
  the platform one accent (teal) and no gold; plain icons, never icon tiles; figures as a ruled row of plain text
  (`.kpis`), never boxes of big numbers; the workspace is a list of the person's services, one sentence each
  ("label: number", grammar-safe for any count), no greeting and no money band; Recovery's figures are one sentence
  (the counts are on its tabs); service headers are title + one plain line (`svc.<id>.work`, no "AI agent") + tabs,
  no breadcrumb, icon or second upload button; empty lists are a sentence and a link, never an illustration; the
  admin and owner homes are lists; the consoles' bar is the same teal-navy. Fixed with it: `app-shell` had landed on
  the consoles' header row (a pale bar with unreadable text). Rules in the last block of site.css.
- **Look**: `.app-shell` (last block of site.css) flattens the platform (no gradients or glows, 12px cards, 1px
  borders, slate page, teal `#0f766e` action, status colours only for status, tabular figures); site unchanged.
- **Hardening**: security headers on every API answer (nosniff, X-Frame-Options DENY, Referrer-Policy, COOP,
  Permissions-Policy, CSP `default-src 'none'` except /docs; HSTS in prod over https) and on nginx's pages (both
  servers); CORS lists methods/headers and allows credentials; SQLite in WAL with a 15 s busy timeout; composite
  indexes (`session.ADDED_INDEXES`: packages, resolutions, claims by payer, batches, audit log, dictations); zipped
  uploads (.xlsx/.docx) refused when they unpack to far more than they weigh (`rcm/data/archive.py`); model answers
  read through `json_text` (fences) and shape-checked; outside text in prompts marked as material, never orders
  (`advice.llm.UNTRUSTED`, `data_block`); medication names with MCG/GM/IU doses; a SyntaxWarning in booking/routes.py.
- **Checked, no change needed**: every id lookup is scoped by the caller's tenant (now with a cross-tenant regression
  test for packages and claims); passwords are scrypt; login, MFA codes and refresh are rate-limited; error answers
  and logs carry exception type names only; no secret in the source or the built bundles.
- **Audit 2026-11-03** (before the first deploy of this): `mypy src` zero errors on 220 files; ruff clean on src,
  tests, ml, scripts; `tests/api/test_route_sweep.py` calls every API route (about 1,950 calls: unknown ids, empty
  bodies, odd query values, five callers from an outsider to the owner) and fails on any 500 or an error outside
  the `{"error": ...}` shape (none found); every `/v1/...` path the web app calls exists on the server; the 25
  migrations are one linear chain, each idempotent, run fresh, on a copy of the dev database (stamped 0003, 6,228
  claims) and on Postgres 17 (up, down to 0024, up), with `create_schema` on top a no-op; nginx -t passes for both
  servers; a headless-Chrome sweep of 42 pages (platform, admin, owner, site) x AR/EN x 1440/390 with every in-page
  tab clicked found no console error, exception, 5xx, blank page or sideways overflow (scripts in the session
  scratchpad: sweep.py, shot.py). Deploys now copy the databases first (`docker/backup_db.sh`, SQLite online backup +
  integrity check, `~/teriaq-backups` on each server, newest 14; `make server-backup | demo-backup | cloud-backup`).
- **Not done** (judged out of scope or needing the owner): a content-security policy for the web pages (PayPal and
  the dictation microphone need a tested list); a batch scrub of all unbilled claims at once (Claim Check still checks
  one claim at a time); per-branch scope for the trusted-browser list.
- **Deployed 2026-11-02 22:20 UTC** to both servers with `make cloud-deploy` (each database copied first to
  `~/teriaq-backups`; checked after: services up with no restart or OOM, healthz/readyz 200, `auth_grants` and the
  indexes present, WAL on, the public links 200, the refresh cookie Secure + HttpOnly, HSTS over https). The SSH rule
  of `teriaq-dev-ssh` now allows the owner's address of that day (it changes with the home connection).


## 31. Marketing: the campaign and the specialised home page (2026-11-03; marketing/)

- **Decisions (the user, 2026-11-03; docs/decisions.md):** three segments only: private hospitals and medical
  complexes, revenue-cycle (RCM) operating companies, small clinics / polyclinics (not TPAs: they work for the
  payers). Name Saudi Arabia and NPHIES. Recovery first, the other services stay but smaller. Offer: the free Denial
  X-ray, then a subscription at a launch price for the first 3 months (no price in posts). **2026-11-03 later:** the first
  contract is preceded by a validation month on the customer's own data (DPA first, no integration, deleted if they do
  not subscribe); the home page's #start has 4 steps (`home.start.3` = that month) and FAQ 3-5 say it. Real data only
  with that first customer (Kingdom hosting before it).
- **Documents:** `marketing/01_research.md` (problem, market, competitors, with sources), `marketing/02_strategy.md`
  (the promise, the three segments, the offer, what we cannot say, funnel and targets, the 12-post calendar, the home
  page changes), `marketing/campaign/README.md` (calendar, how to post, before the first post, the X-ray steps,
  regeneration), `marketing/campaign/00_outreach.md` (LinkedIn messages per segment, AR + EN, objection replies).
- **Assets are generated, never hand-made** (`marketing/_build/`, needs the dev API on :8010 and the platform on
  :5174 against the sandbox): `posts.py` is the single source of the 12 posts' text, comments, slides and video
  captions; `render.py` writes `campaign/pXX-*/post.md` + `image.png` or `slide-XX.png` + `carousel.pdf` (Chrome
  printToPDF) + the videos' title/end cards; `capture.py` shoots the platform (for the posts; the site's
  hero is drawn in code since 2026-11-03) and a synthetic X-ray; `record.py` records P04 / P07 / P11 (Chrome
  screencast at 1160 px, real CDP clicks, a drawn pointer, captions in the page, ffmpeg from `imageio-ffmpeg`;
  frames keep their exact durations or the timeline stretches past the end card). `cdp.Browser` reads the socket in a
  background task so events (screencast frames, the file chooser) are answered while a script waits.
- **Rules every asset follows:** synthetic data only (sandbox; bench lines SAMPLE-07 / -09 / -14); the regulatory
  answer window is **15 days** (art. 90-13), 30 days is the filing window; never claim in-Kingdom hosting, CHI or
  NPHIES certification, white label, customer results or the SGH data. **The Denial X-ray (`ml/denial_xray.py`) is
  an aggregate report from an Excel / CSV in the answers layout** (the Insights template, no patient fields): how much,
  why, where it starts, each payer's codes with the usual way back. It has NO line list and NO "recoverable before the
  deadline"; those come from the platform's triage after subscribing. Copy was corrected to say so (site, P02, P05,
  P10, strategy).
- **Links:** `posts.SITE` = the demo server today (`/book?utm_source=linkedin-pXX`, DMs `linkedin-dm`); change it
  when the domain exists and run `render.py`. Visits per source: `python -m rcm.booking.visits` on the demo server.
- **Deployed 2026-11-03 08:00 UTC to the demo server** (`make demo-deploy`, from the uncommitted working tree; databases
  copied first to `~/teriaq-backups`; checked after: the new home page and its Open Graph text on the public link, the
  hero shots 200, healthz/readyz 200, no restart or OOM). The demo's `/app/` carries the restrained design (f0f2503);
  the dev server (subscribers' platform) got it at 08:07 UTC (`make server-deploy`, web only: no backend change since
  8fd0825; database copied first; same checks). Not committed yet: the home page and `marketing/`.
- Seen while recording: in the justification text an Arabic sentence wraps a Latin file name at its hyphen
  ("operative-" / "report.pdf"); harmless, but the name could be isolated like `router.iso` does for service names.

## 32. Denial Recovery redesign, sprint 1 (2026-11-03; docs/recovery_change_plan.md "Build log")

- **Never cancel a claim with a paid item** (`CaseView.paid_items`, `Investigator._no_cancel`, the verifier's hard block,
  `sheet.py` "Do not cancel"): the NPHIES guide answers a partial approval by a Communication per item; a cancel reverses
  paid items (IG cancel use case). Corrections are the action `correct` (types.py), made by the Investigator (NPHIES error
  codes: fix and resend; AD-1-1..4, SE-1-7, CV-1-3: the coder); the triage only reads the finding (one rule source).
- **Queues:** triage rows carry `queue` (specialist | physician), `view` (`triage.view_of`: ready / document / writeoff /
  patient / review / done), `expected` / `chance` / `basis` / `score` (`priority.py`; basis agent | prior | measured |
  closed), `small`, `partly_paid`, `state`. CV-1-8 -> patient accounts; an emergency visit's CV/MN close -> review.
  `recovery_line_states`, `POST /v1/recovery/lines/{writeoff|patient|reopen}`, `POST /v1/recovery/batch/{prepare|approve}`
  (approver routes), `GET/PUT /v1/me/payers`, settings small_sar / output / attachment_mb.
- **Any sheet:** `rcm/claims/mapping.py` + `POST /v1/claims/upload/preview` + saved layouts (`upload_profiles`);
  `Claim.identifiers` (encrypted MRN / visit), `ClaimItem.details`. Alembic 0026.
- **Portal PDF:** `pdfout.py`, `GET .../items/{seq}/paper.pdf`; papers' own files under `<data_dir>/papers/` (the
  TriageService gets `data_dir` from the app: never `get_settings()` in tests).
- Test set (`bench.CASES`) 37 cases (38 claims with SAMPLE-24B, 41 lines, 26 papers); `--export` writes the upload
  folder. Lesson: two test files may not share a basename (tests/unit/claims/test_column_mapper.py, not test_mapping.py).
- **Sprint 2 (same day):** approval finder (`find_approvals(line=)`: issued up to 2 days after the service, offered,
  confirmed by a person, `approval_links`); `needs.py` = at most three request packets (approvals desk fill sheet,
  the denied codes' prices typed on screen into `PRICES-<payer>`, the records pull list by MRN; web `NeedsStrip`);
  playbooks BE-1-2 / CV-3-2 / CV-4-8 / CV-1-5 / CV-1-1 (gate criterion `change`); MN floor 100 SAR (`mn_floor`; hard
  world 96.5% -> 95.9%, the intended trade-off); `outcomes.py` (payer answers in bulk = upload kind `responses`, money
  states never mixed, learned chances = Wilson lower bound from 10 answers); `settlement.xlsx` per payer;
  `backtest.py` (+ `POST /v1/recovery/backtest`, `ml/backtest.py`: a closed month in an in-memory database, what was
  actionable, never "would have recovered"); `WorldConfig.profile="post_billing"` (`--post-billing`, uncalibrated).
  Deferred: C20 tables of benefits, the eligibility card, the settlement PDF / `joint_committee` / finance role.

## 33. Denial Recovery sprint 3: the claims physician's desk (2026-11-03; the plan's "Sprint 3")

- **Desks (C8):** recovery roles viewer < preparer < physician < approver; deciding routes reach the physician level, then
  `roles.desks` / `access.desks_of` check the desk (403 `desk_role`): clinical appeals (MN / SE) the physician's
  (`service.package_desk`), the rest the approver's, admin both, pre-service-role accounts both. `/v1/me/departments`.
- **Lanes (C41):** physician views ready / document / `escalation` (+ `summary.escalation`), `queries.xlsx` (the
  medical director's report). Drawer `wide` for clinical lines: `PhysicianDesk.tsx` (paper text with quotes marked,
  `Checklist`, `PhysicianActions`, `AskDoctor`, `DoctorQuestions`, `ReviewerTrial`, `DaysTable`, `PayerCondition`).
- **Doctor links (C9, C35, C43, C44):** `recovery_agent/links.py` + `desk.py`, tables `clinicians`, `clinician_links`
  (token + PIN as HMACs, card and answer encrypted, 72 h, 5 tries, one answer); public `/v1/ask/{token}` (+ `/open`,
  `/answer`) and the app page `/ask/:token` (`AskPage.tsx`); the late entry (`links.addendum`) is taken with
  `emr_confirmed` (`/v1/recovery/links/{id}/take`) and read by `TriageService.evaluate(addendum=...)`; "not assessed"
  -> `/close` writes the line off. Sheets may carry doctor / sex / age (encrypted in `Claim.identifiers`).
- **Stay days (C27):** `recovery_agent/days.py`, `DocRequest.days`, doc type `daily_notes`, bench SAMPLE-38.
- **Cards and reviewer (C31-C33, C28, C36, C51):** `cards.py` (10 unsourced drafts seeded at start, never used until a
  clinician approves + activates; the org's card, then the library's, then the generic triangle), `reviewer.py`
  (crosswalk, verdict by rule, model findings kept only verbatim), `phi.py` (the scrubber), tables `criteria_cards`,
  `criteria_card_versions`, `payer_criteria`, `reviewer_labels`. Model **off** by default (`RCM_RECOVERY_REVIEWER`,
  `factory.reviewer_client`: hosted strong model only); org setting `reviewer` shadow | supervised (trial + labels).
- **Measures (C47, C50, C49):** `/v1/recovery/scorecard`, `/v1/recovery/prevention[.xlsx]` (by doctor: physicians and
  admin), web tabs "Criteria cards" and "Report"; owner tab "Validation month" (`/v1/owner/tenants/{id}/pilot`, `/purge`),
  the backtest's totals as baseline (`baseline` form field, admin). Alembic 0027.
- Lesson: a QA tenant made only by uploads has no `tenants` row, so tenant settings 404 until one exists.

## 34. Denial Recovery sprint 4, first part (2026-11-04; the plan's "Sprint 4")

- **Scans (backlog #8):** `recovery_agent/ocr.py` (Tesseract `ara+eng`, pypdfium2 for scanned PDFs, 10 pages, refuse
  under mean confidence 75, `NoEngine` -> "not available on this server", `RCM_OCR=off`); `extract.read` -> `Paper`
  (sections + `scan`), `sections_of` unchanged; the reading carries `scan`, the drawer warns to compare quotes. PDF text
  is NFKC-normalised (Arabic presentation forms, ligatures) and an Arabic line's leading stop moves to its end. Extra
  `ocr`; the API image and CI install tesseract-ocr(-ara, -eng); a real-engine test runs only where it is installed.
  Local check: `docker build` from a python:3.12-slim + tesseract image and run `extract.read` with `src` mounted.
- **Specialty paths:** kind `dental` (SBS chapter 6 or name) -> `dental_chart` with groups tooth + dental_finding;
  reserve antibiotics (`router.RESTRICTED_ANTIBIOTIC`) -> `infection` (before the inpatient branch); ICU bed days ->
  `icu_care` day by day (`days.assess(..., kind)`, ward days accept ICU care too); CV-4-3 -> prescription checked by
  `pharmacy.check` (sig: dose x times a day x days, EN/AR) -> `quantity_check` in the reading; triage rows of medicines
  carry `supply` (units a day from days_supply) and, for CV-4-10, `sfda` (`pharmacy.SFDA`, today `NotConfigured`).
  New criteria in `router.CRITERIA` + `sufficiency.DETECT`: tooth, dental_finding, infection, icu_care; `acute_day`
  now lives in DETECT (days.ACUTE points to it). NEGATION reads "off X" / "weaned off X" as stopped.
- **Cards:** 30 library drafts (`cards.DRAFTS`), no sources (the approving clinician cites them); `match.none`
  excludes neighbours; `seed_library` adds a new draft version when the library's own latest draft changed, never
  touching approved / active versions or an organization's card. Tests: tests/unit/recovery_agent/test_specialties.py,
  test_ocr.py. Bench 40 cases / 32 papers.
- **Lesson:** writing Python source through a heredoc with `\b` in a normal (non-raw) string writes a backspace
  character; use raw strings (r'''...''') for regex edits, and grep for `\x08` after.
- **Second part (same day):** `bulk.py` (drop many papers: claim number / file number + date / paper type; background
  job), `rounds.py` (printed round sheet, keyed QR per question, OpenCV reading that snaps to the printed boxes; a
  physician confirms), `chat.py` + `style.py` (talk to the agent about a package: rule commands, evidence answers, model
  rewording in the background; every change a proposal re-verified; the organization's style guide with learned
  suggestions), `settlement.py` (joint committee, finance approval, printable dossier), `benefits.py` (tables of benefits,
  registration card), `PdfPages.tsx` (pdf.js page view, lazy), `work_events` staff time, `/executive`, `/patterns/act`.
  Printable pages (sheet, dossier, card, executive) are HTML returned as JSON and printed from a blob tab (the API's
  CSP blocks inline styles on its own answers). Alembic 0028. Tests: test_bulk.py, test_rounds.py,
  test_sprint4_tools.py, web bulkdrop.test.tsx. C19 is partial (per-payer guide; no learning from won appeals yet).

## 35. Recovery made calm (2026-11-04; the owner: "the page is crowded, the UX is poor")

- Measured before: on 1440 px the work list began at about 7,000 px (the requests strip's 88-price list alone took
  ~5,000). Now `TriagePanel`: one figures sentence + an action bar (Requests (n) | Drop papers | New file | Excel |
  Settings) whose panels open in a side drawer (`NeedsStrip` + `CoverageStrip` + `RoundSheet` in "Requests";
  `BulkDrop`; the intake). The intake card shows only while no data is loaded.
- The queue switch shows only to someone who decides both desks; a physician-only person opens on their desk.
- Five columns (line + service, payer + reason with its meaning, amount + likely + deadline, next step, one secondary
  button); the whole row opens the line; J / K or the arrows move, Enter opens, J / K with a line open show the next.
  Lapsed lines sort after every line still in time (`priority.order`, `row["lapsed"]`). Phone: rows become cards (CSS).
- Requests: prices largest money first, 8 shown then "show more", each saved when its field is left.
- Tabs: Denied lines · Packages · Report; criteria cards and letter style behind Settings (`RecoverySettings`);
  `/recovery/cases` redirects to `/recovery` (its data stays in Insights).
- Words: pathways in plain language ("Ask the payer to reconsider", "Cancel and send again"), the correction says
  "approval number X" (the NPHIES field names stay in the integration team's sheet). Physician drawer: the decision
  buttons in a sticky bar; the reviewer trial and a payer's condition closed by default.
- Not done: "my work today" (a daily list with progress).

## 36. Recovery redesigned as a whole (2026-11-04, after the owner's review; research in the session)

- Layout (patterns: Zendesk/Front queue list, Polaris page actions, Carbon toolbars and side panels, SaaS settings with a
  section list): `ServicePage compact` = one header row (title, tabs Denied lines · Packages · Report · Settings, the
  page's actions through a portal into `#svc-actions`), full screen width (`.page.is-wide`, the top bar follows).
  Work list: a collapsible queue list beside the table (sections open/close, shown/hidden, kept in localStorage
  `rcm.triNav` / `rcm.triGroups`), one toolbar row (search, payer, "My payers" menu, small-lines menu), header actions
  Download Excel + New file (+ the sample line in a demo); table one fact per column, the row opens the line (a
  paper line opens on its paper), a quiet action at the end. No figures on the work list: they are on Report.
- Side panels (`DrawerShell footer`): decisions in a fixed footer (package approve / reject / sent / prepare, the line's
  package, the physician's verdict); facts in two columns.
- Packages (`RecoverPanel`): status tabs with counts, one figures line, clickable rows. Report: a ruled figures row
  (`WorkFigures`), each section with its own header (`.rep-head`; `.section-head` is the site's centred one).
- Settings `/recovery/settings/{cards,style,bench}` (`RecoverySettings.tsx`): criteria cards, letter style (Arabic and
  English side by side), test cases (demo only; moved off the work list). Old `/recovery/cards|style` redirect.
- Type: the platform uses Noto Sans Arabic at 14px (compared on the real table with IBM Plex and Readex; Carbon's table
  size), headings stay Readex Pro; `@fontsource/noto-sans-arabic@5.2.10`.
- `web/public/dev-signin.html` is a local preview helper (a sandbox dev token): never commit it.
