# Denial Recovery: changes to make (backlog)

Claude's working list for the recovery agent and its intake. The owner is testing the service and will add more; each
item says what is wrong, where, and the agreed (or proposed) fix. Nothing here is built yet unless marked **done**.
Keep items short; move an item to "Done" with the date and commit when it ships.

How to see each one: the test folder `data/samples/recovery/` (`python -m rcm.recovery_agent.evaluation.bench
--export data/samples/recovery`), uploaded into a test organization on the app server (README in the folder).

The whole service is under redesign: [recovery_redesign.md](recovery_redesign.md) maps every item below into the
proposed shape (section 7). Agree the shape before building items one by one.

## Open

### 1. "Ready" lines whose fix is a correction open a package that says "a person decides" (found 2026-11-03)

- **Seen:** SAMPLE-04 (CV-1-3) is in "جاهز فورًا بدون مرفقات" with pathway "إلغاء (WI) ومطالبة جديدة"; its button
  "اعتماد التصحيح / المذكرة" opens a package with "يقرره موظف: لا توجد خطة عمل للرمز CV-1-3 بعد", no letter, 0
  evidence. The coder's instructions never show. Same for SAMPLE-01 (NPHIES error 273, fix_resend), SAMPLE-02
  (AD-1-2), SAMPLE-03 (SE-1-7). SAMPLE-08 (ask the reason) is fine: the agent has a playbook for it.
- **Worse for SE-1-7 (SAMPLE-03, seen 2026-11-03):** the package is not "a person decides" but a wrong ask: "يحتاج
  توثيق الطبيب ... قدّم ملاحظات الطبيب في الزيارة", because the generic SE playbook treats every SE code as missing
  clinical documentation. SE-1-7 is the diagnosis type (principal / secondary) on the claim: a coder's field, no doctor.
  The fix below must take SE-1-7 out of the generic SE playbook.
- **Why:** two sources of truth. `triage.classify` ([triage.py](../src/rcm/recovery_agent/triage.py), `CODING`,
  the SE-1-7 / CV-1-3 branches, numeric NPHIES errors) overrides the Investigator's `ACTION_REVIEW` finding and writes
  `fix_en/ar`; the Investigator ([playbooks.py](../src/rcm/recovery_agent/playbooks.py) line ~107, "no playbook for")
  has no playbook for these codes, so `PlaybookAgent` builds a review package. The row button
  (`TriagePanel.tsx`, `bucket === "ready"` -> `onPackage`) always opens the PackageDrawer.
- **Proposed fix:** move these rules into the Investigator as playbooks (a correction finding: action fix / route
  corrected, the coder's task EN/AR, no letter) so triage only reads the finding; the package then shows the coder's
  task, the NPHIES sheet (cancel WI, new claim related to the original as "prior"; for an NPHIES error: fix the field
  and resend, no cancel) and "no letter is sent: a corrected claim is"; approving it = approving the correction. Check
  `verify.py` and `sheet.py` accept a package with no letter. Test: every line triage puts in `ready` gets a package
  whose action and pathway agree with the triage (run over the bench cases).

### 2. The payer's request for a paper is lost once the paper is read (found 2026-11-03)

- **Seen:** SAMPLE-19 (remark "Please attach the ECG report. (COMM REQ)"): before the paper the pathway is
  `information_submission` ("Communication ردًا على طلب شركة التأمين"); after a sufficient paper it is `re_adjudication`.
- **Why:** triage reads the payer's ask from the remark (`router.named_by_payer`), but `_documents` / `_uploaded`
  choose the route from `info_request` only, which a CSV upload never fills (NPHIES imports do, from the
  CommunicationRequest). Present in the sandbox too (write_bench sets `info_request=None`), unseen there because the
  sandbox keeps no reading.
- **Proposed fix:** one rule for "the payer asked": `info_request` or a remark that names a paper / says COMM REQ, used
  by triage and by the agent alike. Without a CommunicationRequest id the Communication cannot carry `basedOn`: say so
  in the sheet (answer it on the payer's request in the portal).

### 3. No way to put a document on a claim's file from the platform (found 2026-11-03)

- **Seen:** SAMPLE-07 (MN-1-1, the visit note already on file in the sandbox) arrives as "needs one paper" in a real
  tenant: `POST /v1/claims/{ref}/documents` exists, but no screen calls it. Worked around in the test folder by
  shipping the note as a paper.
- **To decide with the owner:** a "documents" upload (one file per claim, or a zip named by claim) in the Recovery
  intake, or leave it to the per-line paper upload.

### 4. Arabic justification wraps a Latin file name at its hyphen (seen 2026-11-03, minor)

- "operative-" / "report.pdf" split across lines inside the Arabic justification text. Isolate file names with
  FSI/PDI like `router.iso` does for service names.

### 5. The package screen does not tell the person what to do (raised by the owner 2026-11-03)

- **Seen (SAMPLE-03 package):** "الجولة 1", "المتوقع 0", "الأدلة (0)", "لا يُرسل شيء" and a task for the treating
  doctor, then Approve / Reject / Prepare again. A reader (and a doctor who opens it) cannot tell: is this for me, what
  do I do now, what happens when I approve. Approving a package that sends nothing changes nothing visible.
- **Why:** the drawer shows the agent's internals (round, expected money, evidence count) in the agent's order; the
  person's next step is buried. A task "for the treating doctor" is only text: nothing sends it to a doctor, tracks it,
  or brings the answer back.
- **Proposed fix:** lead with one sentence of who does what now ("المرمّز: حدّد نوع كل تشخيص ثم ألغِ وأعد الإرسال" /
  "أرسل للطبيب هذا السؤال" with a copy button), then the money and deadline, the details folded. Buttons that match
  the case: a correction -> "تم التصحيح"; waiting for a doctor -> "أُرسل للطبيب" / "وصل الرد" (upload); a letter ->
  approve / sent. Hide Approve when nothing is sent. Doctors: decided, see item 7.

### 7. Doctors get their own screen, by department, and the loop runs by itself (owner's decision 2026-11-03)

- **Decision:** the doctor has his own screen; each doctor sees his department's questions (filter by department);
  "automated system": staff do not carry questions to doctors and back.
- **What exists to build on:** `claims.department` on every claim; roles per service (`documentation` clinician,
  `subscriptions/roles.py`); the CDI query (`sufficiency.cdi_query`, EN/AR) the gate already writes when a paper is
  not enough; the paper reading (`TriageService.evaluate`) that turns a line ready; mail via SES (`RCM_MAIL_FROM`,
  `subscriptions/notify` pattern); dictation (`/documentation`) for a spoken addendum.
- **To build:**
  - Accounts get `departments` (like `sites`): which departments a clinician answers for; the hospital admin sets it
    (all = a department head / medical director). Department names come from the claims' own `department` values.
  - A question queue (table, e.g. `clinician_queries`: tenant, claim_ref, item_seq, department, doc_type asked, the
    question EN/AR, status open | answered | not_documented | expired, due date = the line's deadline minus a margin,
    assigned / answered by, timestamps; no clinical text in clear: the answer goes through the encrypted document path).
  - Created **automatically**: when triage puts a line in "document" whose paper is clinical (opd_note, er_note,
    discharge_summary, operative_report, vital_signs, treatment_plan...; not contract / approval notice), and when a
    read paper is not enough (the CDI query). One open question per line; it closes itself when the line moves.
  - The doctor's screen (under Documentation, clinician role): his departments' open questions, most urgent deadline
    first; each shows the claim, the service, what the payer said in plain words, and exactly what to write ("state
    why the MRI was needed: symptoms, duration, what failed"). He answers by uploading the note, writing or dictating a
    dated addendum (the dictation verifier: only what was done and found), or "not documented" (-> the line closes or
    goes to a person). The answer runs the same reading; enough -> the line becomes ready with its justification and
    Communication, without staff touching it.
  - Notifications: a daily digest per doctor (mail, later WhatsApp) of new and near-deadline questions; a reminder
    before the due date; past it, escalate to the department head (the account with that department and a head flag).
  - Staff side: the line shows "مع الطبيب منذ … · قسم …" and its state; staff can reassign or answer on behalf.
  - Measure: questions per department, answer time, share answered before the deadline, share sufficient on the
    first answer (feeds the Insights "where it starts" view and item 6's report).
- **Rules:** the doctor only states what was done and found (no prompted wording that invents findings; the existing
  addendum rules); every question and screen in EN/AR; a support session never sees the answers.

### 6. Rejecting a package teaches the agent nothing (raised by the owner 2026-11-03)

- **Today:** `RecoveryService.review(action="reject")` sets status `rejected`, stores `review_note` and an audit row.
  Nothing reads the note; no reason is asked; the agent will build the same package again on "أعد التجهيز".
- **Proposed fix:** a reason list on reject (wrong action / wrong paper asked / wrong person / letter wording / the
  denial is right / other + note), stored per playbook and reason code; a report of rejections by playbook so the rules
  are fixed where they fail (the measurable loop), and "prepare again" offers the alternative the person chose (e.g.
  "it is a coding fix"). No silent self-learning: changes to playbooks stay reviewed code.

### 8. Scanned papers cannot be read (raised 2026-11-03) — DONE 2026-11-04 (rcm/recovery_agent/ocr.py)

- **Today:** `extract.sections_of` refuses a PDF with no text layer ("لا تُقرأ الصور الممسوحة بعد"). In real
  hospitals many attachments are scans or phone photos (handwritten notes, signed reports, ECG printouts).
- **Proposed fix:** OCR (Arabic + English) in the Kingdom-hosted stack (e.g. Tesseract, or a vision model) with the same
  gate after it; quotes from OCR text marked as such and shown with the page image so a person confirms them; refuse
  handwriting the OCR cannot read rather than guess. Measure on the bench's scan case plus real samples.

### 9. Fetch the paper from the hospital's system instead of asking for an upload (raised 2026-11-03)

- **Today:** a person finds the note / report in the HIS-EMR (or medical records) and uploads it.
- **Proposed fix:** a connector that asks the EMR for the one paper the router names, by encounter and type (FHIR
  `DocumentReference` / `DiagnosticReport` search where the EMR offers it; else a folder or SFTP drop the HIS exports
  to, named by claim / encounter). Same gate after it; item 7's doctor question only when the EMR has nothing that
  answers. Needs a first hospital's EMR to build against.

### 10. The integration notes are shown to claims staff (raised 2026-11-03)

- **Seen:** under the Communication, a long paragraph "ما يضيفه تكامل نفيس لديكم" (Bundle, MessageHeader, the
  ClaimItemSequence extension, basedOn) that only the hospital's NPHIES integration developer understands.
- **Proposed fix:** staff see one line ("يكمل فريق الربط مع نفيس باقي الحقول") and a "for your IT team" fold or a
  download (JSON + the notes); the basedOn line becomes a visible action only when the payer asked (item 2).

### 11. Put the model where the rules are weak, and show who read what (raised 2026-11-03: "where is the AI?")

- **Today:** the paper reading in the API path is rules only (`sufficiency.assess` takes a model client, but the
  route never passes one: `read_by: rules`); the model (local Qwen on the app server, `refiner_factory`) only refines a
  draft package in the background (reads shorthand notes and payer free text, polishes letters; HybridAgent). The
  person cannot see which parts a model touched. Measured: the rules gate recall 0.84 on the synthetic world; real
  notes (shorthand, mixed Arabic, typos) will be worse.
- **Proposed fix (measure each on the bench + real samples before turning on):**
  - Reading: let the model find quotes the rules missed, kept only when word for word in the paper (the code path
    exists), shown as "وجده النموذج" for a person to confirm.
  - Payer free-text remarks -> a reason code and the paper asked (many denials come with words, not a code).
  - Lines with no playbook ("يقرره موظف"): the model proposes an action with its evidence as a suggestion, never a
    package by itself; accepted suggestions become playbooks (item 6's loop).
  - Clearer CDI questions and letters in the doctor's / payer's register, through the existing verifier.
  - Show on every reading and package: "قرأه: القواعد" / "القواعد + النموذج".

### 12. SAMPLE-27 (over the approval) should be a partial approval, as payers really answer (2026-11-03)

- **Owner's correction:** for physiotherapy sessions the payer answers **partially approved** (1 of 3 sessions paid,
  the excess denied with BE-1-5), not a whole-line denial. The bench case denies the whole line (750), which is not
  how it arrives, and made the agent look wrong.
- **The real case is handled:** a partial line's amount at stake is the cut part only (`intake.denied_items`:
  amount - approved_amount = 500), and closing that excess is right.
- **To do:** make SAMPLE-27 partial (outcome partial, approved_qty 1, approved_amount 250; at stake 500) in
  `bench.CASES` / `write_bench` / the export, so the demo and the test folder show what hospitals see.
- **Low priority edge:** if a payer ever denies the whole line while an approval covers part of it, split it (the
  approved quantity -> a correction in "ready", the excess -> close) instead of closing all
  (`_authorization_quantity`, [playbooks.py](../src/rcm/recovery_agent/playbooks.py); CLAUDE.md section 21 gap).

### 13. Closed lines show a reply deadline (minor, 2026-11-03)

- The "غير قابل للاسترداد" list shows "آخر موعد للرد" for lines nobody will answer. Show the owner team instead
  (التسجيل / الموافقات / الفوترة ...), or nothing.

### 14. Coverage denials (CV): ask for the right record, and playbooks for frequency / refill (raised 2026-11-03)

- **Seen:** without `3_coverage.csv`, SAMPLE-06 / SAMPLE-25 (CV-2-1, member not covered) land in "يقرره موظف" with
  nothing said; SAMPLE-28 (CV-3-2 too frequent) and SAMPLE-29 (CV-4-8 refill too soon) are there by design (no
  playbook).
- **Where the facts live (private hospital / clinic):** coverage = the NPHIES eligibility check registration runs
  before the visit (CoverageEligibilityResponse: covered or not, policy period, class) kept in the HIS registration
  record with the insurance card; limits = the payer's table of benefits (جدول المنافع) per policy class, held by the
  insurance / contracting office; the member's earlier services and dispensing dates = the claims themselves.
- **Proposed fix:**
  - CV-2-1 with no coverage on file: put the line in "document" asking for the eligibility response of the visit date
    (a NPHIES CoverageEligibilityResponse JSON or its printout), read it like a paper; and accept eligibility
    responses as a coverage upload (`adapters/nphies.py`).
  - CV-3-2 / CV-4-8 playbooks: the member's same service / medicine on other claims (dates, quantity, days' supply)
    + the limit from an uploaded table of benefits (per payer and class) -> appeal when within the limit, close when
    over, ask for the table when missing. Needs a TOB upload (kb, like contracts) and `days_supply` on pharmacy lines.

### 15. Let the person sort the lists (raised 2026-11-03)

- **Today:** one fixed order (`triage._urgency`): live deadlines soonest first, then lines waiting for the payer, then
  lapsed ones; within the same day the larger amount first. Nothing says so on screen, and the columns cannot be
  clicked; with the test data every deadline is the same day, so it looks unordered.
- **Proposed fix:** sortable column headers in every tab (amount, deadline, payer, reason, claim; asc / desc, kept in
  the URL like Insights' filters), server-side (`sort=&order=` on `/v1/recovery/triage`, the list is paged) and the
  same order in the Excel export; the default stays "most urgent" and the header says it ("مرتّب: الأقرب مهلةً ثم
  الأكبر مبلغًا"). Same for the claims queue (`/recovery/queue`).

### 16. Talk to the agent instead of a review note; the organization's own style (raised 2026-11-04) — DONE 2026-11-04 (chat.py, style.py)

- **Today:** the package drawer has one free-text "note" box; edits to the letter are typed by hand and re-verified.
- **Wanted (the owner):** a chat with the agent on the package: "remove point 5", "shorter", "start with the contract",
  "check that the approval was valid on the service date". The agent edits the letter and shows the difference; nothing
  changes until the person accepts it. Questions are answered from the tools with the evidence id, never from memory
  ("not found" when it is not there).
- **Rules:** every edit passes `verify.py` (no number, date, code or fact outside the evidence); simple commands
  (remove / reorder / shorten a cited point) work without a model; rewording uses the model.
- **The organization's skill:** a style guide per organization (salutation, signature, phrases, per-payer preferences),
  versioned and approved by the admin like the criteria cards; the agent drafts with it. Learning = comparing the
  agent's draft with the letter actually sent and *proposing* style rules the admin accepts or refuses (never silent).
  Ties in with C19 (payer-style letters).
- **Model:** build on the local Qwen now (`services/llm_engine.py`); the owner will change the model later. Slow on CPU
  for rewording (~2 tokens/s on the dev server), so the model-free commands come first.

### 17. The owner's walk-through of the redesigned screens (2026-11-05) — NOT BUILT, wait for the owner's go

The owner is going through every screen and asked to collect the changes first and build them together.

- **Rename the two queues, nothing else (owner's decision 2026-11-05).** "Rejections & coding specialist" becomes
  "Administrative & technical" (إداري وفني), "Claims physician" becomes "Clinical" (سريري). The split and the deciders
  stay exactly as they are (C8); only the labels change (i18n `tri.queue.*`, the artifact's guide).
- **Explain "Ready now".** It means: the agent can answer from what is already on file (an approval in the approvals
  file, a coding or field fix, a contract price, the payer's own words, or asking the payer for the reason), so no paper
  is needed; it does not mean the reply is done. Show this in the list (the view's hint says it; make it plainer) and in
  the line drawer ("what makes it ready: approval PA-S005 was found in your approvals file").
- **The reply, not "packages" (accepted by the owner 2026-11-05).** Every claim with a denied line gets a package, also
  a one-line claim; the person works by line and never meets the word "package". Opening a ready line shows the claim's
  reply in the same panel (letter, chat, the decision in the footer). When the claim has other denied lines the reply
  covers them by itself and says so ("this reply also covers line 2 (CV-1-3) and line 4"), one approval covers all, and
  the lines move together. When one line still needs a paper, the panel says what can go now and what waits, and
  recommends by the deadline (a cancel-and-resend must carry every service, NPHIES IG).
- **Two places, one hand-off (the owner's flow, 2026-11-05).** "Denied lines" ends at prepare + approve: once approved
  the line leaves the work list with a notice "moved to Follow-up". "Follow-up" (replaces "Packages") holds every later
  step as a list by stage, not a board (the question there is what waits on whom and for how long; sorted by the next
  due date, late ones marked): waiting for approval (only with four eyes on), to send (portal PDF / NPHIES steps,
  "sent on" date), waiting for the payer (the payer's due date from the sent date, art. 90-13 / 90-14; overdue: ask or
  escalate), answered (paid / partly paid / upheld: an upheld or partly paid line returns to Denied lines as the next
  round, or goes to the settlement file), closed. Opening one shows its timeline (prepared, approved, sent, answer) and
  the one next action in the footer. Payer answers in bulk (upload kind `responses`) land here.
- **Lines that need a paper (owner's question 2026-11-05).** They are already split: a clinical paper (MN / SE: the
  doctor's note, operative report, daily notes) goes to the Clinical queue's "Needs the treating doctor"; an
  administrative paper (approval notice, contract) stays in the Administrative & technical queue's "Needs one paper"
  (`triage.queue_of`). Make the names say it: "Needs an administrative paper" / "Needs a medical paper". In the clinical
  view, group the lines by treating doctor (or department) so one question or one round sheet covers all of a doctor's
  lines; the records office's pull list (Requests) already gathers the papers to pull by file number.
- **Remove the demo-only tools from what the customer sees.** "Open a sample line that needs a paper", the sample papers
  in the line drawer, and Settings > Test cases test the paper reading (text, OCR on scans, the sufficiency gate);
  they are not the customer's work. Keep them only for Teriaq (owner console or a hidden internal page), never in the
  customer's demo or tenant.
- **Remove the small-lines batch (owner's decision 2026-11-05).** No "Prepare the small lines" / "Approve the ready
  ones": every line is worked the same way, one reply each, and sorting by amount (SAR) already puts the small ones
  together. Remove the toolbar menu and the web calls; the routes `/v1/recovery/batch/{prepare,approve}` and the
  `small_sar` setting can go too (check the Report's "recovered from small lines" figure and the admin setting).
- **Remove the "My payers" filter** (the owner: not needed). The server's my-payers / my-departments routes can stay.
- **"A person decides" lines have no action in their panel (found 2026-11-05 while writing the full claim flow).** A
  review line (no rule covers it, or an emergency visit that is never written off by a rule) opens with its facts but no
  decision in the footer. Give it the three a person can take: prepare a reply with the agent, send to the write-off
  basket, send to patient accounts.
- **A summary so nobody gets lost (owner 2026-11-05).** (1) In the line panel, the claim at a glance: every denied line
  of the claim with its state (ready / waits for a paper / in the reply / closed) and the one reply that covers them.
  (2) At the top of Follow-up, one sentence of stages: "12 replies to approve · 30 to send · 41 waiting for the payer (6
  late) · 18 answered". (3) On the work list, the papers still missing in one line, split medical / administrative
  ("Waiting for a paper: 206 lines in 180 claims, 120 medical, 86 administrative"), each part a link to its list; and
  the same in the Excel. The figures stay plain text (no number boxes, section 30).
- **Settings, made understandable (owner's questions 2026-11-05).** Criteria cards: what the medical record must show
  for a service to be medically necessary (e.g. knee MRI: duration of symptoms, failed conservative care, exam
  findings); the clinical reader uses the active card as the checklist in the physician's panel; 30 library drafts,
  none used until a named clinician approves and activates one. Show the page only to the claims physicians / medical
  director, explain it in one sentence, and show per card where it is used and how many lines it decided. Letter
  style: the hospital's fixed greeting and closing and the phrases its team always deletes, applied to every letter the
  agent writes (sentences because they are inserted as written; no numbers, the verifier forbids unsupported figures).
  Rename it "Letter template", show a live preview of a sample letter with the style applied, field examples, and the
  team's suggested deletions as one-click chips. Test cases: Teriaq's own check of the agent (40 designed lines and 32
  papers with the expected answer); remove from the customer (see above).

## Done

Sprint 1 of [recovery_change_plan.md](recovery_change_plan.md) (2026-11-03): **#1** (one rule source: corrections made by
the Investigator, the action `correct`), **#2** (the payer's request kept after the paper), **#5** (the package drawer
leads with what to do now; no Approve when nothing is sent), **#10** (integration notes folded; portal mode),
**#12** (SAMPLE-27 a partial approval), **#13** (decided views show where the denial started), **#15** (sortable
columns, server side, the Excel in the same order). #7 and #3 are replaced by the plan's C8 / C9 / C10 (sprint 3-4).

Sprint 2 (2026-11-03): the approval finder (C7), the three request packets (C39: approvals fill sheet, denied codes'
prices, records pull list), playbooks for BE-1-2 / CV-3-2 / CV-4-8 / CV-1-5 / CV-1-1 (C17), the MN floor (C18), payer
answers in bulk and the money states (C48 / C53), the settlement workbook (C24, Excel only), the closed-month backtest
(C46), the post-billing world profile (C1, uncalibrated). Deferred: C20, the eligibility card, the settlement PDF.

Sprint 3 (2026-11-03): the claims physician as a desk (C8), the three lanes and the escalation bar with the medical
director's report (C41), the split screen (C34, text with highlights), the treating doctor's link and PIN with balanced
choices and the late entry taken only once copied into the record (C9, C35, C43), the doctors' directory (C44), the
inpatient days (C27), the criteria cards' machinery with ten unsourced drafts (C31, C32, C36), the reviewer's crosswalk
and verdict by rule with the scrubber and a shadow model path, off by default (C33, C28), labels in a supervised pilot
(C51), the scorecard (C47), the prevention report (C50), the validation month (C49). Next: sprint 4 (OCR, the bulk drop
zone and the round sheet, C10 / C42; the specialty paths C25 / C26; cards to 30 with a clinician, C38 measured).
