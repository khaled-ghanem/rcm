# Denial Recovery: change plan from the expert review (round 1, 2026-11-03)

Status: **for the owner's review; nothing built.** Source: Argon's answer to point 1 of
[recovery_redesign_argon_prompt.md](recovery_redesign_argon_prompt.md) (how a rejections team really works), read
against the code and [recovery_redesign.md](recovery_redesign.md) / [recovery_backlog.md](recovery_backlog.md). Each
change says what the person sees, what we build (modules, tables, routes, screens), how we check it, its size
(S < 2 days, M < 1 week, L > 1 week) and what it depends on. Later rounds add sections; agreed changes are built from
here and ticked.

## 0. What the expert changed in our picture

1. **Our real numbers are prior-authorization answers, not claim denials.** In PA, MN-1-1 and free text ("UNJUSTIFIED",
   "need clinical details") are the payer's quick brake; after billing, billing / coding / technical denials (approval
   mismatch, contract price, missing documents, specialty vs diagnosis, eligibility) are a much larger share, and MN-1-1
   gathers in emergencies and in services below the payer's PA threshold. So "MN is half the money" is not shown for
   claims. **We need a real post-billing denial sheet before weighting anything.**
2. **The rejections team does not see FHIR.** It works a monthly or weekly Excel rejection / reconciliation sheet pulled
   from the HIS or the clearinghouse (Waseel, Oasis, TrakCare, Medica ...), sometimes with the payer's statement of
   account from its portal. The team is split **by payer** (one or two people per payer) plus a **claims physician**
   (usually a GP in the insurance office who reads the chart and writes the justifications).
3. **Money is lost in four places:** small lines nobody opens (sorted by amount, everything under 100-150 SAR written
   off); approvals that exist but were issued after midnight or under another episode; contract prices held by the
   contracting manager / CFO; and treating doctors who will not answer an insurance question about last month's patient.
4. **Treating doctors will not log into a new system.** The claims physician pulls what is already in the EMR (by the
   expert's estimate half of MN-1-1 cases), else messages the doctor (WhatsApp, or in person) for a 30-second addendum.
5. **The last mile is copy-paste.** Staff paste the justification into the HIS / clearinghouse screen and upload one
   merged PDF, or send an Excel list to billing for cancel-and-reissue. Few hospitals push FHIR themselves.
6. **Small clinics** have one insurance employee doing everything: if the platform does not give a ready answer in under
   an hour of work, denials are never touched. **RCM companies** have no EMR access at their clients and receive zipped
   folders of hundreds of scanned PDFs with random names.

## 1. Checked against the official texts (where the expert is wrong or unverified)

| Expert said | What we hold | Action |
|---|---|---|
| "15 working days" (art. 90-13) | The regulation text: "within 15 days at most from the date the rejections were received" (`official.py`, CHI-EXEC in the KB) | keep calendar days |
| BE-1-5 = approval not linked or expired | Official: "Claim information is inconsistent with preauthorized services" | he is closer than our playbook, which treats BE-1-5 as quantity only: widen it (C7) |
| SE-1-2 = missing attachment | Official: "History of present illness is inadequate or missing" | keep the official meaning |
| PA answer windows (1 hour clinic, 24-72 h inpatient), "70% of small lines solved in one click", "half of MN-1-1 already in the EMR", 18-25 min per claim today | not verified | treat as hypotheses; measure with the first hospital (C12) |
| NPHIES attachment limit < 5 MB | not verified | a setting, default 5 MB, until checked in the IG |

## 2. The changes

### C1. Correct the data picture and the synthetic world (M)
- **Docs:** recovery_redesign.md section 1 says the mix is PA answers and that the claims mix is unknown (done with this
  plan). Ask the first hospital for 3 months of post-billing rejection sheets with appeal outcomes.
- **World and bench:** reweight `world/mechanisms.py` / `world/synthetic.py` toward post-billing causes (approval
  mismatch, contract price, missing documents, coding, eligibility; MN mainly in emergency and below-PA-threshold
  services); bench cases for multi-line claims, partial approvals (#12), many small lines, two reasons on one line.
- **Check:** world validation report shows the new mix; bench green.

### C2. Take any rejection sheet: the column mapper (L)
- **User sees:** drops the Excel from any system; a screen shows "your column -> our field" already filled, with sample
  values; fixes what is wrong; saves it as a named source ("Waseel rejection sheet"); next time the same layout is
  recognized and loads with no question.
- **Build:** `rcm/claims/mapping.py`: header matching (EN/AR synonyms, then a model given the headers and a few masked
  sample values, never names or IDs), date-order detection reused from `claims_parser` (real sheets are dd/mm/yyyy;
  ingest today accepts ISO only), outcome from status or from requested vs approved amounts, patient name columns
  dropped, MRN / member ID hashed per tenant (needed to link papers, C10). Table `upload_profiles` (tenant, name,
  header signature, mapping JSON). Route `POST /v1/claims/upload/preview` (mapping proposal + first rows) then upload
  with `profile=`. Payer statements of account as a second profile kind later.
- **Check:** three differently shaped sheets (ours, a Waseel-like, an Arabic-header one) load to the same claims.

### C3. Free text to a code and an ask (M)
- **User sees:** lines that came with words only show "رمز مستنتج: MN-1-1" with the words, and are sorted like coded
  lines.
- **Build:** `intake.read_code` rules first (they exist), the model for the rest with a closed list of the 71 official
  codes + "unknown"; confidence; never invents a code outside the list; derived codes marked in the data and the Excel.
- **Check:** a labelled sample of the real free-text remarks (we hold about 70,000) for precision per code.

### C4. Work boxes that match the team (M)
- **User sees:** three boxes instead of four buckets: **Quick fixes & small lines** (corrections, approval links, every
  line under the small-amount threshold, approved in batch), **Claims physician desk** (MN and SE lines split into
  "evidence on file, ready to appeal" and "needs the treating doctor"), **Requests to departments** (C6 cards). Closed
  lines stay as a report (who it started with), not a work box. A **payer desk** filter and "my payers" on each account.
- **Build:** a box per line from the existing triage result + amount + doc type (clinical vs administrative); account
  setting `payers` (like `sites`); the web tabs and counts; the Excel per box.
- **Check:** every bench line lands in the box a specialist expects; sum of boxes = all lines.

### C5. Small lines are worked, in batch (S)
- **User sees:** "320 lines under 150 SAR, SAR 21,400: 290 fixable now" with one approve for the batch and one export.
- **Build:** threshold setting per tenant (default 150 SAR); batch approve of correction packages (four-eyes rules
  apply); a billing Excel for cancel-and-reissue (claim, item, what to change, preAuthRef).
- **Check:** batch of 300 lines approved and exported in one action; audit row per package.

### C6. Requests to departments, scoped (M)
- **User sees:** cards "Approvals desk: BUPA approvals 13-21 October (6 lines, SAR 9,400)", "Registration: eligibility
  for 4 visits", "Contracting: MEDGULF prices of these 12 services" (only the services denied, not the whole contract:
  contracts are confidential), "Insurance office: TAWUNIYA class B table of benefits". Each with a template to download,
  an upload, and what it unlocks. Replaces the approvals and coverage boxes in the intake.
- **Build:** `recovery_agent/needs.py` turns findings that lack data (approval, eligibility, price, benefit limit) into
  grouped needs (department, payer, date window = service dates ± 2 days, services); uploads scoped to a need; only
  those lines re-run (the triage revision cache already re-runs on new data); a price-only upload into
  `kb_contract_prices` without a full contract.
- **Check:** the bench without approvals / coverage produces exactly these cards; uploading each card's file moves its
  lines.

### C7. The approval finder (M)
- **User sees:** "Approval PA-77812 found for this line: issued 01:10 on 15 Oct for the 14 Oct emergency visit, same
  member, same service category" side by side with the line; confirm or reject.
- **Build:** `Toolbox.find_approvals` gains candidates: same member and payer, service by code or SBS block, date window
  ± 48 h, any visit; a score and the reasons; never attached without a person's confirmation. BE-1-5 playbook widened
  to the official meaning: compare the line with the approval (service, quantity, date, provider) and name the
  mismatch.
- **Check:** bench cases for after-midnight and other-episode approvals; no false link on the existing cases.

### C8. The claims physician as a role (S)
- **User sees:** a claims physician account sees the physician desk (by department if set), approves clinical appeals;
  coders and staff do not.
- **Build:** recovery service role `physician` in `subscriptions/roles.py`; account `departments` (from #7);
  clinical packages need this role to approve.
- **Check:** role tests (403 for others); the desk filtered by department.

### C9. The treating doctor answers from a link, no login (M) (replaces the doctors' screen of #7)
- **User sees:** the claims physician presses "ask the doctor"; the doctor gets a link (sent by the physician from his
  own WhatsApp at first) that opens with a PIN / one-time code, shows only that question and the needed extract,
  and lets him write or dictate a dated addendum, or answer "not documented". The answer comes back to the desk with a
  mandatory "copy this addendum into the EMR" step before anything is sent.
- **Build:** table `clinician_links` (tenant, line, token HMAC, PIN hash, expires 72 h, used, answered); public route
  `GET/POST /v1/ask/{token}` (rate-limited, no patient name or ID on the page beyond what the question needs);
  dictation verifier for the addendum (only what was done and found); audit; reminders and escalation later; WhatsApp
  Business / SMS sending later (needs a provider and sender registration). The message text carries no patient data.
- **Check:** expired / reused / wrong PIN refused; the addendum flows into the paper reading; no data in the message.

### C10. A folder of papers, matched automatically (L, needs #8 for scans)
- **User sees:** uploads a ZIP of PDFs with any names; the platform proposes "scan017.pdf -> claim C-123 line 2 (MRN and
  visit date found on page 1)"; confirms in bulk.
- **Build:** zip intake (the existing zip-bomb guard), text or OCR per file, matching by MRN / member ID / claim number /
  visit date / service against the uploaded lines (hashed identifiers compared per tenant); unmatched files listed.
- **Check:** a synthetic folder of 50 named-at-random papers matches as expected; nothing linked below a threshold.

### C11. The output each hospital can use (M)
- **User sees:** one primary action per line by the organization's setting: **portal mode** (default): "copy the
  justification" (AR or EN) + "download the merged PDF" (a cover page with the justification, then only the pages that
  carry the quoted evidence) + the billing Excel for corrections; **FHIR mode**: the Communication / new Claim JSON for
  the integration team (the notes of #10 there, not on the staff screen).
- **Build:** tenant setting `recovery_output: portal | fhir`; merged PDF (pypdf exists) with a size cap setting (default
  5 MB); the action sheet keeps both.
- **Check:** a 40-page note becomes a 3-page merged PDF under the cap; copy text equals the verified justification.

### C12. Measure what the expert says matters (S, then ongoing)
- Small-line recovery (SAR recovered from lines under the threshold), time to package (line opened -> package
  approved, logged), doctors answering within 48 h (links answered / sent), plus recovered SAR, overturn rate and share
  answered before the deadline from the redesign. Shown in Insights and the owner console.

### C13. RCM operating companies (open)
- They work many client organizations: a company workspace over several client tenants (organization kind exists), a
  client switcher, per-client output mode and success-fee reporting. Shape to agree before building.

## 3. Decisions for the owner

1. **Treating doctors: a link with a PIN instead of a login screen (C9)**; the department view moves to the claims
   physician (C8). This changes the decision recorded in #7. [recommend yes]
2. The claims physician as a role and the owner of clinical approvals. [yes]
3. Output mode per organization, portal mode by default. [yes]
4. Small-amount threshold 150 SAR, editable per organization. [yes]
5. Doctor links sent by the physician by hand first; WhatsApp / SMS integration later. [yes]
6. Ask contracting only for the prices of the denied services, not the contract. [yes]
7. RCM companies: build the multi-client workspace now or after the first hospital? [after]
8. Where to get the first real post-billing rejection sheet (C1). [from the first X-ray prospect]

## 4. Proposed order

1. **Sprint 1 (intake that fits the floor):** C2 column mapper, C3 rules part, C4 boxes + payer desks, C5 small-line
   batch, C11 portal mode; with the backlog's truthful basics (#1, #2, #5, #10, #13, #15).
2. **Sprint 2 (data on demand):** C6 department requests, C7 approval finder, C1 world reweighting.
3. **Sprint 3 (people):** C8 claims physician, C9 doctor links.
4. **Sprint 4 (papers at scale):** #8 OCR, C10 zip matching; C3 model part; C12 dashboards.
5. The AI clinical reviewer (redesign section 4) runs alongside from sprint 2, inside the physician desk, measured on a
   labelled set before it drafts appeals.

## 5. Backlog items this plan absorbs

#3 and #9 -> C10 / C9; #5 -> C4 and C11; #7 -> C8 + C9 (doctor screen replaced); #10 -> C11; #12 -> C1; #14 -> C6;
#15 -> C4. Unchanged: #1, #2, #4, #6, #8, #11, #13.

---

# Round 2: which denials are worth the work, and how payers differ (2026-11-03)

Source: Argon's answer to point 2 (value tiers, payer behaviour, playbooks for the missing codes). Status: for review.

## 2.0 Checked against the official code list (`explain/data/nphies_reasons.json`)

| Expert said | Official meaning | Consequence |
|---|---|---|
| AD-2-5 in tier 1 with BE-1-5 ("approval not linked") | **AD-2-5 = "Time limit for submission has expired"** (late submission) | AD-2-5 is tier 4 (write off unless the payer accepted the delay or NPHIES was down: CHI-EXEC 90-7 / 97) |
| BE-1-5 = approval not linked | "Claim information is inconsistent with preauthorized services" | tier 1 stands; C7 widens our playbook |
| SE-1-2 = operative / radiology / lab report missing | "History of present illness is inadequate or missing" | it is the clinical note, not a report: tier 1 only when the note in the EMR has it |
| CV-1-1 / CV-1-5 = explicit exclusions, write off | **CV-1-1 = provider out of the member's network; CV-1-5 = does not meet urgency criteria** | CV-1-1 is a registration / network error (write off, tag registration); **CV-1-5 is appealable** with the emergency triage record (triage level, vital signs): not tier 4 |
| Late submission without an NPHIES outage ticket | AD-2-5, and BE-1-8 "appeal procedures not followed or time limits not met" for our own late appeals | both tier 4; BE-1-8 also measures us |
| Emergencies exempt from limits "by CHI rule", so an appeal is compulsory | not verified in the texts we hold | keep the guardrail (no automatic write-off for emergency visits) but route to review, not to an automatic appeal, until the clause is read |
| Overturn rates per tier (80-95%, 55-75%, 25-45%, < 5%) and the payer behaviour guide | expert estimates, no data | starting priors and editable defaults, replaced by each organization's own measured rates; never quoted to customers |

## 2.1 The changes

### C14. Priority score and expected money (M)
- **User sees:** the default order is "most money likely recovered today" with the estimate shown per line ("متوقع
  ~SAR 1,200"); other sorts stay (#15).
- **Build:** `expected = denied amount x P(overturn | payer, code family / code, amount band) x urgency(days left of
  the 15)`. P starts from the expert's tiers (a table in code, labelled "expert prior"), and is replaced per payer x
  code by the organization's own outcomes once there are enough answered appeals (needs outcome capture, #6 / C12;
  Wilson lower bound so small samples do not swing). Stored with each line; the Excel carries it.
- **Check:** ordering tests; the estimate never shown without its basis ("تقدير أولي" vs "من نتائجكم").

### C15. The write-off basket, approved by the manager (S)
- **User sees:** "Recommended to write off: 410 lines, SAR 18,300" with the reason per line (late submission, out of
  network, limit exhausted, cheap MN with nothing on file, frequency / refill with no dose change or emergency); the
  claims manager approves in one action (or takes lines back); a note goes to the team where each started.
- **Build:** new line state `written_off` (who, when, reason code), a batch route, the "where it starts" report fed by
  it. **Guardrail:** an emergency visit (encounter EMER) is never put in the basket by a CV or MN rule; it goes to
  review.
- **Check:** EMER lines never in the basket (test); write-offs appear in Insights as decided, not as lost-unknown.

### C16. Send it to patient accounts when the payer will never pay (S)
- **User sees:** CV-1-8 (annual limit or sub-limit exhausted) and patient-share lines go to "تحويل لحسابات المرضى" with an
  alert for registration, not to the appeal queue.
- **Build:** pathway `patient_collection` beside the NPHIES ones; owner registration; Excel for patient accounts.
- **Check:** CV-1-8 bench case lands there.

### C17. Playbooks for the codes that have none (M)
- **BE-1-2 service not performed:** ask for the proof of service (signed result, radiology report, operative note,
  medication administration record, MAR) as the one paper; enough -> re-adjudication.
- **CV-3-2 too frequent / CV-4-8 refill too soon:** one question to the record: dose change, new indication or an acute
  emergency since the last service? Rules + model read the note and the dispensing history on the claims; found ->
  appeal quoting it; not found -> write-off basket. Earlier same services come from the uploaded claims.
- **CV-1-5 urgency not met:** ask for the emergency triage record (triage level, vital signs, presenting complaint);
  enough -> re-adjudication.
- **CV-1-1 out of network, AD-2-5 late submission, true duplicates:** write-off basket, tagged (registration, billing),
  unless an NPHIES outage reference or the payer's accepted delay is on file.
- **BE-1-3 contract price:** one bulk dispute per payer from the agreed price list (the dispute route exists; C6 asks
  only for the denied services' prices).
- **Check:** bench cases per code, each with the expected box.

### C18. The economic floor for medical necessity (S)
- **User sees:** MN lines under SAR 100 (setting) are never sent to a doctor: either the AI finds a recorded diagnosis or
  chronic condition that justifies the test (appeal) or the line goes to the write-off basket.
- **Build:** a floor in the MN path of triage / the physician desk; the reason ("below the floor, no supporting
  diagnosis on file") on the line.
- **Check:** a cheap lab with a chronic diagnosis on the claim -> appeal; without -> basket; no doctor link created.

### C19. Payer style profiles for the justification (M)
- **User sees:** the justification follows the payer's preferred form: **objective criteria** (complaint and duration,
  vitals / exam in numbers, first result or failed conservative treatment for N weeks -> criterion met);
  **line-by-line mapping** for multi-test claims (each test next to the symptom or diagnosis of the visit that called
  for it); **regulation + coding correction table**; **signed report + tariff** for TPAs.
- **Build:** a `style` per payer in kb payer settings (editable by the admin; expert defaults marked unmeasured);
  `drafting` / `sufficiency.justification` gain the forms; line-by-line mapping reads every denied line of a claim
  together. The verifier is unchanged: no number or word that is not in the evidence. Also a coder warning when the
  diagnosis is unspecified (".9" / unspecified ICD-10-AM codes) on an MN line: prevention for Claim Check.
- **Check:** the same case renders in each style; verifier passes; first-round overturn per payer and style measured
  (C21) before any style becomes a default.

### C20. Tables of benefits only when worth a dispute (S)
- **Build:** C6's card for a payer x class table of benefits appears only when its CV-3-2 / CV-3-1 / CV-3-4 lines pass
  a money threshold; otherwise those lines follow C17.

### C21. The measures a hospital manager buys (S)
- SAR recovered per staff hour (from C12's time logging), first-round overturn rate per payer (and per style),
  write-offs decided vs left, recovered from small lines.

## 2.2 Decisions for the owner

1. Expert tiers as starting priors only, replaced by each organization's measured rates. [yes]
2. The write-off basket with manager approval, and the emergency guardrail. [yes]
3. CV-1-8 to patient accounts instead of an appeal. [yes]
4. MN floor SAR 100, editable. [yes]
5. Payer style profiles as editable defaults, never named in marketing. [yes]
6. CV-1-5 treated as appealable with the triage record, against the expert's tier 4. [yes, per the official meaning]

## 2.3 Order

C14 + C15 + C16 join sprint 1 (they change what the user sees first); C17 + C18 sprint 2 with C6 / C7; C19 sprint 3
with the physician desk; C20 with C6; C21 with C12.

---

# Round 3: keep, cut, change, missing (2026-11-03)

Source: Argon's answer to point 3 (judging the redesign). Status: for review.

## 3.0 Checked against NPHIES (read today)

- **The re-submission guide (PDF, 9 pages, February 2024)**: its worked example is exactly a partial approval (services 1
  and 2 approved, 3 rejected): the provider "sends a communication to appeal for the rejected service" with reasonCode
  "re-adjudication", the item sequence and the justification; the payer reissues the ClaimResponse or answers with a
  CommunicationRequest (category notification). Separately: "In case the provider submitted a claim with wrong
  information ... they should cancel the wrong claim and send a new one" (Cancel Request reasonCode WI).
- **The IG cancel use case** (usecase-cancel.html): if the claim was already processed the insurer "SHALL reverse the
  effect of the adjudication of the request message including removal of service history and the usage of funds".
  The claims use case: a re-submission (`Claim.related` "prior") carries "all services ... (even previously approved
  ones)" and starts "re-evaluation of the full set of services".
- **So the expert is right and our action sheet is wrong:** `sheet.py` and triage send corrections as cancel (WI) + new
  claim whatever was paid; on a partly approved claim that reverses the paid items and puts them back under review.
- Not in the guide or the IG pages read: attachment size limits, an indivisible-pack rule, dental or LOS rules. The IG
  does require **Days Supply** for outpatient medications and lists `missingtooth` and `estimated-Length-of-Stay`
  supporting info.

## 3.1 Keep (the expert's reasons added)

- Start from the denials file; value-scoped requests ("unlocks 6 lines, SAR 9,400").
- The verbatim verifier: payers run retrospective medical audits; evidence not in the original EMR leads to clawbacks
  and fraud (FWA) reports to CHI. **It is a sales point** for the hospital manager, not only a safety rule.
- Repeated payer behaviour -> one bulk dispute / settlement file instead of hundreds of letters (what a CFO buys).

## 3.2 Cut

- **Six department queues** (registration, approvals desk, contracting, doctors... working inside Teriaq): those people
  do not open a rejections system; the rejections team owns the problem end to end. Supersedes C4's three boxes and C6's
  in-platform cards (below).
- **The peer-to-peer phone brief**: not how Saudi payers work after billing. The channels are written: NPHIES
  re-submission within the 15 days, the joint medical and financial reconciliation with the payer, the CHI Conciliation
  and Settlement Center. Remove it from recovery_redesign.md section 4.
- **The local 7B model in drafting and polishing**: templates for the simple cases; a strong model for the clinical
  reviewer (C28).

## 3.3 The changes

### C22. Two queues (replaces the boxes of C4 and the department cards of C6) (M)
- **User sees:** (1) **Rejections & coding specialist queue**: corrections, approval links, price differences, bulk
  disputes, the small-line batch (C5), the write-off basket (C15), patient-collection transfers (C16); (2) **Claims
  physician queue**: MN and SE (and inpatient days, C27). Requests to other departments are **exportable request
  sheets** (Excel or a link: "BUPA approvals 13-21 Oct for these 6 visits") the specialist sends to a colleague; the
  specialist uploads the answer.
- **Build:** queue = f(line) on the triage result; C6's needs produce the request sheets instead of in-app cards;
  payer desks ("my payers") stay as a filter.

### C23. Full denial vs partial approval, and no cancel of a paid claim (M, sprint 1, correctness)
- **User sees:** each line and claim marked **رفض كامل** or **قبول جزئي (دُفع X من Y)**; on a partly approved claim no
  "cancel and resend" action exists.
- **Build:** claim state from its items (any item approved_amount > 0 -> partial). Partial: every route goes by
  **Communication re-adjudication per item** (the justification, and for a coding or approval-number problem the
  correction stated as supporting information with the approval notice or the coding note attached). Full denial and
  still within the filing window: cancel (WI) + new claim. A **hard block** in `sheet.py` / triage / the package
  verifier: no cancel when any item of the claim was paid. Fix the bench, the docs (recovery_two_stage.md), and the
  action-sheet text.
- **Check:** a test over every route: zero cancel instructions on claims with a paid item (metric C30).
- Open: whether payers accept a coding correction through a Communication; measure with the first hospital.

### C24. The settlement file: the third export (M)
- **User sees:** per payer, "what is still open after the NPHIES rounds": lines, amounts, rounds, codes, our
  justification and the payer's answers, ready for the quarterly statement / joint committee and, after it, the CHI
  Conciliation and Settlement Center; the claims or insurance manager (or CFO) approves it before it goes.
- **Build:** line states for `joint_committee` and its outcome; a dossier export (Excel + PDF, EN/AR); approval role
  `finance` on recovery (or the organization admin).

### C25. Pharmacy path (M, needs a data source)
- Days supply, quantity, dose x frequency x days on pharmacy lines (from the sheet; the IG requires days supply for
  outpatient medications); quantity cuts and CV-4-8 checked against it (C17).
- Pack-size appeals need the SFDA registered pack sizes and the text of any rule against splitting a pack: **find the
  source before building**; no appeal cites a rule we have not read.

### C26. Dental path (M)
- Tooth number and surface on dental lines (FHIR bodySite / subSite; `missingtooth`); a missing tooth or surface is a
  coder fix; root canal and prosthetics denials ask for the pre- and post-treatment X-ray as the one paper.
- Matters for polyclinics (the expert: dental is 30-40% of their revenue; unverified).

### C27. Inpatient days path (M)
- A cut of days (length of stay, ICU step-down) asks for the **progress notes, vital signs and medication record (MAR)
  of the denied days only** (a day-scoped bundle: the one exception to "one paper"), and the justification goes day by
  day; the amount per day is shown. The discharge summary alone is not asked for these.

### C28. Models and patient data (S to decide, M to build)
- No 7B model in drafting. The clinical reviewer uses a strong model; before any text leaves the server a **PHI
  scrubber** removes name, national ID / iqama, MRN, phone, exact dates (shifted per case), keeps age band, sex,
  diagnoses and findings, and the letter is rebuilt locally. De-identification lowers but does not remove the PDPL
  question for free-text notes: prefer a model hosted in the Kingdom; get a legal opinion before sending abroad.

### C29. The fields the mapper must find (part of C2)
- Billed vs approved amount per line (partial approvals), encounter class, admission / discharge dates and denied days,
  tooth number and surface, days supply, quantity and dose for medicines.

### C30. Measures (part of C12 / C21)
- Net recovered per round: NPHIES round 1, round 2, joint reconciliation, CHI; **zero accidental cancellations of
  partly paid claims**.

## 3.4 Decisions for the owner

1. Two queues inside the platform; other departments get request sheets, not screens. [yes]
2. Cancel on a partly paid claim: hard block, no override. [yes: the IG says a cancel reverses the paid adjudication]
3. Order of the specialty paths: inpatient days (most money per line), then dental (the polyclinic market), then
   pharmacy (needs the SFDA data first). [yes]
4. The clinical reviewer: strong model + PHI scrubber, in-Kingdom hosting preferred, legal opinion before abroad. [yes]
5. The settlement file in sprint 2. [yes]

## 3.5 Order after round 3

- **Sprint 1:** C2 (+C29), C3 rules, **C23**, C22, C5, C15, C16, C14, C11 portal mode, backlog basics.
- **Sprint 2:** C6 request sheets, C7, C17, C18, C24, C1.
- **Sprint 3:** C8, C9, C27, the clinical reviewer with C28.
- **Sprint 4:** #8 OCR, C10, C26, C25 (once the SFDA source is found), C19, C3 model part, dashboards.

---

# Round 4: the AI clinical reviewer for medical necessity (2026-11-03)

Source: Argon's answer to point 4 (where criteria come from, what evidence wins, the reviewer's design in four
sectors: clinic / imaging / labs, pharmacy, dental, inpatient). Status: for review.

## 4.0 Checked, and what we cannot do as stated

| Expert said | Our reading | Consequence |
|---|---|---|
| A hierarchy: SHC / NCEBM national guidelines and MOH pathways, SFDA approved indications, CHI Unified Policy (binding); then ACR Appropriateness Criteria, NICE, MCG / InterQual, society guidelines (ADA, ESC/AHA, GINA, IDSA, AAE); then each payer's habits | plausible order; "level 1 always wins at CHI" is not verified | use the order to rank sources inside a card; never promise an outcome |
| Payers program their engines on MCG / InterQual | not verifiable | **MCG and InterQual are licensed products: we do not copy or embed their criteria.** ACR, NICE and society guidelines are copyrighted (NICE has reuse terms): cards are written **in our own words by a clinician, with citations**; a legal check of each source's terms before release |
| Build payer memory from the 1.83 M-line file | it is one hospital's prior-authorization data | **not usable across customers** without that hospital's consent, and PA is not post-billing; payer memory is built from **each organization's own answers** (rcm.outcomes.memory already does this per tenant) |
| A reviewer reads an appeal in 30-45 seconds; the crosswalk table wins | expert experience | the crosswalk is the core output; measured by overturn per payer (C38) |
| Verdict agreement > 90% on 200 real MN-1-1 lines | a target, needs labelled real data | becomes the release gate (C38) |

## 4.1 The changes

### C31. The criteria card library (L, needs a clinician)
- **What a card is:** one service family (keyed by SBS block or SFDA product group, optionally narrowed by ICD-10-AM
  and by payer), a short list of criteria, each typed: complaint and duration, objective sign or vital sign in numbers,
  failed first-line treatment for N weeks, abnormal screening result, red flags, and for the sectors: SFDA indication
  match, culture / inflammatory markers, tooth / surface / percussion / caries depth / pocket depth / periapical
  finding, day-by-day acute need (IV medication, oxygen, unstable temperature, drain, awaiting a procedure). Each
  criterion: what counts as evidence, which document holds it, and its **source** (title, edition, section, date read).
- **Build:** tables `criteria_cards` + `criteria_card_versions` (shared library with tenant / payer overrides,
  versioned and approved like rules: draft -> approved -> active; author and clinical reviewer named); a generic card
  (the clinical triangle) for services with none, which is what `sufficiency` checks today.
- **Scope:** the top 30 service families by MN money (ranked from real post-billing denials when we have them; the PA
  file only as a first proxy: lumbar / cervical / knee MRI, CT head / abdomen, vitamin D, HbA1c, lipid profile, thyroid,
  biologics, IV antibiotics, physiotherapy, root canal, crowns, ICU and ward days...).

### C32. Choosing the card (S)
- `(service -> family via SBS / SFDA, diagnosis, payer) -> card version`; a payer override first, then the family card,
  then the generic triangle. The card used is shown and stored with the reading.

### C33. The crosswalk evaluator (L)
- Steps: **PHI scrubber** (C28) -> the record parts for the line (note, results, daily notes for denied days) + the
  card -> a **strong model** returns per criterion: met / not met / not found, with the verbatim quote and where it is
  -> the **deterministic verifier** checks every quote word for word and every number, date and code against the
  record (the existing verbatim machinery of `sufficiency`); a quote that fails is dropped and its criterion becomes
  "not found" (the model is not asked to rewrite it) -> the verdict by rule from the criteria, not by the model:
  **APPEAL_READY** (all required met), **ASK_DOCTOR** (one required criterion not found and the line is above the
  floor, C18), **VALID_DENIAL** (a required criterion contradicted, or not found below the floor) -> outputs: the
  crosswalk table + the 4-part justification in the payer's style (C19) + the Communication; or the one question; or
  the write-off recommendation with a prevention tag for the doctor's department.
- Without a model (or before the gate, C38): today's rules gate, marked "قرأته القواعد".

### C34. The claims physician's split screen (M)
- Right: the card as a checklist (✅ met + quote + page, ⚠️ not found), the draft below. Left: the original document with
  the quoted sentences highlighted (pdf.js text layer in the browser; text files and Word shown as text). Actions:
  approve the appeal, send the doctor link, confirm the write-off, add a payer-specific criterion (C36).

### C35. The doctor's 15-second link (extends C9) (M)
- Opens only for ASK_DOCTOR above the floor. Shows the minimal visit summary and **one** question built from the
  missing criterion, with **neutral options** (compliant-query practice, AHIMA / ACDIS): the finding as recorded / normal
  / not assessed at the visit / other (free text or voice); never a finding to agree to. The answer becomes a dated
  addendum (dictation verifier) or closes the line ("not assessed" -> VALID_DENIAL), with the "copy into the EMR" step.

### C36. Payer-specific criteria (S)
- The physician adds a payer condition to a card ("BUPA: vitamin D only with osteoporosis, CKD, malabsorption or a low
  calcium") with its source (the payer's remark, letter or circular), saved per organization and payer, shown in the
  crosswalk as "شرط شركة التأمين"; counted and reviewed like any card change.

### C37. The four sectors (with C25-C27)
- **Clinic / imaging / labs:** the triangle (duration, objective sign, failed first line or abnormal screen) + red flags.
- **Pharmacy:** SFDA indication match (needs the SFDA product information as a source), culture or fever + WBC / CRP for
  restricted antibiotics, quantity math (C25; the pack rule only once its text is found).
- **Dental:** tooth and surface, clinical findings, the periapical / bitewing report (C26).
- **Inpatient:** a day-by-day matrix for the denied days (C27).

### C38. Measured before it is trusted (M, needs a pilot hospital)
- A labelled set: **200 real MN-1-1 lines** with the record, each judged blind by a claims physician (appeal / ask /
  valid). Measures: verdict agreement, per criterion agreement, quotes failing the verifier (must be 0 in output),
  human edit distance (draft vs approved letter, logged), first-round overturn of crosswalk appeals vs the hospital's
  usual letters, per payer.
- **Release gate:** APPEAL_READY drafts are shown to customers only after agreement >= 90% on the set and zero
  unverified statements; until then the reviewer runs in shadow (its verdict stored, the rules gate shown).

## 4.2 Decisions for the owner

1. Cards written by a clinician we engage (a claims physician or medical advisor), in our own words with citations;
   no MCG / InterQual content; legal check of each source. [yes; who and the cost to decide]
2. Payer memory only from each organization's own data; the SGH file is not used for other customers. [yes]
3. The verdict comes from rules over the model's criterion findings, not from the model directly. [yes]
4. Release gate: 200 labelled real lines, >= 90% agreement, zero unverified statements; shadow mode until then. [yes]
5. The model and its hosting (C28) must be chosen before C33 starts. [open]
6. A pilot hospital for the labelled set: the first X-ray prospect with a claims physician. [yes]

## 4.3 Order

- **Now (no code):** find the clinician for the cards and the pilot hospital; pick the model and hosting (C28); legal
  check of sources.
- **Sprint 3:** C31 (first 10 cards) + C32 + C33 in shadow + C34 + C35 + C36.
- **Sprint 4:** cards to 30, C37 sectors as C25-C27 land, C38 measured, then the gate.

---

# Round 5: the requests and the doctors on the floor (2026-11-03)

Source: Argon's answer to point 5 (three request packets; a two-tier doctor workflow: the claims physician's workbench
and the treating doctor's phone card or printed round sheet). Status: for review. Refines C6, C9, C10, C34, C35.

## 5.0 Checked

| Expert said | Our reading | Consequence |
|---|---|---|
| The approvals packet covers BE-1-4 / BE-1-5 / **AD-2-5** / AD-2-6 | AD-2-5 is late submission (round 2) | the packet covers BE-1-4, BE-1-5, AD-2-6 |
| The fill sheet lists the 14 patients' names and national IDs | we never store names; member IDs are per-tenant HMACs | the sheet carries claim reference, **MRN**, service date, service, payer and an empty PreAuthRef column; to show MRNs we keep them **encrypted** (RCM_DATA_KEY), never names |
| Checkboxes of the findings that would justify the scan (thunderclap onset, focal deficit...) | a list of only the winning findings leads the doctor; compliant-query practice (AHIMA / ACDIS) asks for clinically reasonable, balanced options with "other" and "unable to determine" | each criterion is asked as a **balanced choice**: present / absent / not assessed at the visit (+ value where it is a number), plus other and voice; never a list of positives only |
| The addendum "conforms to NPHIES standards" | NPHIES does not define addenda; late entries follow the hospital's medical-records policy | the addendum is labelled as a late entry to the visit of <date>, signed <now>, written only from the doctor's choices and words |
| A 4-digit PIN per doctor | weak alone | PIN + lockout after 5 tries + 72 h expiry + single use + audit; a one-time code by SMS when a provider exists |
| Doctors answer in 5-7 days today, < 24 h with the link | unverified | baseline measured at the pilot |

## 5.1 The changes

### C39. Three request packets (refines C6 / C22) (M)
- **User sees:** a strip "نواقص تفتح لك مبالغ معلقة" with at most three packets, largest money first:
  1. **Approvals desk:** "BUPA approvals 10-22 Oct (± 48 h): unlocks 14 lines, SAR 28,400". Two ways: upload the PA
     export for that window (the approval finder, C7, links it), or **download the fill sheet** for those 14 lines, which
     the approvals clerk fills with the PreAuthRef and the specialist uploads back (each filled number becomes a
     correction, partial claims via Communication per C23).
  2. **Prices:** "MEDGULF price difference on 8 service codes (31 claims, SAR 19,200): enter the contract price of these
     8 codes" in a small table on screen (or upload a price sheet); saved to that payer's prices (visible only to
     finance / admin roles); produces the bulk price dispute for the 31 claims (C24).
  3. **Records:** the **MRN pull list** (per MRN: which document, which dates: "MRN 40912: orthopaedic clinic note
     14/10; MRN 51204: progress notes 18-19/10") + the **bulk drop zone** (C10).
- **Build:** `needs.py` groups needs into these three; the fill sheet round trip (export with a hidden line key, import
  that only accepts the key's lines); price entry into `kb_contract_prices` without a contract file.

### C40. MRN kept, encrypted (S)
- The mapper keeps MRN (and the visit / episode number) per claim encrypted at rest for the hospital's own lists,
  sheets and paper matching; member IDs stay HMACs for matching; names and national IDs are never stored.

### C41. The claims physician workbench, three lanes (M) (with C34)
- **10-second review:** APPEAL_READY lines in the split screen (crosswalk + draft / document with the quotes
  highlighted), one approve.
- **Doctor queries:** ASK_DOCTOR lines above the floor; per line "send link" or add to the doctor's **round sheet**.
- **Escalation bar:** hours left of the 15 days per line; a query unanswered 48 h turns red; one click makes the
  medical director's report: per department, pending queries, lines and money at risk.

### C42. The printed round sheet (M)
- One A4 per treating doctor with all his pending questions, the balanced choices as tick boxes, a QR code per question
  and a signature box; the coordinator photographs the signed sheet and uploads it; the platform reads the ticks per
  QR (OMR) and checks a signature is present; the claims physician confirms before the answers count.

### C43. The treating doctor's phone card (refines C35 / C9) (M)
- Header: sex, age, MRN, department, visit date, payer, the denied service and amount, the doctor's own short note of
  that visit. One question; per missing criterion the balanced choice (and a number box where the criterion is a value
  or a duration); voice or text; "none of these was assessed / present" closes the line. Approving writes the addendum
  from the doctor's choices and words only (template + the dictation verifier), shows "copy to the EMR", and moves the
  line to ready in the physician's lane.
- Security as in 5.0; the message that carries the link holds no patient data.

### C44. The doctors' directory (S)
- Table `clinicians` (organization, name, department, phone / email encrypted, preferred channel), filled the first
  time a link is sent for a doctor; sending is "copy link" first, WhatsApp / SMS / email later.

### C45. Measures (part of C12)
- Share of papers linked automatically in the drop zone; median doctor turnaround; the physician's review time per
  appeal.

## 5.2 Decisions for the owner

1. Three packets at most, largest money first. [yes]
2. Keep MRN encrypted for the hospital's own lists; never names or national IDs. [yes]
3. Balanced choices per criterion in the doctor's question instead of a list of findings. [yes]
4. The printed round sheet with QR + photo upload, alongside the link. [yes: senior doctors]
5. Escalation to the medical director after 48 h without an answer. [yes]

## 5.3 Order

C39 + C40 in sprint 2 (with C6 / C7 / C24); C41 + C43 + C44 in sprint 3 (with C34 / C35); C42 and the bulk drop zone
(C10) in sprint 4 with OCR.

---

# Round 6: what to ask a first hospital, and proving value in 30 days (2026-11-03)

Source: Argon's answer to point 6 (a zero-friction day-1 ask, three people, a four-week proof of value). Status: for
review. Mostly how we sell and run a pilot; the product changes it needs are C46-C51.

## 6.0 Checked against our own rules

| Expert said | Our rule or reading | Consequence |
|---|---|---|
| Day 1: the hospital hands over denial sheets, a remittance, a PA export and the 100 most expensive clinical PDFs; we run them in an isolated tenant | **real patient data only in the Kingdom** (the owner's standing rule, docs/service_review.md, docs/hosting_ksa.md); the dev and demo servers are outside it and hold synthetic data only | **no pilot with real data until a Kingdom-hosted environment exists** and a data processing agreement (PDPL) is signed with the hospital, not only an NDA. Until then: the free Denial X-ray (aggregates, no clinical text) |
| Ask only for the open month's PA export | the closed-month backtest's "approval existed one day apart" needs that month's approvals too | ask for both months' PA exports (the two payers only) |
| Week 1 report: "your team wrote off SAR 185,000, of which 42,000 had approvals..." | the backtest shows what was **actionable**, not what we **would have recovered** (no fake numbers, the owner's rule) | wording: "lines left unworked that had an approval / were under 150 SAR / ..." with money, never "we would have recovered" |
| Week 3: report which doctor and which registration clerk caused the most denials | personal performance data; our sheets hold no clerk names | by department / team by default; per doctor only for the medical director role; per clerk only if the sheet has it and the hospital asks |
| "The subscription is covered in one or two months" | a promise we cannot measure in advance | never said in sales; the scorecard shows only measured money |
| BUPA answers re-adjudications electronically in 5-7 working days | unverified; CHI-EXEC 90-14 gives payers 15 days | plan the live batch so its 15 days fit inside the 30, and lean on the backtest for the early proof |
| 100 clinical drafts approved by the physician in week 2 | the reviewer's release gate (C38) | in a pilot the reviewer runs **supervised**: every draft is labelled "مسودة تجريبية" and approved one by one; the physician's verdicts become the labelled set for C38 |

## 6.1 The changes

### C46. The closed-month backtest (M)
- **User sees:** upload last-but-one month's denial sheet + its final remittance / statement (+ that month's PA export);
  in minutes a report: per line what the team did (recovered / written off / not worked / lost on appeal) next to what
  Teriaq would have sorted it as; grouped "left on the table" categories with money: approval on file (± 48 h),
  under-150 lines not opened, price differences, MN with the evidence in the papers (when papers are given),
  deadlines missed.
- **Build:** remittance as a mapper profile (C2); line matching sheet -> remittance (claim + item, else claim + service +
  date + amount); the triage run blind (no outcomes visible to it); the report in the X-ray's style (EN/AR, printable),
  the line list only inside the hospital's tenant.

### C47. The pilot scorecard (M)
- **User sees:** per category (fast cash, clinical appeals, contract disputes): lines and SAR prepared, sent, answered,
  overturned; % answered inside the 15 days; staff hours saved (from C12's time logging); the backtest's baseline
  beside it. Only lines Teriaq prepared and the hospital sent are counted.

### C48. Payer answers come back in bulk (M)
- The next statement / remittance or the re-issued ClaimResponses uploaded; each line matched to the package or
  Communication we prepared; outcome overturned / partly / upheld per line (bulk version of
  `RecoveryService.record_response`). Feeds C14 (learned rates), C21, C47, C38.

### C49. Pilot workspace (S)
- A pilot organization with three people: claims / RCM manager (sees the scorecard), one claims physician, one desk
  specialist; portal output mode; only the two chosen payers; deletion of all uploaded data at the end unless they
  subscribe (written in the agreement).

### C50. The prevention report by owner (S)
- By department and team (registration, approvals, coding, documentation, billing); by doctor only for the medical
  director role; with the money and the top reasons per owner.

### C51. The supervised reviewer in a pilot (S)
- A tenant flag `reviewer: supervised`: APPEAL_READY drafts shown as "مسودة تجريبية", each needs the physician's
  approval; his verdict on each line (agree / ask / valid) is stored as a label for C38.

## 6.2 What has to exist before the first real pilot (not code)

1. **A Kingdom-hosted environment** for that hospital's data (docs/hosting_ksa.md has the options and costs; nothing
   provisioned) and the model choice that fits it (C28).
2. **Paperwork:** NDA + data processing agreement (purpose, retention, deletion, sub-processors, breach notice).
3. **The product:** sprints 1-3 (the mapper, the two queues, no-cancel rule, request packets, approval finder, the
   physician workbench, the supervised reviewer) and C46-C49.
4. **A clinician** for the first cards (round 4).

## 6.3 Decisions for the owner

1. The day-1 ask is Argon's list (two payers, closed + open month, PA exports for both months, the 100 PDFs later), after
   the DPA. [yes]
2. No real-data pilot before Kingdom hosting; the free X-ray stays the way in until then. [yes: your standing rule]
3. The backtest says "actionable", never "we would have recovered". [yes]
4. Per-person prevention reports only for the medical director. [yes]
5. Pilot drafts supervised; the pilot builds the labelled set. [yes]

## 6.4 Order

C46 + C48 in sprint 2 (the backtest is also a strong sales tool on its own, and needs no clinical data); C47 + C49 +
C50 + C51 in sprint 3; the pilot after sprint 3 and the hosting.

---

# Round 7: selling it (2026-11-03)

Source: Argon's answer to point 7 (the promise, who buys and who blocks per segment, pricing, the CFO's four triggers,
a CFO report inside the product). Status: for review. The marketing side goes to marketing/02_strategy.md once agreed.

## 7.0 Checked against our rules

| Expert said | Our rule | Consequence |
|---|---|---|
| The promise ends "... then we recover it for you in the open batch before the 15 days" | no outcome promises; the payer decides | "... then we **prepare** every recoverable line of your open batch before the 15 days end" |
| Hooks: 95%+ answered before the deadline; MN-1-1 acceptance up 20-30 points; one specialist does the work of four | only measured numbers in marketing (the campaign's rule) | 95% is a target we can show per customer (C47); the other two are not said until a pilot measures them |
| PDPL: de-identification + tenant isolation lets legal sign "without hesitation" | buyers expect in-Kingdom hosting; we never claim it until true | the trigger is real only after Kingdom hosting (round 6); de-identification is an extra layer, not the answer |
| RCM firms: a white-label partner license with sub-tenants | "never claim white label" (campaign rule): not built | the partner workspace (C56) first; white label only when built |
| A backtest report in 48 hours from a closed month | needs line-level real data | after Kingdom hosting and the DPA; until then the X-ray (aggregates) |
| Prices: hospitals 12-25k SAR / month or 7.5k + 5% over the historical baseline; polyclinics 2.5-5k; RCM firms per sub-tenant or 1.5-2 SAR per prepared denied line | the owner sets prices (price book, offers) | inputs for the owner's decision; a success fee needs a measured baseline (C46) and verified recovery (C48) |

## 7.1 The changes

### C52. The executive report (M)
- Two pages, monthly, EN/AR, one click: page 1 for finance (total denied; prepared before the deadline; fast cash;
  clinical appeals; contract disputes per payer; the money states of C53); page 2 for the medical director and the
  insurance manager ("where it starts" by team and service; top doctors by MN denials **only in the medical director's
  copy**, C50).

### C53. Money states never mixed (S, an invariant)
- Every screen, export and report keeps apart: **prepared**, **submitted** (sent by the hospital), **verified
  recovered** (paid per the payer's answer or remittance, C48 only), **written off** (decided, C15), **lapsed**
  (deadline passed unworked). Nothing is called recovered without a payer answer. A test over the report builders.

### C54. Patterns turned into action (M)
- Clusters of the same payer x service x diagnosis x code above a threshold ("47 times this month, SAR 38,000") become a
  suggested bulk dispute (C24) or a **prevention rule candidate** for Claim Check / the Auditor, measured through the
  rules engine (history test, precision) before it is switched on.

### C55. Prices the owner can sell (S)
- The price book gains plan shapes: base + success fee over the measured baseline (hospitals), flat monthly
  (polyclinics), per client or per prepared line (RCM firms); a monthly success-fee statement from C46 + C48 only.

### C56. The RCM partner workspace (L, was C13)
- A company account over its client organizations (one tenant each, the company's staff with access per client), a
  client switcher, per-client output mode and success-fee statements.

### C57. Business measures in the owner console (S)
- Time to first value (agreement -> backtest delivered), pilot-to-paid conversion, per customer.

## 7.2 Decisions for the owner

1. The promise as rewritten ("prepare", not "recover"); only measured numbers in marketing. [yes]
2. Prices: Argon's ranges as input; the owner decides. [open]
3. Success fee only over a measured baseline with verified recovery. [yes]
4. The RCM partner workspace after the first hospital; no white-label claim before it exists. [yes]
5. The money states (C53) as a hard rule in every report. [yes]

---

# Build log (sprints 1-2, started 2026-11-03)

- **C23 + backlog #1 done.** `CaseView.paid_items`; new action `correct` (types.py) made by the Investigator for NPHIES
  error codes (fix and resend, never a cancel) and the coder's codes (AD-1-1..4, SE-1-7, CV-1-3); `Investigator._no_cancel`
  turns any cancel route into a re-adjudication Communication when an item of the claim was paid (`corrections.no_cancel`);
  the verifier holds back any cancel on a paid claim (hard block); `sheet.py` says "Do not cancel" and puts the correction
  in the Communication; triage reads everything from the finding (one rule source, so the list and the package agree);
  stage 2's approval notice (`triage.correction`) follows the same rule; the simulated payer accepts a Communication for
  a partly paid claim's missing approval. Evaluation unchanged (standard 100.0% / 99.8%, hard 96.5% / 82.1%, 0 invented).
- **#12 done.** SAMPLE-27 is a partial approval (1 of 3 sessions paid, SAR 500 at stake); new cases SAMPLE-30 (approval
  missing on a partly paid claim) and SAMPLE-31 (coding fix on a partly paid claim), both ready by Communication.
- **#2 done.** The payer's request survives the paper (`_uploaded` keeps ROUTE_INFORMATION for MN too); the sheet says
  what to do when the request came only in a remark (no CommunicationRequest id for basedOn).
- **C14, C15, C16, C5, C22, #13, #15, #5, #10 done.** `priority.py` (expected = at stake x chance with its basis
  agent / prior / measured / closed; score = expected x urgency of the 15 days; sorts); triage rows carry `queue`
  (specialist | physician), `small`, `partly_paid`, `state`, `chance`, `basis`, `expected`, `score`; views ready /
  document / writeoff / patient / review / done (`triage.view_of`); CV-1-8 -> patient accounts (`patient_collection`);
  the emergency guard (an emergency visit's CV/MN close goes to review); table `recovery_line_states` (alembic 0026) with
  `POST /v1/recovery/lines/{writeoff|patient|reopen}` and `POST /v1/recovery/batch/{prepare|approve}` (approver routes in
  `roles.TOP_ROUTES`, four eyes respected); `GET/PUT /v1/me/payers` (`user_accounts.payers`); settings small_sar /
  output (`PUT /v1/admin/settings/recovery`); the screen: two queues, view tabs, sortable headers, "my payers", batch
  bars, owner instead of deadline on decided views; the package drawer leads with "what to do now" and hides Approve when
  nothing is sent; the integration notes are folded. Test set 33 cases then (new: limit exhausted, emergency not covered).
- **C2 + C29 + C40 done (rules part).** `rcm/claims/mapping.py`: header synonyms EN/AR (camelCase split, Arabic letters
  unified), close spellings proposed as guesses, date order read from the values (`ambiguous` asks, a mix is refused),
  outcome from a status word or billed vs approved, NPHIES codes taken out of a reason text, encounter words, name /
  phone columns dropped before anything; `POST /v1/claims/upload/preview` (nothing stored, identifiers masked) and the
  upload with `fields` / `date_order` / `profile_name`, else a saved layout (`upload_profiles`), else the proposal when
  sure, else 422 `mapping_needed` (naming missing columns); `Claim.identifiers` (MRN, visit; encrypted) and
  `ClaimItem.details` (days_supply, tooth, surface, admission / discharge dates). Web: `ColumnMapper` inside the upload
  box. Not done: a model proposing headers (rules only; no header has gone to a model).
- **C3 done (rules part).** `intake.read_code`: the official wording without its code, then new phrase rules (limit
  exhausted, invalid authref, approval already exists, too frequent, refill too soon, not SFDA, out of network, urgency,
  pre-existing, not performed, unjustified / NJ / not indicated, not entitled). On the real PA export's uncoded denials:
  read 27.5% -> 39.3% (48% of the remarks with words; the rest is noise such as "#", "CASH", single letters). The
  official-wording match on 40,000 real coded lines with the code removed: 98.8% exact, 100% family. The free-text
  phrases have no labelled set yet. Web: a "from the words" badge on derived codes.
- **C11 done.** Organization setting `output` portal | fhir and `attachment_mb` (default 5); the uploaded paper's own
  file kept encrypted (`<data_dir>/papers/`, removed with its claim); `GET /v1/recovery/claims/{ref}/items/{seq}/paper.pdf`
  (`pdfout.merged`: an English cover with the justification and quotes, then the PDF's own pages or Latin text pages;
  an Arabic paper is attached as its own file; above the limit only the quoted pages; header X-Teriaq-Notes); the line
  drawer offers it in portal mode and puts the Communication under "for your integration team"; admin settings page.
- **Sprint 1 checked:** ruff and mypy clean; web 227 tests; the screens in headless Chrome (AR/EN, 1440/390): no
  sideways overflow, no console error. Fixed from the look: the row action label shortened (it was clipped), a queue opens
  on its first view with lines.

## Sprint 2 (2026-11-03)

- **C7 done.** `Toolbox.find_approvals(..., line=)` also offers approvals of the same member and payer issued up to 2
  days after the service (`near_date`: an approval issued after midnight for the evening's emergency visit), never
  attached by itself: the line drawer shows the candidate beside the line and a person confirms it
  (`POST /v1/recovery/claims/{ref}/items/{seq}/approval`, table `approval_links`); the Investigator then answers with
  the confirmed approval (`_confirm_approval`). BE-1-5 names the services the approval covered. New case SAMPLE-33 (approval after midnight).
- **C39 done (replaces C6).** `recovery_agent/needs.py`: at most three packets, most money first, each saying what it
  unlocks: the **approvals desk** (missing-approval lines per payer and dates +-2 days; the payer's approvals export
  for that window, or the **fill sheet** of those lines only, whose filled numbers come back as approvals:
  `GET /v1/recovery/needs/approvals.xlsx`, `POST /v1/recovery/needs/approvals`, only the sheet's own lines accepted),
  **prices** (only the denied codes' agreed prices, typed on screen, `POST /v1/recovery/needs/prices` into a
  `PRICES-<payer>` price list when no contract covers the date; a contract is confidential, nobody sends all of it),
  **medical records** (the pull list by MRN: which paper of which visit, `GET /v1/recovery/needs/records.xlsx`).
  Web `NeedsStrip`. The approvals and coverage files stay optional in the intake. Not built: the registration
  (eligibility) card and the tables of benefits (C20, below), the bulk drop zone for papers (C10, sprint 3).
- **C17 done.** BE-1-2 asks for the proof of service; CV-3-2 / CV-4-8 ask the record one question (a dose change, a
  new indication or an acute event since the last service: the gate's new criterion `change`, negation-aware); CV-1-5
  asks for the emergency triage record (vital signs or red flags, and the presenting complaint); CV-1-1 out of network
  is not recoverable (close) unless a paper says otherwise. New cases SAMPLE-35 (urgency) and SAMPLE-36 (out of
  network); too-frequent (SAMPLE-28) became a document case with its papers, refill-too-soon (SAMPLE-29) a close.
- **C18 done.** `MN_FLOOR` 100 SAR (organization setting `mn_floor`): a medical-necessity line under it is never sent
  to a doctor; with a recorded diagnosis or chronic condition on the claim it is appealed, else it goes to write-off
  with the reason on the line. Evaluation: standard world unchanged (100.0%); hard world 96.5% -> 95.9% (SAR 579 of
  small MN lines left to write-off: the trade-off the floor is for); zero invented statements. Case SAMPLE-37 (a cheap lab).
- **C48 + C53 + C14 (measured part) done.** `recovery_agent/outcomes.py`: the payers' answers in bulk (upload kind
  `responses` through the column mapper; each answered line of a sent claim becomes its next round; claims nothing was
  sent for are counted, not guessed); the money states never mixed (prepared / submitted / recovered only from a
  payer's later answer / written off / patient accounts / lapsed), shown as one sentence over the list; learned chances
  per payer and code as a Wilson lower bound once there are 10 answers (basis `measured` on the line).
- **C24 done (Excel part).** `GET /v1/recovery/settlement.xlsx?payer=&lang=`: per payer, the lines whose last appeal
  was not paid, with the first code, what is still denied (argued less what the answer newly paid), rounds, our last
  answer and the payer's. Not built: the line state `joint_committee`, the PDF dossier and a `finance` approval role.
- **C46 done.** `recovery_agent/backtest.py` + `POST /v1/recovery/backtest` + `ml/backtest.py`: a closed month's denial
  sheet and its final settlement (and optionally the approvals) read through the column mapper into a private
  in-memory database (nothing stored), triaged blind, and set beside what the team got back: what was left that was
  actionable (approval on file, coding fix, price difference, small lines, clinical lines one named paper answers,
  other ready lines) and, honestly, the lines the triage would have closed that the team got paid. Never "would have
  recovered". Web: a folded box in the intake; the result as a workbook (EN/AR).
- **C1 done (generator part).** `WorldConfig.profile = "post_billing"` (`ml/build_world.py --post-billing`):
  mechanisms reweighted toward approval mismatch, contract price, missing documents, coding and eligibility, MN scaled
  down; it builds and passes `check_world`. Not calibrated: no hospital's post-billing mix has been seen (the ask stays
  in docs/data_requests.md). Test set now 37 cases (38 claims with a companion, 41 lines, 26 papers; `bench --export`).
- **C20 deferred.** A table-of-benefits request is worth building only with a table upload to read limits from; CV-3-x
  lines follow C17 meanwhile.
- **Sprint 2 checked:** ruff and mypy clean (226 files); web 228 tests, tsc and both builds clean; the screens in
  headless Chrome (AR/EN, 1440/390): no sideways overflow, no console error. Fixed from the look: the approvals window
  jumbled in Arabic (now one sentence "from ... to ..."), the price box spilled out of its card and vanished on a phone
  (the price table has its own styles).

## Sprint 3: people (2026-11-03)

- **C8 done.** Denial Recovery's roles are viewer < preparer < **physician** < approver; the deciding routes (approve /
  reject a package, write off, batch approve, take a doctor's addendum, approve a card) reach the physician's level and
  then check the **desk** of what is decided (`roles.desks`, `access.desks_of`; 403 `desk_role`): a clinical appeal
  (an appeal on an MN / SE code, `service.package_desk`) is the claims physician's, the rest the approver's; an
  administrator decides both, an account made before service roles keeps its old meaning. `user_accounts.departments`
  + `GET/PUT /v1/me/departments`: "mine" keeps the person's payers and departments. Template `claims_physician`.
- **C41 + C34 done.** The physician's queue has three lanes: ready to appeal, needs the treating doctor (with each
  question's state and hours), and the **escalation bar** (`view=escalation`: due within three days, or a doctor
  unanswered for 48 hours; least time left first; `summary.escalation`), with the **medical director's report**
  (`GET /v1/recovery/queries.xlsx`: per department questions waiting, unanswered 48 h, lines and money at risk). The line
  drawer opens wide for a clinical line: the paper's text with the quoted sentences marked beside the card's checklist
  (`GET .../items/{seq}/paper`; the reading also answers its paper's text), one approve (prepare + approve), "the
  denial is right" (`POST /v1/recovery/lines/valid`), ask the doctor, a payer's condition. Not built: a PDF page view
  with highlights (pdf.js); the text view serves the same purpose.
- **C9 + C35 + C43 + C44 done.** `recovery_agent/links.py` + `desk.py`: a question per line, made by the claims physician
  (`POST .../items/{seq}/links`): the token and a 6-digit PIN answered once and kept only as HMACs, 72 hours, five
  wrong PINs lock it, single answer, audited; the message to send carries no patient data. The doctor's page
  (`/ask/:token`, no sign-in; `GET /v1/ask/{token}`, `POST /open`, `POST /answer`, rate-limited per address) shows the
  minimum of the visit (sex, age, record number, department, date, payer, service, amount, the doctor's own short note)
  and one question per missing criterion with **balanced choices** (present with the finding in the doctor's words and
  a value where it is a measure / assessed and absent / not assessed / other) and "none of this was assessed". The answer
  becomes a **late entry** written from the doctor's words only (`links.addendum`, checked by `links.unsupported`); the
  physician takes it only after ticking "copied into the medical record" (`POST /v1/recovery/links/{id}/take`, 422
  `emr_required`), and it is read with the line's paper like any paper; "not assessed" is confirmed as a right denial
  (`/close`, written off with that reason). The doctors' directory (`clinicians`, contact encrypted) fills itself from
  the claim's treating doctor (new optional sheet columns: doctor, sex, age, kept encrypted with the MRN). In prod a link
  needs RCM_DATA_KEY (the card is encrypted). Sending by WhatsApp / SMS: later (a provider and sender registration).
  The printed round sheet (C42): sprint 4.
- **C27 done.** `recovery_agent/days.py`: a cut of ward / ICU days in an inpatient stay asks only for the notes of the
  denied days (the last days of the stay; `DocRequest.days`, doc type `daily_notes`), finds each day by its date or its
  number in the stay, and needs for each a sentence of that day showing acute care (IV medicines, oxygen, fever or
  unstable vital signs, a drain, monitoring, waiting for a procedure; negation-aware, "afebrile" is not a fever); the
  justification goes day by day with each day's amount; the documentation query names the open days. New bench case
  SAMPLE-38 (two of five ward days cut) with a paper that answers and one that does not.
- **C31 + C32 + C36 done (machinery; the cards need a clinician).** Tables `criteria_cards` + `criteria_card_versions`
  (shared library or an organization's own; draft -> approved with a named clinician and its sources -> active, a newer
  active retires the older) and `payer_criteria`. Ten **draft** cards seeded at start (`cards.DRAFTS`: lumbar, cervical
  and knee MRI, CT head and abdomen, vitamin D, HbA1c, lipids, thyroid, physiotherapy), written from general practice in
  our own words, **with no sources and never used for what the hospital sees** until a clinician approves them. Card
  choice: the organization's card, then the library's, then the generic triangle (the router's request). An active card
  is the standard the paper is read against. Payer conditions (a diagnosis condition checked against the claim's codes,
  or a note to check by hand) with their source. Web: "Criteria cards" tab. Owner-side editing of shared cards goes
  through the platform organization's admin.
- **C33 + C28 done (shadow).** `recovery_agent/reviewer.py`: each clinical reading gets the card's **crosswalk** (each
  criterion met with its quote, contradicted, or not found; diagnosis criteria from the claim) and a **verdict by rule**
  (all groups met -> appeal ready; a group contradicted -> valid denial; else ask the doctor above the MN floor). The
  model path: `recovery_agent/phi.py` scrubs the record first (IDs, phones, e-mails, the record and visit numbers,
  labelled names, courtesy-title names; dates shifted per case; ages to five-year bands; put back in one pass), the model
  returns per criterion a status and a quote, a quote not in the scrubbed record word for word is dropped (the criterion
  becomes not found), the verdict stays the rules'. It runs in the background after a kept reading, only when the owner
  switches `RCM_RECOVERY_REVIEWER=on` with a hosted strong model (`factory.reviewer_client`; a small local model never
  reviews necessity). **Off by default**: decision 18 (the model and where it runs) is still open.
- **C51 + C38 measure done.** Organization setting `reviewer`: shadow (default) or supervised; in a supervised pilot the
  reviewer's verdict is shown as a trial draft and the physician's verdict (agree / ask / valid) is kept as a label
  (`reviewer_labels`, `POST .../label`); agreement is reported in the scorecard. The release gate (200 real labelled
  lines, >= 90% agreement) needs a pilot hospital.
- **C47 + C12 / C45 done.** `GET /v1/recovery/scorecard`: per category (fast cash, clinical appeals, contract disputes)
  lines and SAR prepared, sent, answered, won (only from payers' later answers), the share sent inside the 15 days; the
  median time to approve a package and the physician's; doctors asked / answered / within 48 h and their median time;
  money from small lines; the reviewer's agreement; the validation month and its baseline. Not built: staff hours saved
  (needs time logging per line).
- **C50 done.** `GET /v1/recovery/prevention?by=team|department|doctor` + `.xlsx`: where denials start, money and the
  first codes; by treating doctor only for the claims physicians and the administrator. Web: "Report" tab.
- **C49 done.** The owner console's "Validation month" tab: the payers worked and the dates (`PUT/GET/DELETE
  /v1/owner/tenants/{id}/pilot`; the triage then shows only those payers), the backtest's totals saved as the baseline
  (`POST /v1/recovery/backtest` with `baseline`, administrator, aggregates only), and at the end the deletion of all the
  organization uploaded for Denial Recovery (`POST .../pilot/purge`, the organization's id typed to confirm).
- **Sprint 3 checked:** alembic 0027 (up, down to 0026, up on a fresh database); ruff and mypy clean (233 files); Python
  1275 passed, 2 skipped, then the desk tests again after the last fixes; web 235 tests (new: desk.test.tsx), tsc and
  both builds clean; the screens in headless Chrome against a QA organization (AR/EN, 1440/390: the lanes, escalation,
  the split screen, the stay days, the cards, the report, the doctor's page): no sideways overflow, no console error.
  Fixed from the look: the cards showed criterion keys instead of their names, the report's figures ran together, a
  payer's condition named the payer in Latin on the Arabic screen, a long question title crossed its box's border.

## Sprint 4, first part: scans, the specialty paths and thirty cards (2026-11-04)

Built by Claude after the outside agent's attempt was reviewed and not applied (a one-file installer outside git: a
claimed bug that did not exist, an OMR that took the answers as input, OCR that hid a missing engine, sources it could
not have opened, new criterion types the readers could not read). Its family list and some card wording were kept.

- **Backlog #8 done (OCR).** `rcm/recovery_agent/ocr.py`: Tesseract with Arabic and English (`ara+eng`) on an image or
  each page of a PDF without a text layer (pypdfium2 at 300 dpi, the first 10 pages), words grouped back into the
  engine's lines, the mean word confidence by length. Under 75 the scan is refused with a request for a clearer copy
  (EN/AR, the confidence named); a server without the engine says so instead of calling the scan blank; `RCM_OCR=off`.
  `extract.read` returns the sections and `scan` (engine, languages, confidence, pages); the reading keeps `scan` and the
  drawer says the quotes were read by machine (compare with the original). The image upload is offered on the paper
  card. Measured on synthetic pages (Chrome-printed note, rasterised): clean scan 95, mild blur 87 (one Arabic word
  misread), stronger blur 39 (refused), a noisy phone-like photo 42 (refused), the bench's empty scan 0 (refused).
  `ocr` extra (pytesseract, pypdfium2, Pillow); the API image installs tesseract-ocr(-ara, -eng); CI too, where the real
  engine test runs (`tests/data/ocr/clinic_note_scan.png`, synthetic). Also from it: printed PDFs give their letters
  back (NFKC: Arabic presentation forms and ligatures such as "ﬂ", which hid "dorsiflexion"), and an Arabic line's stop
  that a PDF puts at the line's start goes back to its end.
- **C26 done (dental).** Kind `dental` (SBS chapter 6, or the name / category); a dental medical-necessity denial asks
  for the dental chart (or the tooth's X-ray report): groups the tooth by its number (FDI, "36 MOD", "LL6", Arabic) and
  a finding on it (caries depth, pulpitis, percussion, periapical lesion, pocket depth, fracture, a tooth after root
  canal), negation-aware. Doc type `dental_chart`; BE-1-2 on a dental line asks for it too.
- **C25 done, SFDA as a seam.** A reserve antibiotic (carbapenems, glycopeptides, linezolid, colistin, tigecycline,
  piperacillin-tazobactam ...) asks for proof of infection (a culture that grew, raised WBC / CRP / procalcitonin,
  sepsis; a fever alone is not), inpatient too. `pharmacy.py`: the sig read from the prescription (dose, times a day,
  days; English and Arabic) and what it covers; CV-4-3 asks for the prescription and the reading says covered / more
  than prescribed (then not enough) with the sentence; a medicine line shows units a day from the sheet's days' supply;
  CV-4-10 shows the SFDA answer, today "not checked: the list is not loaded" (`SfdaSource`, `NotConfigured`).
- **C27 extended (ICU days).** An ICU / CCU / HDU day cut is argued only by intensive care that day (a vasopressor or
  inotrope, ventilation, BiPAP / high-flow, a titrated infusion, hourly neuro checks ...), not by ward care; its question
  to the doctor and its late entry say intensive care. "off inotropes" / "weaned off oxygen" now read as stopped.
- **C31: thirty draft cards.** Twenty more, written as a claims physician reads a denied line: biologics, IV antibiotics,
  root canal, crowns, ICU days, ward days, MRI brain and shoulder, CT chest, abdominal ultrasound, echocardiography,
  upper endoscopy, colonoscopy, sleep study, nerve conduction, Holter, iron studies, vitamin B12, PSA, allergy tests.
  Each criterion is of a kind the readers find (new: tooth, dental_finding, infection, icu_care; acute_day moved into
  the readers); `match` gained `none` (a neighbour: "CROWN LENGTHENING"); judgement thresholds are written as the
  reviewing clinician's to set. **No sources yet**: they are cited by the clinician who approves (decision 17). The
  seeder now adds a new draft version when the library's own draft changed; an approved or active version, an
  organization's card and a payer's condition are never touched. Drafts are still never the standard a hospital sees.
- **Bench:** 40 cases and 32 papers (+ dental, + reserve antibiotic, each with a paper that answers and one that does not), a blurred
  phone photo of a note (refused).

## Sprint 4, second part (2026-11-04)

- **C10 done (the bulk drop).** `bulk.py` + `TriageService.waiting / read_drop` + `POST /v1/recovery/papers/bulk` (202, a
  background job; `GET .../bulk/{job}`, the organization's own only). Files or zips (200 papers, 150 MB, the zip guard):
  each paper matched by the claim number in its name or text (the paper's type picks between lines of one claim; a short
  number counts only in the file name), else the file number with the visit date; sure -> read through stage 2; several
  lines -> the person picks (the browser re-sends the file); none -> unmatched. No clinical text in the result, never
  the file number. Bench folder dropped as one zip: 33 papers, 20 read on their lines, 0 ambiguous, 0 unmatched, 2
  unreadable (the scans), 11 already answered by an earlier paper. Web `BulkDrop` on the denied lines.
- **C42 done (the round sheet).** `rounds.py`: a sheet per treating doctor of their open link questions (printable A4,
  AR/EN; `GET /v1/recovery/rounds`, `/rounds/{clinician}/sheet`), a QR per question holding only the link and number with
  a keyed signature (another organization's or a made-up code is ignored), four tick boxes and a signed box. The photo
  (`POST /v1/recovery/rounds/read`, not kept) is read with OpenCV: both QR detectors (Aruco first), then the printed
  boxes found in the photo and snapped to where each code says they are (the code's four orientations tried; spacing
  measured box to box; one hidden box placed from its neighbours); a tick is enough ink, clearly more than the row's
  other boxes, else "unclear". Measured on 11 synthetic filled sheets (tilted -12 to +12 degrees, sideways, upside down,
  shrunk, JPEG): 11/11 exact, no wrong answer. The physician confirms each question and types the doctor's words
  (`POST /v1/recovery/links/{id}/sheet-answer`, only a signed sheet); the late entry still waits for "copied into the
  record". `opencv-python-headless` joins the `ocr` extra. Web `RoundSheet` on the physician's lane.
- **Backlog 16 done (talking to the agent; the style guide).** `chat.py`: commands by the rules (remove point n with its
  evidence line and markers; remove the lines about something), questions answered from the package's evidence with
  its number or "not found", anything else reworded by the model in the background (`factory.model_clients`, Qwen
  today); every change is a proposal applied only by the person and checked again by `verify.supported`; only a draft
  changes; the agent's first wording kept as `letter_*_agent`. `style.py`: the organization's guide (salutation,
  closing, lines to leave out for all payers or one; no digits), versions draft -> active by the administrator,
  applied to new packages; suggestions = a line removed from three letters to one payer. Routes `/packages/{id}/chat`,
  `/chat/{id}/apply|dismiss`, `/recovery/style` (+ `/activate`). Web: `PackageChat` replaces the review note;
  "Letter style" tab (`StylePanel`). Tables `recovery_chats` (encrypted), `style_guides`.
- **C24 rest done.** `settlement.py`: the joint committee's outcome per line (paid / closed / to the CHI center; settled
  lines leave the dossier), the approval per payer by the administrator or a recovery approver (holds only for the lines
  approved), the dossier as a printable page (AR/EN, "draft" until approved). Routes `/recovery/settlement`,
  `/committee`, `/approve`, `/dossier`. Web `SettlementPanel` under Report (the workbook download too).
- **C20 + C6 rest done.** `benefits.py`: tables of benefits per payer and class (Excel / CSV), the rows naming the
  service shown on CV-1-8 / CV-3-x lines; asked only from payers whose limit denials reach SAR 5,000 with no table;
  the registration card (eligibility reasons per payer with what the front desk checks; aggregates only). Table
  `benefit_tables`. Web `CoverageStrip` + the drawer's rows.
- **C34 rest done.** `GET .../items/{seq}/paper/original` (the kept PDF) and web `PdfPages` (pdf.js loaded only when the
  page view opens, the quoted text items marked on the page; the text view stays the fallback).
- **C47 staff time done.** `work_events` (opened from the drawer, approved / sent on the server; times and ids only);
  the scorecard's `staff`: hours from a claim's first opening to its approval (at most 2 hours a claim) and hours per
  SAR 1,000 recovered, with the method beside it.
- **C52 + C54 done.** `/recovery/executive` (one printable page for the finance director, measured numbers only);
  `/recovery/patterns/act` (a payer and reason's ready lines prepared at once; each package still approved by a person).
- **C19 partly.** Letters follow the organization's guide per payer and the guide learns from edits; choosing a payer's
  style from the organization's won appeals is not built (needs answered appeals to learn from).
- Alembic 0028 (the four tables), up / down / up checked.
