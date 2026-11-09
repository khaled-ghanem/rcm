# Handoff to Argon: finish the Denial Recovery plan (sprint 4 and what was deferred)

You are taking over the remaining build work on **Teriaq**, a Saudi healthcare revenue-cycle platform. The repo is `khaled-ghanem/rcm` on GitHub.

When you finish, the owner pulls your branches and Claude reviews them line by line before anything is merged or deployed. Work so that review is easy:
- small PRs;
- each claim in a PR backed by a test or a measured number;
- nothing left half-done without saying so.

## 1. Start here (read before writing code)

1. **Branch.** Start from `teriaq/sessions-intake-2026-11` (open PR #2 into `main`; do not merge it). Create one branch per workstream (`argon/s4-ocr`, `argon/s4-drop-zone`, ...). Open each PR **into `teriaq/sessions-intake-2026-11`**, not `main`.
2. **Read first:**
   - `CLAUDE.md` (the project map). Sections 15 (invariants), 16 (conventions) and 29-33 (the recovery agent and sprints 1-3) matter most.
   - `docs/recovery_change_plan.md`. The items carry ids C1-C57. Its "Build log" says what sprints 1-3 built, and what each one left out and why.
   - `docs/recovery_decisions_sheet.md` and `docs/decisions.md`: what the owner decided.
   - `docs/recovery_backlog.md`: open owner items.
3. **The code you will touch most:**
   - `src/rcm/recovery_agent/`:
     - `triage.py`: the two-stage intake.
     - `router.py`: the one paper a line needs.
     - `sufficiency.py`: the gate.
     - `extract.py`: reading PDF / Word / text.
     - `days.py`, `links.py`, `desk.py`, `cards.py`, `reviewer.py`, `phi.py`: sprint 3.
     - `evaluation/bench.py`: the test set.
   - `src/rcm/api/recovery_routes.py` and `desk_routes.py`.
   - `web/src/app/components/claims/`.
4. **Commands:**
   - `make test` (or `.venv/bin/python -m pytest tests -o addopts="" -q`)
   - `make lint`
   - `.venv/bin/mypy src` (must stay at **zero**)
   - `cd web && npm test && npm run build`
   - `python -m rcm.recovery_agent.evaluation.bench --tenant sandbox --write` (the bench must stay all green)
   - `python ml/evaluate_agent.py` (the release gate: zero invented statements, and no less money recovered than before)

## 2. Rules you may not break

- **Synthetic data only.** No real patient data anywhere: not in tests, fixtures, screenshots or commit messages. A sandbox tenant refuses uploads; a tenant with uploads refuses a synthetic world. Keep it so.
- **Every statement sent to a payer is backed by evidence the tools returned.** `verify.py`, `sufficiency.unsupported` and `links.unsupported` must pass. Quotes are verbatim pieces of the paper, never paraphrases. A model's output is kept only after a deterministic check. When a model fails, the rules or the template take over.
- **A person approves everything that is sent.** Nothing is ever sent to a payer automatically. Never cancel (WI) a claim that has a paid item.
- **Do not switch anything clinical on.** Specifically:
  - Do not turn on `RCM_RECOVERY_REVIEWER`.
  - Do not approve or activate any criteria card. You write the 20 new cards and may revise the 10 drafts (section 3, E), but **as drafts only**. Approval needs a named human clinician, and that is never you.
  - Do not send clinical text to any external model.

  These wait for owner decision 18 (which model, hosted where) and for the human clinician of decision 17.
- **Clinical text and identifiers stay encrypted at rest** (`EncryptedJSON`, `batch/storage.py` for files). Logs carry counts and ids only. Log exception type names, never messages that contain data.
- **Every user-facing string exists in English and Arabic:**
  - web: `web/src/shared/i18n/en.ts` and `ar.ts`, with identical keys (a test checks);
  - backend: `strings_en` / `strings_ar`, `_ar` twins.

  The Arabic is formal MSA, as in the existing files.
- **A new column needs both** an entry in `session.ADDED_COLUMNS` and an alembic revision. The next revision is **0028**: one linear chain, idempotent, tested up / down / up.
- **Code style:** code, comments and docs in English. Match the surrounding code: module docstrings that explain the "why", pure functions, dataclasses, ruff E/F/I/B/UP/SIM, line length 110. Web: function components, no state library, CSS in `site.css` (the platform block), logical properties only.
- **Do not deploy, do not merge into `main`, and do not change** `docker/`, the Makefile deploy targets, secrets, `.env` or server settings.

## 3. The work, in priority order

Each item has a definition of done. If an item needs something you cannot get (a licensed list, a decision), build the machinery behind a clear "not available yet" path, test it with synthetic data, and write down what is missing.

### A. Papers at scale (sprint 4)

1. **OCR for scanned papers** (backlog #8).
   - Today `extract.sections_of` refuses scans.
   - Add OCR for Arabic + English: tesseract through `pytesseract`, or `ocrmypdf`. Document the system package in `pyproject` extras and in `docker/` notes; do not edit the Dockerfiles.
   - OCR text is marked as such (`read_by: "ocr"`) with a confidence. Quotes from OCR text are still verbatim pieces of the OCR output.
   - Below a confidence threshold, the reading says the text is unclear and asks for a clearer copy instead of guessing.
   - Done when: the bench's scan paper (`mn-scan-clinic-scan`) is read; a new low-quality scan case is refused with the Arabic message; there are tests for both.
2. **A folder of papers matched to lines automatically** (C10, the bulk drop zone).
   - The user drops a zip or many files. Each is matched to a denied line by claim reference, MRN, visit date, or the document type in its name or content.
   - Sure matches are read through the normal stage 2. Ambiguous ones go to a confirm list where a person picks the line.
   - Nothing is attached without a sure match or a person's choice. Respect the zip-bomb guard (`rcm/data/archive.py`) and the 15 MB / 60-page limits.
   - Done when: an API route plus web drop zone on `/recovery`, tests with a synthetic folder from `bench --export` (papers named `<claim>_<key>`), and measured counts of auto / ambiguous / unmatched.
3. **The printed round sheet** (C42).
   - One A4 PDF per treating doctor with all pending questions. Each question has the balanced choices as tick boxes (present / absent / not assessed / other), a QR code per question (`segno` is already a dependency) and a signature box.
   - An uploaded photo of the signed sheet is read by OMR: the ticks per QR, and whether a signature is present.
   - The claims physician confirms before any answer counts. Confirmed answers enter the same path as a link answer (`desk.answer_link` / the late entry), still behind the "copied into the medical record" step.
   - Done when: the sheet renders in AR/EN, OMR reads a synthetic filled sheet in a test, and nothing counts without confirmation.

### B. Specialty paths (C25, C26, C37)

4. **Dental** (C26).
   - Denied dental lines ask for the tooth / surface record and the periapical or bitewing report.
   - The gate reads tooth numbers, surfaces, clinical findings (caries depth, percussion, pocket depth, periapical finding), negation-aware.
   - Sheet columns `tooth` and `surface` already exist in `ClaimItem.details`.
   - Add bench cases with papers that answer and papers that do not.
5. **Pharmacy** (C25).
   - Quantity math from `days_supply` and the prescription (refill too soon, quantity over the days).
   - Culture or fever plus WBC/CRP for restricted antibiotics.
   - The SFDA indication match needs the SFDA product list, which we do not have. Build it behind a pluggable source that answers "not checked" today, and say so in the line.
   - Bench cases.

### E. The remaining 20 criteria cards (C31; the owner's decision of 2026-11-03)

The plan's library is the top 30 service families by medical-necessity money. Ten drafts exist in `src/rcm/recovery_agent/cards.py` (`DRAFTS`):
- MRI lumbar, MRI cervical, MRI knee;
- CT head, CT abdomen;
- vitamin D, HbA1c, lipid profile, thyroid;
- physiotherapy.

You write the other 20.

**Write as a claims physician (medical director of a revenue-cycle department) with 25 years in Saudi payer medical review.** That is someone who:
- has read thousands of MN-1-1 denials and appeals, and knows what a payer's reviewer looks for in 30-45 seconds;
- knows what a Saudi clinic note usually contains and what it usually misses.

Each criterion must be something a reviewer would actually accept as evidence. It must also be something a doctor can truthfully document, never wording that helps a claim get paid.

1. **Read the ten first.** Keep their style, their criterion types and their group logic (a paper answers when every group has one criterion met). If you think one of the ten is clinically wrong or too loose, revise it. List every change and the reason in the PR.
2. **The 20 families.**
   - Start from the plan's list (`docs/recovery_change_plan.md` C31): biologics, IV antibiotics, root canal, crowns, ICU days, ward days.
   - Complete it to 20 with the families a Saudi payer denies most for medical necessity. Candidates:
     - imaging: MRI brain, MRI shoulder, CT chest, abdominal ultrasound, echocardiography;
     - procedures and tests: upper endoscopy, colonoscopy, sleep study, nerve conduction, Holter;
     - labs: iron studies / ferritin, vitamin B12, PSA, allergy panels.
   - Explain the choice of each in one line.
   - Sector cards (dental, pharmacy, stay days) use the criterion types that items 4-5 and `days.py` add. Write them after those types exist, and add the new types to `router.CRITERIA` / `cards.TYPES` with EN/AR labels.
3. **Every card:**
   - EN + AR title;
   - a `match` that hits the right SBS service names and not their neighbours (test both);
   - typed criteria with `evidence_en` / `evidence_ar` and the document that holds each;
   - `groups`;
   - ICD-10-AM prefixes only where a diagnosis truly qualifies.

   Lengths and thresholds that are a clinical judgement (weeks of failed treatment, a lab cut-off) are written as such, for the reviewing clinician to confirm. Never present them as a payer's rule.
4. **Sources.** Cite only public guidance you actually opened (for example CHI / MOH Saudi guidelines, NICE, a specialty society's guideline, or the ACR Appropriateness Criteria by citation only). For each source give:
   - title, edition or year, section, URL, and the date you read it;
   - a line on its reuse terms.

   Write the criteria **in your own words**. Never copy or paraphrase MCG, InterQual or any licensed criteria, and never quote a guideline's text at length. Mark every source `"checked": false` for the human reviewer. A source you could not open is left out, never guessed. The seeder writes `sources: []` today: carry them through.
5. **Status and author.**
   - Every card is a **draft**, with `author`/`created_by` saying it was drafted by an AI agent (for example `"argon-draft"`).
   - Set the note (EN/AR) so that it reads: drafted by an AI agent, not yet reviewed by a clinician, never used until a named clinician approves it.
6. **Seeding.** `seed_library` never touches a card already in the library, so the servers would keep the old ten. Add a new **draft version** when the code's body differs from the latest version, and only when that version is still a draft by the library or by you. Never touch an organization's card, an approved or active version, or a payer condition.
7. **Done when:**
   - 30 drafts are in the library, with tests for `match` (hits and near-misses), the body shape, both languages and the seeding rule above;
   - two bench cases on new cards (one paper that answers, one that does not), read in shadow;
   - nothing a hospital sees changes while every card is a draft (test it).

### C. What sprints 1-3 deferred

6. **Settlement dossier** (rest of C24):
   - a PDF version (EN/AR) of `settlement.xlsx`;
   - the line state `joint_committee` with its outcome;
   - an approval step by a `finance` recovery role or the organization admin before the file goes out.
7. **Eligibility card and tables of benefits** (rest of C6, and C20):
   - a registration packet for coverage problems (eligibility for N visits);
   - a table-of-benefits upload per payer x class, read for limits, shown only when its CV-3-x / CV-1-8 lines pass a money threshold.
8. **The split screen's PDF view** (rest of C34): pdf.js page view with the quoted sentences highlighted on the page. Today the text view does this. Lazy-load pdfjs so the main bundle does not grow, and keep the text view as the fallback.
9. **Time logging** (C12, the part of C47 still missing):
   - log line opened -> package approved per person, with no patient data;
   - show staff hours per recovered SAR in the scorecard, with the method written next to the number.

### D. Later rounds (only after A-C, smaller PRs)

10. **Executive report** (C52): one page for a CFO, EN/AR, from the scorecard and the prevention report.
11. **Patterns turned into action** (C54): the same payer and reason across claims becomes one bulk dispute task, with the lines.
12. **Payer-style letters** (C19):
    - per-payer letter templates chosen from the organization's own won appeals (`outcomes.answered`);
    - still template-built and verified; no free model text.

**Order:** A, then E (the non-sector cards), then B (with the sector cards), then C, then D.

**Out of scope** (owner decisions): prices and plans (C55), the RCM partner workspace (C56), Kingdom hosting, model choice, approving a card.

## 4. How to deliver

- **Per PR:**
  - What it does, with C ids.
  - Tests added.
  - Commands run and their results: pytest counts, `mypy src`, ruff, web tests and both builds, the bench, and `evaluate_agent` when recovery logic changed.
  - Screenshots for UI changes, in AR and EN at 1440 px and 390 px, with no sideways overflow.
  - Anything left out, and why.
- **Update the docs:**
  - the "Build log" in `docs/recovery_change_plan.md`, as a "Sprint 4" section;
  - a short `CLAUDE.md` section (34+);
  - `docs/recovery_backlog.md`.
- **When everything is done:** write `docs/argon_sprint4_report.md`:
  - every item: done / partly / not done;
  - the branches and PR links;
  - the measured numbers;
  - open questions for the owner.
- **If something in the plan is wrong** against the code or the official NPHIES / CHI texts, do not build it silently. Note it in the report with the source.
