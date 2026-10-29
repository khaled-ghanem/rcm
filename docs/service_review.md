# Service review (2026-10-27): what each Teriaq service is worth in a Saudi hospital today

Asked by the owner: judge every service as a revenue-cycle expert would (is it useful, does it fit how the work is
really done, how much and how sensitive is the data it needs, can its model be trusted, website or integrated, what
to improve), after research, not before it.

Method: (1) research on how the Saudi revenue cycle runs and what experts and studies say about each kind of tool
(sources at the end; vendor claims are marked as such); (2) every service used by hand on the local API, in the
synthetic `sandbox` tenant, as a hospital user would (a synthetic export from `ml/make_demo_export.py`, the sandbox
claims world); (3) the measurements already in `docs/reports/`.

## 1. How the work really runs (what the services must fit)

- **NPHIES carries everything** as FHIR R4 messages: eligibility, prior authorization (real time, or queued when the
  payer adjudicates later), claims, the payer's information requests and the provider's answers, payment. NPHIES
  validates and relays; the payer adjudicates. [NPHIES IG]
- **A claim is never edited.** A rejected or partly approved claim is answered by a *new* claim that points to the
  original (`Claim.related.claim`, relationship `prior`, with all its services), by an *Information Submission*
  (`Communication`, with attachments) answering the payer's *Information Request*, or by cancel-and-replace. A claim
  must carry its approvals (`preAuthRef`). [NPHIES IG]
- **Which services need prior authorization is each payer's policy and contract**, not an NPHIES rule. [NPHIES IG,
  integration guides]
- **How much is denied.** Peer-reviewed work cites about 15% of claims rejected on average (2014-2019); vendors put the
  first-pass rejection of small and mid-size providers at 15-25% (one: 20-30% initially, about 15% after correction,
  5-10% final at large providers). In our SGH prior-authorization export, 25.5% of lines are cut. [Al-Kahtani 2025;
  Glance (vendor); Primo (vendor)]
- **Why.** Missing or unjustified medical necessity dominates: 40.5% of 13,974 claims "lack appropriate justification"
  and 27.8% carry coding errors in a vendor study; an academic centre's 1,117 denials (2023) come from missing medical
  data, system errors and non-coverage (insurer and diagnosis were not significant predictors); in our SGH data medical
  necessity is 49% of the coded cuts. [Glance (vendor); Al-Kahtani 2025; holdout_report.md]
- **Who works it.** The approvals desk (prior authorization), coders and CDI, claims submission, the rejections team
  (payer statements and resubmissions), finance. Denial statements are still worked "claim by claim and service line
  by service line"; practitioners advise that a rejected claim should not go back to the person who entered it.
  [Primo (vendor); UpperMedic]
- **Up to 65% of denied claims are never resubmitted** (US figure, HFMA / Change Healthcare); most denials are
  avoidable (86% in the 2020 Change Healthcare index). The money is in working denials and preventing repeats.
- **Coding and payment rules move.** SBS V3 billing codes from 1 January 2026; ICD-10-AM/ACHI 10th edition mandated
  since 2020; AR-DRG phased in (shadow billing first; full market about 2028 by company estimates); CHI runs a Clinical
  Documentation Improvement initiative (2024-2025 roadmap: gap analysis, chart audits, KPIs, data quality to NPHIES).
  [CHI; Al Tamimi]
- **Hospital systems.** Oracle Health and InterSystems lead in a 2026 Black Book survey of 128 Saudi IT leaders
  (InterSystems first on NPHIES interoperability); NPHIES certification is a procurement gate. [Black Book 2026]
- **Hosting and privacy.** Health data is sensitive data under the PDPL; transfers abroad are conditional and buyers
  expect in-Kingdom hosting. In-Kingdom regions: Google Cloud Dammam (live), Oracle (Jeddah, Riyadh), AWS (announced
  for 2026), Azure (expected late 2026). [PDPL guides; provider announcements]
- **Regulation of the seller.** CHI's "claims management companies" regulation covers SAMA-licensed companies that
  settle claims for insurers (TPAs); a software tool working for the provider is not one (read from the regulation).
- **Competitors with the same pitch.** Primo *Revenue Guard* (denial statements, deadline queue, "missing facts are
  requested, never created", a named clinician confirms new clinical evidence, actions go back through the HIS, no
  direct NPHIES connection, on-premises or Kingdom cloud, a free review of a month of denials), MedyNeed, TrueScience,
  Secreta/SBS, "Denial Doctor" (fund-raising), ClaimrAI (fraud). [vendor pages]
- **Expert view on autonomy.** A 2026 preprint on NPHIES argues the constraint is no longer data but accountability,
  and proposes staged autonomy: augmented first, then autonomous with exceptions. [Abdelfrag & Bukhari, JMIR preprint,
  not peer reviewed]

## 2. Service by service

### 2.1 Denial Recovery (the flagship)

What I did: opened the queue (1,638 denied claims in the sandbox), had the agent prepare CLM-006197 (BE-1-4), and read
the eight packages on file (BE-1-4, AD-2-5, SE-1-6, BE-1-5, CV-2-1, MN-1-1).

What works:
- The routes are the NPHIES ones: a missing approval reference becomes a corrected resubmission that references the
  original claim; a "late submission" denial of a claim sent inside the window becomes a contract dispute; coverage
  that had ended, or a quantity above the approval, is closed as not recoverable; a missing lab result, or a medical
  necessity denial with nothing in the record, becomes a clinician task and nothing is invented.
- Every statement carries evidence ids and passes the verifier; deadlines are dated.
- The deterministic playbooks are fast: 478 synthetic cases in 10.8 s.

What does not fit yet:
1. **Speed.** One package took about 11 minutes here: the hybrid agent called the local Qwen three times inside the
   API request (CPU, a swapping laptop, the API at 390% CPU meanwhile). For BE-1-4 the model added nothing. On a CPU
   server this blocks the service for everyone.
2. **No real proof.** 100% recovered on the synthetic world means the playbooks meet a generator that shares their
   mechanisms. No real denial has been measured; a buyer will ask for their own numbers.
3. **Medical necessity, half the money, ends as a clinician task.** Correct, but the agent does not yet help the
   clinician: the record's diagnoses, results and the payer's criteria in one place, a draft justification the
   clinician edits and signs.
4. **The output is a letter; NPHIES wants actions.** The biller still re-keys: which `preAuthRef` to add, which item to
   correct, which attachment, the Information Submission text. An action sheet per finding, in NPHIES terms, or an
   export the HIS can take, is what saves the time.
5. **Arabic letters carry English evidence lines and the payer's English name.**
6. **Data.** Claims, payer answers, approvals, coverage, contracts and documents in our CSV schemas: weeks of hospital IT
   work. The cheapest real feed is what every provider already has: the payers' answers (NPHIES ClaimResponse bundles
   or the payer's statement) and the approvals log.

Website or integrated: the web workbench is right. Denial work is back-office queue work; integration is needed for the
data coming in (answers, approvals) and the actions going out, not for the screen.

Verdict: keep as the flagship; it has the clearest return (money back, counted). Change: deterministic first and the
model off the request path; NPHIES-bundle and payer-statement imports; a real back-test on a pilot's last year of
denials; a medical-necessity assistant for clinicians; action sheets; Arabic evidence.

### 2.2 Denial Insights

What I did: see 2.6 (hands-on numbers).

Value: every revenue-cycle manager wants to know where the money is lost and why; it needs only the payers' answers,
aggregated (the least sensitive data of all five); statistics with confidence intervals, filters.

What does not fit yet: it reads one export layout (the SGH one); it stops at "where" (the action belongs to Recovery and
prevention); its back-test panel ("what the Auditor would have caught") is computed on the synthetic payer answers in
the demo, which are drawn at random per payer and category, so the demo shows the model catching about one rejection in
ten, against 47% on the real hold-out. That undersells the product to every prospect.

Verdict: keep, as the entry step: a free "denial X-ray" of one month of answers (the competitors offer the same), which
leads to Recovery.

### 2.3 Prior Authorization Check (the Auditor)

What I did: uploaded the last 45 days of the synthetic export (1,681 lines, 793 requests). Done in 10 s; 203 lines
flagged (12%), none red; read the explanations in Arabic.

The model is the only one trained on real data. On the SGH hold-out (3 months, 319,483 lines): PR-AUC 0.683 against
0.490 for the service's own cut rate; at the alert policy 15% of lines flagged with precision 0.75 and recall 0.47;
stable month to month; strongest for TAWUNIYA and BUPA, weak for small payers; the history-dependent denials (15% of
coded cuts) are out of its sight; one hospital only. Useful, not yet general.

What does not fit yet:
1. **Timing.** Prior authorization is decided per request at the approvals desk, before it is sent. A file of last
   month's requests arrives after the answers. The batch is a back-test (excellent for proving value on a hospital's
   own history); the daily value needs the API (`/v1/score` exists) inside the approval screen.
2. **What the clerk can act on.** The top reasons shown are context the clerk cannot change ("this payer rejects this
   service 38% of the time", "dermatology raises the risk"); the next steps are generic ("document the medical
   justification"). What helps: the payer's own past words for this service (its rejection remarks and what was
   approved later), whether the diagnosis supports the service, the documents this payer asks for, and "may not need
   prior authorization" (it fired on 200 lines here: work saved).
3. **Wording.** "A small change (such as the amount) could change the result" invites editing the price: remove it.
   Arabic verb agreement ("القسم ... ترفع"); some department names stay in English (OB & GYNE).
4. **The demo back-test** (see 2.2).

Data: the approvals log the HIS already exports; diagnosis codes and complaints are its only clinical fields; member
ids are hashed.

Verdict: keep; sell it as an API plus a small panel at the approvals desk, with the batch as the proof-of-value step
(their last six months, what would have been caught).

### 2.4 Claim Check

What I did: checked 60 denied sandbox claims as of the day they were sent: 35 had a problem; in 28 (47%) the check named
the exact code the payer used; 36 (60%) were marked "ready to send".

What works: when it finds something it is specific and executable ("an approval covers this service but the claim does
not reference it: add PA-003058").

What does not fit yet:
1. **A crowded space.** NPHIES rejects malformed claims; HIS and RCM vendors scrub; a competitor calls pre-submission "a
   solved problem". What is not solved is payer and contract knowledge (approval linkage, contract prices, exclusions,
   required documents, coverage dates), and that needs the heaviest data of all: claims with diagnoses, approvals,
   coverage, contracts, documents.
2. **Its risk model is trained on the synthetic world.** It is labelled "indicative", but a number on screen is read as
   a promise. Show only the deterministic checks until it is trained on real claims.
3. **Timing.** It must run before NPHIES submission, so it needs integration; uploading each day's claims by hand will
   not happen.
4. **Text.** The Arabic sometimes loses the specifics ("attach the documents the contract requires" without naming the
   lab result the English names); a post-payment remark ("check the payment against the new price") appears in a
   pre-submission check.

Verdict: do not sell it alone now. Its checks belong in Recovery (prevention: "this denial will repeat; here is the
rule") and later in the pre-submission API next to the Auditor.

### 2.5 Documentation & coding

What I did: see 2.6 (one Gulf Arabic-English dictation) and the measurement of 2026-10-24.

Evidence: two 2025 randomized trials of ambient scribes (NEJM AI) found modest gains in note time and burnout, and
occasional inaccuracies that need the physician's vigilance; language models assigning ICD codes stay below 50% exact
match in a Mount Sinai benchmark and reach 69% only after domain fine-tuning; Whisper is weak on Gulf Arabic-English
code-switching without fine-tuning, and no clinical benchmark exists.

Ours: on 18 synthetic dictations nothing was invented and the facts were kept, but the stated diagnosis is the first
ICD suggestion in 50% and documentation gaps are found in 67%; about 60 s per dictation on this laptop's CPU; the
ICD-10-AM list is an unofficial seed (the licensed list is missing); no real Gulf speech has been measured. By hand
(2.6): vital signs dictated in Arabic were dropped and then reported as a documentation gap, the comorbidities that
drive DRG severity were not coded, and "12-lead ECG" was matched to a heavy-metal test. Each of these is the kind of
error that loses a clinician or a coder after the first week.

Fit: doctors live in the EMR; a separate page to dictate into is the hardest product to adopt. The buyer that exists
today is coding and CDI (CHI's CDI initiative, the DRG transition, SBS V3).

Data: the most sensitive of all (voice and full notes): in-Kingdom hosting and a GPU, or nothing.

Verdict: reposition as a coding and CDI assistant for coders, on the notes they already have (gaps, a query to the
physician, codes to confirm, medical-necessity flags shared with the Auditor and Recovery); keep dictation as a feature
for a pilot.

### 2.6 Hands-on numbers (sandbox, 2026-10-27)

Local API on this laptop (15 GB RAM, swap full, the API process holding the Qwen model: timings are pessimistic),
tenant `sandbox`, a synthetic export of 12,000 requests (`ml/make_demo_export.py --requests 12000`).

| Service | What was done | Result |
|---|---|---|
| Auditor | 45 days of requests (1,681 lines, 793 requests) | 10 s; 203 lines flagged (12%), 0 red; "may not need PA" on 200 lines; explanations mostly payer/service context |
| Auditor back-test | the same file carried synthetic payer answers | "flagged 52 of 469 denied lines (11%)", shown on the batch page |
| Insights | 6 months of answers (9,450 lines) | 17 s; denial rate 28.3% (27.4-29.2%); reasons with owner, fixability and action; hotspots by payer, department, service; back-test 11% of denied lines (7% of the money) on synthetic answers |
| Claim Check | 60 denied claims checked as of their send date | 35 with a problem; exact payer code named in 28 (47%); 36 (60%) "ready to send"; Arabic text drops the document's name |
| Recovery | package for CLM-006197 (BE-1-4) | correct corrected-resubmission route and evidence; about 11 minutes (3 local LLM calls on CPU); Arabic letter with English evidence lines and payer name |
| Recovery | the 8 packages on file | right routes for BE-1-4, AD-2-5, SE-1-6, BE-1-5, CV-2-1, MN-1-1; nothing invented |
| Documentation | one Gulf Arabic-English text dictation (acute chest pain) | 175 s; good English narrative; blood pressure 160/95 and pulse 108 were dictated but dropped, the examination left "Not documented" and a gap raised for it; no diagnosis section in the form; I20.0 unstable angina right and high; hypertension and type 2 diabetes (dictated history) not suggested; "12-lead ECG" matched to the SBS code for measuring the metal lead (low confidence, still shown); necessity note empty |
| Web | workspace and recovery queue (Arabic) | clear money-first workspace; payer names stay in English in the Arabic queue |

## 3. Across the services

1. **One data path: NPHIES messages.** Every provider has the same FHIR bundles (Claim, ClaimResponse, prior
   authorization, Communication). An importer for them replaces most of our per-hospital CSV schemas; CSV stays as the
   fallback; scheduled drops (SFTP) instead of uploads by hand.
2. **Real data only in the Kingdom**, with a data processing agreement; the current AWS and EC2 setups stay synthetic.
3. **The language model never inside a request**: background jobs, a GPU or an in-Kingdom API, deterministic first.
4. **Proof before promises**: every pilot starts with the hospital's own last 6-12 months (Auditor back-test, denial
   X-ray, recoverable money), never synthetic numbers.
5. **Two offers, not five**: buyers think "recover denials" (Recovery + Insights) and "prevent denials" (Auditor API,
   claim rules, CDI). Lead with recovery.
6. **Arabic quality pass**: English inside Arabic letters and notes, verb agreement, missing labels.
7. **Demo honesty**: synthetic back-test numbers must not stand in for the real ones.

| Service | Useful? | Delivery that fits | Data it needs (sensitivity) | Model trust today |
|---|---|---|---|---|
| Recovery | yes, the clearest return | web workbench + data feeds | answers, approvals, coverage, contracts, documents (high) | rules: reliable where data exists; real recovery rate unmeasured; LLM too slow on CPU |
| Insights | yes, as the entry step | web | payers' answers (medium) | deterministic statistics: reliable |
| Auditor (PA) | yes, at the approvals desk | API inside the HIS; batch only as a back-test | approvals log with diagnosis codes (medium) | real data: precision 0.75 / recall 0.47 at 15% alerts; one hospital |
| Claim Check | partly (crowded) | before NPHIES submission: integration | claims with diagnoses, approvals, coverage, contracts, documents (high) | rules: good; risk model: synthetic, do not show |
| Documentation | later, as a coder/CDI assistant | coders' web tool now; inside the EMR for doctors later | notes and voice (highest) | faithful but incomplete; suggestions only |

## 4. Recommended order of work

Quick (days):
1. Demo: hide the back-test on synthetic tenants and show the real hold-out (precision 0.75, recall 0.47 at 15% alerts,
   with its source) instead.
2. Recovery: deterministic packages at once; the model's reading and polishing as a background step that can fail
   without blocking anything.
3. Arabic pass: evidence lines and payer names in Arabic letters and queues; verb agreement in the Auditor's factors;
   the document's name in the Arabic claim-check text; drop the "change the amount" sentence; missing labels.
4. Claim Check: hide the synthetic risk number; keep the deterministic problems.
5. Codes: no low-confidence SBS suggestion shown without its phrase being a real match (ECG "lead" is not the metal).

Next (weeks):
6. Imports: NPHIES bundles (ClaimResponse, Claim, prior authorization, Communication) and the common payer statements,
   for Recovery and Insights; scheduled drops.
7. The pilot kit: a "denial X-ray" of one month of answers within 48 hours (what is lost, why, what is recoverable,
   by deadline) and the Auditor's back-test on the hospital's own last six months.
8. Auditor: the payer's own past remarks and later approvals for the service, diagnosis-service consistency, required
   documents; an approvals-desk panel on `/v1/score`.
9. Recovery: action sheets in NPHIES terms (new claim with `related` prior and what changes; Information Submission
   text and attachments).

Later (months, with a pilot hospital):
10. A medical-necessity assistant: the record's facts and the payer's criteria, a draft the clinician edits and signs,
    shared by the Auditor and Recovery.
11. Documentation as a coding/CDI assistant on existing notes; vitals and comorbidities extraction; the licensed
    ICD-10-AM list; a Gulf speech test set before any dictation claim.
12. In-Kingdom hosting for real data and a data processing agreement; a GPU or in-Kingdom model service.

### Done on 2026-10-27 (the owner: "all the quick fixes and the ones below them")

| Item | State | Where |
|---|---|---|
| 1 Demo numbers | done: synthetic tenants see the real hold-out with its source | rcm/models/measured.py, MeasuredCard |
| 2 Recovery at once | done: rules at once, the model refines in the background; a package is usable in seconds | RecoveryService.refine |
| 3 Arabic pass | done: Arabic letters and payer names, verb agreement, document names, the amount sentence gone, 87 department spellings | drafting.py, glossary.py |
| 4 Claim Check | done: no synthetic risk number; the rules' problems stay | ClaimsService(show_risk) |
| 5 Codes | done: ECG "lead" fixed; inclusion-only matches never "high"; low-confidence groups warned (they are right 46 of 57 times, so not hidden) | codes/matcher.py |
| 6 Imports | NPHIES ClaimResponse and CommunicationRequest done (the IG's own examples as fixtures); payer statements and scheduled drops not yet | rcm/adapters/nphies.py |
| 7 Pilot kit | the Denial X-ray v1 done (synthetic sample); the Auditor back-test on a hospital's own six months needs its data | rcm/outcomes/xray.py |
| 8 Auditor | payer memory done (rates and codes per payer and service from the organization's own answers, codes only); the approvals-desk panel not yet | rcm/outcomes/memory.py |
| 9 Action sheets | done: NPHIES steps per package | rcm/recovery_agent/sheet.py |
| 11 (part) | vitals and comorbidities from dictation done | rcm/dictation/facts.py |
| 12 (part) | hosting estimate done, nothing provisioned | docs/hosting_ksa.md |

Also: Recover and Prevent as offers in the price book; the decisions record (docs/decisions.md).

## 5. Sources

- NPHIES implementation guide: claims, prior authorization, information request / submission, polling
  (portal.nphies.sa/ig/usecase-claims.html and sibling pages).
- Al-Kahtani et al. 2025, "Health insurance claims management systems: potential factors affecting their decisions",
  Insurance Markets and Companies (1,117 denials, Saudi academic medical centre, 2023).
- Glance Care whitepaper (vendor, 2025): 13,974 claims, 26 providers, Jan-Mar 2022.
- Primo, Revenue Guard (vendor page): primo-rpa.com/solutions/revenue-guard.
- HFMA, denials management; Change Healthcare 2020 Revenue Cycle Denials Index (via Becker's).
- CHI: SBS V3 summary of updates; CDI workshop material and initiative roadmap; Regulation of qualification of health
  insurance claims management companies (read in full).
- Lukac et al. 2025 and Afshar et al. 2025, ambient AI scribe randomized trials, NEJM AI.
- Mount Sinai LLM coding benchmark (Healthcare IT News); npj Health Systems 2025 fine-tuned ICD-10 coding (69.2% exact
  match on clinical notes).
- Black Book Research 2026, Saudi EHR and health IT survey (via press coverage).
- PDPL / data residency guides; AWS, Google Cloud, Microsoft and Oracle region announcements.
- Abdelfrag & Bukhari 2026, "Governance, Not Data: a staged-autonomy framework for AI-enabled RCM in Saudi Arabia's
  NPHIES", JMIR Preprints 108500 (not peer reviewed).
- UpperMedic, "reducing insurance denials" (practitioner guide, Arabic).
