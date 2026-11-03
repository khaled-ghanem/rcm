# Denial Recovery redesign: research and proposal for discussion (2026-11-03)

Written after the owner tested the service on the app server with `data/samples/recovery` and said: "I am only
organizing claims, not using AI in a big way"; coverage and approvals must be optional and asked for only when a line
needs them (and only the day / month that holds the service); are NPHIES rules and contracts needed; is real data this
simple. This paper collects what we know, says where the current design falls short, and proposes a shape to agree on.
Item numbers (#n) refer to [recovery_backlog.md](recovery_backlog.md). Earlier research it builds on:
[service_review.md](service_review.md) section 1, [denial_specialist.md](denial_specialist.md),
[recovery_two_stage.md](recovery_two_stage.md).

## 1. What real denials look like (not the 29 test cases)

From the one real export we hold (a large Saudi private hospital, prior-authorization answers, 2025-01 to 2026-05,
1,833,141 lines, 24 payers; aggregates only):

| Fact | Number |
|---|---|
| Lines cut (rejected or partly approved) | 406,564 (22.2%) |
| Of the cut lines: fully rejected / partly approved | 91% / 9% |
| Distinct NPHIES reason codes used | 75 |
| **MN (medical necessity), almost all MN-1-1** | **47.4%** |
| CV (coverage: frequency, limits, refill, pre-existing, network...) | 17.5% |
| No code at all (free text: "UNJUSTIFIED.", "nc", lists of numbers) | 17.4% |
| BE (billing) / AD (administrative) / SE (documentation) | 6.1% / 6.0% / 5.6% |
| Covered by a playbook today (by code) | 65.8%, but MN's playbook only finds a sentence in a note |
| Biggest codes with no playbook | CV-3-2 3.8%, CV-1-8 annual limit 2.7%, CV-4-8 2.4%, BE-1-2 1.2%, CV-1-1, BE-1-6, CV-1-5 |

What the outside says (details and links in service_review.md section 5): first-pass rejection 15-25% at small and
mid-size Saudi providers (vendor figures); an academic centre's 1,117 denials (2023) came mainly from missing medical
data, system errors and non-coverage; a vendor study found 40.5% of claims "lack appropriate justification". No public
CHI statistics on NPHIES denials exist (searched again today).

**Correction (expert review, 2026-11-03):** these are prior-authorization answers, where MN-1-1 and free text are
the payer's quick brake. After billing, billing / coding / technical denials are a larger share and MN-1-1 gathers in
emergencies and below-PA-threshold services. The claims mix is unknown until we get a real post-billing rejection
sheet; see [recovery_change_plan.md](recovery_change_plan.md). The paragraph below holds for PA answers only.

**So (PA answers):** real work is half one code (MN-1-1, "not justified per clinical practice guideline"), a sixth with no code,
and a long tail of 70 codes. The 29 bench cases test the plumbing; they say nothing about value. Real complications the
bench lacks: claims of many lines with different reasons, two codes or a code plus contradicting free text, partial
approvals, pharmacy (days' supply, refill), dental and optical limits, inpatient stays (and AR-DRG coming), batches of
thousands per statement, payer portals beside NPHIES, several rounds per claim, and payers that do not answer.

## 2. What the current service is, honestly

A **deterministic sorter with a document check**: rules put each line in a bucket, name one paper, read it with
patterns (verbatim, negation-aware), fill templates (justification, doctor question, Communication), and a verifier
blocks any number or word not in the evidence. The model (local Qwen 7B on the app server) only refines a draft in
the background (#11). That is safe and explainable, and it is exactly what the owner felt: organization, not
intelligence. It also asks for inputs up front (claims + approvals + coverage), shows internals instead of next steps
(#5, #10), and disagrees with itself (#1, #2).

What it gets right and must keep: one paper per line, never the whole record; verbatim evidence; the payer decides,
a person approves; no invented clinical facts; EN/AR.

## 3. What the market sells (2025-2026)

- **Waystar AltitudeAI:** prevention upstream, scores each denial by overturn probability x money, writes appeal
  letters, catches silent take-backs. **AKASA:** generative AI over the revenue cycle with RCM experts reviewing
  outputs (human in the loop), an automation layer over existing systems. **Substrate, Adonis:** appeal agents that
  file medical-necessity appeals without replacing the EHR. **Counterforce Health:** reads the denial letter and the
  records, the policy and the literature, drafts the appeal, and a voice agent follows up with the insurer
  (company-reported 60-70% overturn; nothing independent). In the Kingdom: Primo Revenue Guard (deadline queue,
  "missing facts are requested, never created", a named clinician confirms new evidence), MedyNeed, TrueScience,
  ClaimrAI (fraud, payer side).
- Pattern across them: **the value is in clinical denials (reading the chart against criteria), prioritizing by
  expected money, and following up**; nobody publishes independent overturn rates; human review stays.

## 4. Where AI should carry the service (beyond "understanding ambiguity")

The rules stay as guard rails; the model does the expert's work. Ranked by money:

1. **A clinical reviewer for MN (47% of denials).** Today: "is there a sentence that says why". Proposed: the model
   reads the encounter (note, results, imaging, history, medications), lays out the case against the criteria for
   that service (a criteria library per service family, from Saudi Health Council guidelines where they exist,
   otherwise recognized appropriateness criteria, plus each payer's own stated policy when the hospital has it), and
   gives one of three verdicts with every fact quoted: **appeal** (with the criteria-to-facts crosswalk the payer can
   check), **ask the doctor** (one exact question), or **the denial is right** (and why, for prevention). This is the
   job of the physician advisor in a big hospital, and what small hospitals and clinics do not have.
2. **Read everything the payer and hospital send.** Free-text remarks (17% with no code) to a code and an ask; scans and
   photos (#8); Arabic and mixed notes; whole PDFs; later fetched from the EMR (#9).
3. **Decide what is worth working.** Overturn probability learned per payer x code x service from the hospital's own
   answers (payer memory exists for prior auth), times money, against the deadline; bulk patterns (the same payer
   denying the same thing) become one contract dispute or a CHI complaint instead of 300 letters.
4. **Write and negotiate.** Letters in the payer's register, doctor questions in the doctor's, rounds with what the
   payer answered last time; all through the verifier. (A peer-to-peer phone brief was cut in round 3 of the change plan: Saudi payers work in writing.)
5. **Learn from outcomes.** Every payer answer to our appeals (won / lost / partial, which argument) feeds the
   priorities and proposes playbook changes a person accepts (#6). Rejections by staff do the same.
6. **Prevent.** Each closed denial tagged to where it started, sent to that team; patterns feed Claim Check and
   Documentation (the doctor who keeps getting MN-1-1 for lumbar MRI gets that in his dictation prompts).

Limits to respect: the model never states a clinical fact that is not in the record; every quote is checked word for
word; a person approves what is sent; health data stays under the PDPL (in-Kingdom hosting or the hospital's consent
for a model abroad). A 7B local model will not do item 1 well: this needs a strong model where the data may go.

## 5. Proposed shape of the service

1. **One upload to start:** the denials (NPHIES ClaimResponse messages or the hospital's denial statement in
   Excel/CSV, the claim lines with the payer's answer). Nothing else is required.
2. **The agent works every line at once** and shows, per line: what the payer said in plain words, the verdict
   (recover / fix / close / needs X), the expected money, the deadline, and who acts.
3. **"What I need from you"** (the owner's point, replaces the up-front approvals and coverage boxes): requests
   grouped and scoped by what the lines need, for example:
   - "Prior approvals of BUPA for 14-20 October (6 lines, SAR 9,400)": upload a PA export or the NPHIES
     priorauth responses for that window only.
   - "Eligibility of 4 patients on these dates (CV-2-1, SAR 600)": the eligibility responses or a registration export.
   - "MEDGULF contract price list (BE-1-3, 23 lines, SAR 18,000)"; "Table of benefits, TAWUNIYA class B (CV-3-2,
     CV-1-8)"; "the payer's policy for MRI" when a payer cites one.
   - Clinical papers per encounter go to the doctors' screen by department (#7) or are fetched from the EMR (#9).
   Each request shows what it unlocks (lines and money); uploading it re-runs those lines only.
4. **Work queues by who acts:** coder (corrections, batch cancel-and-resend file), approvals desk, registration,
   doctors (by department), the recovery specialist (appeals to approve, payer calls), admin (contracts, tables of
   benefits). Each with sortable lists (#15) and one clear action per row (#5).
5. **Send and follow up:** the NPHIES messages (or portal text) per line, a batch for the integration team (#10),
   rounds, reminders, escalation (dispute, CHI settlement).
6. **Outcomes and prevention:** recovered money, overturn rate per payer and reason, time to answer, doctors' answer
   time, the "where it starts" report per team.

### Inputs: required, built in, or on demand

| Input | Status | Why |
|---|---|---|
| Denials (claim lines + payer answer) | required | the work itself |
| NPHIES code meanings, error codes, CHI Executive Regulation, the re-submission guide | **built in** (no upload) | already in the knowledge base |
| Prior approvals (PA) | on demand, scoped to payer + dates | only BE-1-4/5, AD-2-5/6 lines need them |
| Eligibility / coverage | on demand, scoped to patients + dates | only CV-2-1 lines |
| Contract price list and clauses | on demand, once per payer | BE-1-3 (3.7% of real cuts) and contract deadlines |
| Table of benefits per payer and class | on demand | CV-3-2, CV-1-8, CV-4-8 (about 9%) |
| Payer clinical policies, criteria library | built in where public, payer's on demand | MN (47%) |
| Clinical papers | per line, from the doctor or the EMR | MN and SE |

## 6. Decisions to take together (my recommendation in brackets)

1. Start from the denials file only, everything else on demand and scoped. [yes]
2. Make the AI clinical reviewer for MN-1-1 the core of the product, not a later add-on. [yes: it is half the money]
3. Which model and where: a strong hosted model (in-Kingdom region or with the hospital's consent) for the clinical
   reviewer; local model only for light reading. [decide with hosting cost; needs a first hospital's view]
4. The criteria library: which sources (Saudi Health Council guidelines, specialty society appropriateness criteria,
   payers' published policies); we quote only what we have actually read. [start with the top 20 MN services by money]
5. Autonomy: corrections and approval-number fixes approved in batch; clinical appeals approved one by one at first;
   measured before loosening. [yes]
6. Doctors' screen by department with automatic questions and reminders (#7). [decided by the owner]
7. EMR fetch before or after the first customer? [after: build against a real EMR]
8. The learning loop: store every payer answer to our appeals and every staff rejection with a reason; accepted
   changes become reviewed playbooks. [yes]
9. What we promise and measure: recovered SAR, overturn rate, share answered before the deadline. [these three]
10. What we need from a first hospital: three months of denials with the outcome of the appeals they already made, the
    top payers' contracts and tables of benefits, read access to notes for MN lines. [ask in the X-ray meeting]

## 7. Where the backlog fits

- Fold into the new shape directly: #1 (one rule source, correction packages), #2 (the payer's request), #5 (next
  step first), #10 (integration notes folded), #13, #15.
- Become parts of section 5: #3 + #9 (papers from the EMR or the doctors' screen), #7 (doctors), #14 (on-demand
  eligibility and tables of benefits), #12 (realistic partial approvals in the bench).
- Become the AI core of section 4: #8 (scans), #11 (model where rules are weak), #6 (learning from rejections).
- Small: #4.

## 8. Order of work (proposal)

1. Truthful basics (a week): #1, #2, #5, #10, #12, #13, #15, on-demand scoped requests replacing the approvals and
   coverage boxes.
2. The clinical reviewer for MN on the top services by money, measured on a labelled set (needs a specialist's labels
   of real MN denials: the only honest measure).
3. Doctors' screen (#7), scans (#8), payer free text (#11).
4. Learning loop (#6) and prioritization by learned overturn probability.
5. EMR fetch (#9) with the first hospital.

## 9. Sources (searched 2026-11-03; vendor pages are marketing, read as such)

- Al-Kahtani et al. 2025, insurance claim denials at a Saudi tertiary academic centre (1,117 denials, 2023):
  https://businessperspectives.org/publishing-policies2/health-insurance-claims-management-systems-potential-factors-affecting-their-decisions
- Glance whitepaper (SAR 3-4.5 bn denied a year, vendor): https://www.glance.care/whitepapers/saudi-healthcare-providers-denied-billions-sar-insurance
- NPHIES rejection causes (vendor blog): https://medcodexhealth.com/blog/nphies-claim-rejections-saudi-arabia-how-to-reduce
- AI denial platforms 2026 (vendor comparisons): https://www.mdclarity.com/comparison/best-denial-management-software ,
  https://datarovers.com/top-9-ai-denials-platforms-2026/ , https://www.substrateai.com/resources/best-ai-appeals-software
- Counterforce Health (AI appeals, company-reported rates): https://www.cityviewnc.com/stories/counterforce-health-an-nc-based-company-uses-ai-to-fight-health-insurance-denials/
- InterQual / MCG criteria and appeals: https://medlearn.com/racmonitor/interqual-v-mcg-vs-the-deep-blue-sea/
- Saudi Health Council, National Center for Evidence-Based Medicine (clinical practice guidelines): https://www.moh.gov.sa/en/Ministry/Structure/Programs/TCP/Documents/EBHC%20Newsletter%202%20-%20Final.pdf
- Earlier sources (NPHIES IG, re-submission guide, CHI, PDPL, Black Book 2026, Primo): service_review.md section 5.
- Not found publicly: CHI statistics on NPHIES denials; a CHI rule binding payers to specific clinical guidelines.
