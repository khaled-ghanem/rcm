# How a denial specialist works, and how the agent copies it (2026-10-28)

The owner's question: make the recovery agent good the way an experienced human is good, by doing what a denial
specialist does when a denial arrives, not by more data. This is what practitioners, the NPHIES IG and appeal guides
describe, the agent's state against each move, and the plan.

## The specialist's moves

1. **Read exactly what the payer said.** The code, the payer's words, which line, how much. The reason decides the
   strategy; a vague reason is answered by asking for it, not by guessing.
2. **Excluded or rejected?** "An excluded claim is a technical error that never entered the insurer's system": correct
   it and send it again at once. A rejected claim was decided by the payer and needs a formal route (Uppermedic, a
   Saudi practitioner guide).
3. **Technical or clinical?** Eligibility, approvals, coding, filing dates and contracts go to billing; medical
   necessity goes to a clinician. "Technical denials cannot and should not be resolved through physician
   peer-to-peer reviews" (case-management study guide).
4. **Is the denial right?** Check the facts behind it (eligibility on the date, the approval and its validity, the code,
   the contract price, the filing date, a real duplicate) before arguing. A correct denial is closed and its cause
   tagged; it is not appealed.
5. **Is it worth it, and by when?** Value x chance of reversal x deadline. Under a threshold with no defensible basis,
   write off and tag; otherwise work the queue most money and nearest deadline first.
6. **Answer the payer's own criteria.** For a clinical denial, start from the rationale and the criteria the payer
   cited and show, fact by fact, how the patient meets them; one appeals physician pastes the exact criteria into his
   letter (LinkedIn, "From the Appeals Desk"). Objective clinical facts (findings, results, failed first-line
   treatment), no emotional or social arguments. The treating physician's letter is often the strongest document.
   The question to ask: what would the payer need to see to decide differently?
7. **Talk when it is a judgment call.** A doctor-to-doctor (peer-to-peer) conversation often settles a medical
   necessity denial faster than a letter; it is prepared with a one-page clinical brief. Every contact is logged
   (who, when, reference, what was said) and a follow-up date set.
8. **Send a package the payer can match and read.** Claim identifiers first, one answer to the stated reason, labelled
   attachments in a logical order, the specific clause or policy cited.
9. **Follow up and escalate.** Deadlines on a calendar, answers chased, the next level when the answer is unfair (in
   the Kingdom: resubmission, a dispute under the contract, the CHI Conciliation and Settlement Center).
10. **Learn and prevent.** Tag each denial to where it started (registration, approvals, coding, documentation) and send
    the pattern to the team that owns it; remember what each payer accepts. Rejected claims do not go back to the
    person who entered them (Uppermedic).

NPHIES specifics (the IG's claim use case, read 2026-10-28): a partially approved or rejected claim is resubmitted as a
new claim with `Claim.related` to the original, relationship "prior", carrying **all services, even previously approved
ones**, with the supporting information ("re-evaluation of the full set of services"); a claim whose content must change
is first cancelled (cancel-request), then sent again; supporting information alone goes as an Information Submission.
The action sheet followed "denied items only" until 2026-10-28; it now follows the IG.

## The agent against each move

| Move | Agent today | Gap |
|---|---|---|
| 1 Read the denial | intake: the code, else the payer's words read by rules; no reason -> ask for it (art. 98) | none |
| 2 Excluded vs rejected | the NPHIES importer skips error responses | NPHIES validation errors as their own track: fix and resend now |
| 3 Technical vs clinical | playbooks per code family; tasks carry an owner (clinician, admin, reviewer) | the split is not shown as such |
| 4 Is the denial right? | tools check approvals, coverage, contract, filing date, history; a correct denial is closed | none for the coded reasons; 15.5% of denied money has codes with no playbook (CV-3-2, CV-4-8, CV-1-8 ...) |
| 5 Worth it, by when | expected value = confidence x amount; SAR 20 / 200 floors; deadlines; queue order | confidences are fixed priors, not learned |
| 6 The payer's criteria | MN: finds a sentence in the record that documents the indication | no criteria library, no criteria-to-facts crosswalk, no physician letter, no "what would change the decision" |
| 7 Talk | nothing | no call / peer-to-peer brief, no contact log, no follow-up date |
| 8 The package | letters with evidence numbers, attachments, the NPHIES action sheet | none |
| 9 Follow up, escalate | rounds, escalation to dispute and CHI, deadlines and late payer answers in the queue | reminders and a contact history |
| 10 Learn, prevent | bulk patterns per payer and reason; payer memory in the Auditor | root cause per department back to the teams; payer habits learned from appeal answers; reviewers' edits |

## Plan: copy the expert, not the data

1. **Shadow a real specialist (two weeks, before more code).** Sit with two denial specialists at a pilot; for 50 real
   denials they think aloud: what they read first, what they check, why they choose a route, what they send, whom they
   call. Each step becomes a playbook rule, a tool, or a question the agent asks. The agent then runs in shadow mode
   beside them: every disagreement is either a new rule or a bug. This is how an expert is copied.
2. **The triage card.** Show the agent's reasoning per denied item as the specialist would say it: what the payer said,
   technical or clinical, is the denial right (with the evidence), what the payer would need to see, the cheapest route
   that gets paid, who does what by when. **Built 2026-10-29** as the two-stage intake (docs/recovery_two_stage.md),
   with the excluded-vs-rejected track (numeric NPHIES errors: fix and resend) and the team where a closed denial
   started.
3. **Clinical reviewer for medical necessity (46% of the denied money).** A criteria library per frequent service
   (imaging, lab panels, physiotherapy, biologics, admissions), written by a clinician from payer policies and clinical
   guidelines; the agent crosswalks each criterion to facts in the record (evidence ids); a missing criterion becomes a
   precise question to the doctor ("were six weeks of conservative treatment tried?") instead of "document the
   indication"; a draft physician letter in the expected structure, which the doctor edits and signs.
4. **Talk-to-the-payer kit.** A one-page call or peer-to-peer brief (facts, criteria met, the ask), a contact log
   (date, name, reference, outcome) and the follow-up date in the queue.
5. **Excluded vs rejected.** NPHIES errors and validation rejections in their own fast track: fix and resend, no letter.
6. **Expert notes per payer.** A place where the specialists write what they know ("this payer accepts X with Y"),
   stored as curated knowledge with an evidence id the agent can cite or follow.
7. **Prevention notes.** Each closed denial tagged to where it started; a monthly note per team (front desk, approvals,
   coding, doctors) with its own examples.
8. **Learning from answers and reviewers.** Win rates per payer x reason x route from the answers that come back
   (the NPHIES importer brings them); a reason asked when a reviewer rejects or rewrites a package.
9. **Playbooks for the uncovered codes**, in money order: CV-3-2 (too frequent), CV-4-8 (refill too soon), CV-1-8
   (annual limit).

## Sources

- NPHIES IG, Claim Submission use case: https://portal.nphies.sa/ig/usecase-claims.html
- Uppermedic (Arabic, Saudi practice): https://uppermedic.com/reduce-insurance-denials/
- From the Appeals Desk, medical necessity denials (LinkedIn): https://www.linkedin.com/pulse/from-appeals-desk-medical-necessity-denials-part-i-hesham-a-
- Persuasive appeal letters (LinkedIn advice, with a former managed-care medical director's comment): https://www.linkedin.com/advice/0/what-key-elements-persuasive-appeal-letter
- Denial management, peer-to-peer and appeals (case-management study guide): https://open-exam-prep.com/study-guides/ancc-cmgt-bc/utilization-management-appeals/denial-management-appeals
- Hard vs soft denials and triage: https://www.revecore.com/insights/resources/soft-denials-vs-hard-denials , https://www.pgmbilling.com/blog/denial-management-faq-process-questions-billing-teams/
- Denial workflow (vendor): https://www.moxo.com/process/medical-billing-denial
- NPHIES rejection causes (vendor): https://saudicomplianceinstitute.com/en/blogs/news/reduce-nphies-claim-denials-saudi-rcm-guide

## 2026-10-29: what to change in the Denial Recovery service

A second round of research (courses: AAPC Denial Resolution, the AAPC Denials Management & Appeals guide, HFMA's
denial courses and its Claim Integrity Task Force metrics; practitioner day-in-the-life accounts; how AI appeal agents
are built) points to the same division of work: **the agent does the reading, checking, assembling and drafting; the
person makes the judgment calls and talks to the payer.** The failure to design against is "the agent drafts
borderline appeals and the reviewer rubber-stamps them".

1. **Lanes, not one queue.** Each denied item lands in one of three lanes, shown everywhere:
   - administrative (approval number, price, duplicate, filing date, coverage): the package is complete, one look and
     approve;
   - documents (SE): waiting on a document; the task says which one and from whom;
   - clinical (MN and judgment calls): the clinician and the reviewer decide; the agent only assembles and drafts.
2. **No rubber stamp on the clinical lane.** Before approving a clinical package the reviewer ticks the two or three
   facts it rests on (each linked to its evidence); the agent says what it is unsure of.
3. **The morning list.** What came in overnight (the NPHIES importer), sorted by money and days left, in buckets
   (deadline this week / next week / later), with the day's count done.
4. **Contact log and follow-up.** Every call or meeting with a payer: date, person, reference, what was agreed, the next
   date; a package sent without an answer by its due date comes back to the top (art. 90-14 is already counted).
5. **Recovery numbers that tell the truth (HFMA's definitions).** Overturn rate by payer x reason x round, days from
   denial to sending, money recovered, money written off, and the denials nobody worked ("absorbed": where money is
   usually lost); deadlines missed.
6. **This month vs usual.** A payer suddenly denying one service far more than its normal rate is flagged as a systemic
   issue for contracting, the way specialists raise it in their weekly meeting (the bulk patterns exist; the trend
   does not).
7. **Root cause to the owning team.** Each closed denial tagged registration / approvals / coding / documentation /
   payer error; a monthly note per team with its own examples.
8. **Clinical reviewer (medical necessity).** Criteria per frequent service, a criteria-to-record crosswalk, a precise
   question to the doctor, a draft physician letter; a one-page brief when the case should be discussed with the
   payer's doctor.
9. **Learning from people.** A reason when a reviewer rejects or rewrites a package; win rates per payer and reason
   from the answers; at a pilot, two weeks of shadowing and then the agent running beside the specialists.
10. **Separation of duties.** A denial is worked by someone other than the person who entered the claim (four eyes is
    already optional per organization).

Sources: AAPC Denial Resolution https://aapc.com/training/denial-resolution.aspx ; AAPC Denials Management & Appeals
guide https://www.aapc.com/medical-coding-books/master-denials-management-and-appeals-reference-guide/bundle/ ; HFMA
https://www.hfma.org/course/strategies-to-prevent-claims-denials/ and
https://www.hfma.org/industry-initiatives/standardizing-denial-metrics-revenue-cycle-benchmarking-process-improvement.html ;
a denial specialist's day https://rcmjobs.com/roles/denial-management/ ; overturn rates by payer and level
https://claimscurrent.com/posts/denial-overturn-rates-by-payer-and-appeal-level ; humans in RCM AI
https://letsdatascience.com/news/healthcare-it-community-flags-rcm-tasks-requiring-humans-8d1b301c ; agentic AI in RCM
https://www.latentview.com/blog/agentic-ai-in-revenue-cycle-management/ .
