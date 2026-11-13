# Decisions

The owner's decisions still in force, one entry each: date, decision, why. When a later decision replaced an
earlier one, only the later one is listed. The target architecture and hosting decided on 2026-11-09 are in
[MASTER_PLAN.md](../MASTER_PLAN.md). Open questions are last.

## Product and business

- 2026-10-22: Teriaq is a suite of independent products, each sold and used alone, never one pipeline. Why: a
  hospital's documents come from many systems.
- 2026-10-22: Brand ترياق / Teriaq. Charge capture (pricing invoices from contracts) is out of scope.
- 2026-10-26: The platform has no landing page; its first page is the subscriber's workspace. Why: task-first.
- 2026-10-27: Two offers: Recover (Recovery + Insights) leads, Prevent (Auditor + Claim Check + Documentation)
  beside it; an exact offer can get an extra percentage in the price book (default 0). Why: clearest return.
- 2026-10-27: Prices are monthly "from" prices per service and branch with bundle, branch and annual
  discounts; the contract sets the real price; the customer's admin picks the branches.
- 2026-10-27: Service review: the Auditor is an API at the approvals desk (batch only as a back-test);
  Documentation is a coder and CDI assistant; NPHIES messages are the main data path with CSV as fallback; no
  language model inside a request. Why: judged against real Saudi revenue-cycle practice.
- 2026-10-27: Only real measurements are shown: a synthetic tenant sees the Auditor's real hold-out, never a
  back-test on drawn answers. Why: a synthetic number reads as a promise.
- 2026-10-27: The landing site's booking is a free 30-minute diagnosis session; no person is named on the
  site; the WhatsApp number is a setting.
- 2026-11-02: Each service takes its own file in its own workspace; there is no shared upload centre. Why:
  services are sold and used apart.
- 2026-11-02: The platform surface is calm: one accent, flat cards, status colours only for status, figures as
  plain text; the marketing site keeps its look. Why: the app looked generated.
- 2026-11-03: Marketing leads with Recovery for three segments (private hospitals and medical complexes, RCM
  operating companies, small clinics), names Saudi Arabia and NPHIES, and offers the free Denial X-ray, then a
  launch price. TPAs and insurers are not addressed.
- 2026-11-03: The first contract is preceded by a validation month on the customer's own data: a data
  processing agreement first, no integration, data deleted if they do not subscribe. Why: earn trust on their
  data.
- 2026-11-03: No outcome promises or unmeasured percentages in sales; the promise says "prepare", not
  "recover". A success fee only over a measured baseline with verified recovery.
- 2026-11-03: An RCM partner workspace comes after the first hospital (recommended; see D21); no white-label
  claim.

## Data and models

- 2026-10-22: Patient key = per-tenant HMAC of PatientID or MRN, else a pseudo key marked approximate; only
  (key, service, date) is kept. Why: cross-request rules without patient data.
- 2026-10-22: The PA pack flags requests that do not need PA (CHI categories and per-payer thresholds), not
  "missing approval number". Why: the line already is the PA request.
- 2026-10-22: SE-NO-CLINICAL-DOCUMENTATION stays disabled until its conditions are reviewed. Why: precision
  0.34, and it mostly re-flags what the model already alerts.
- 2026-10-23: NCCI is TAWUNIYA in every use and model. Why: its old name.
- 2026-10-23: ICD-10-AM codes are suggestions a doctor ticks; nothing unapproved is used.
- 2026-11-13 (replaces 2026-10-23): one local model for every language task, and no external model API anywhere
  in the project (no Gemini, no Claude, no other): the clients, the provider keys, the switch that let clinical
  text out and the hosted clinical reviewer are removed. Why: cost and data control; the owner runs everything
  locally.
- 2026-10-24: Serve the base Qwen2.5-7B-Instruct; the fine-tune returns only if it beats the base model on the
  dictation evaluation. Why: same score after the verifier, many more removals.
- 2026-10-27: Claim Check shows no risk number while its model is trained on synthetic claims; the rule
  problems stay.
- 2026-10-27: The Denial X-ray is aggregates only, groups of at least 20 lines, marked synthetic when it is.
  Why: it is shown outside the billing team.
- 2026-10-27: NPHIES ClaimResponse and CommunicationRequest are a first-class upload; patient resources are
  never read; the IG's CC0 examples are the test fixtures. Why: the cheapest real feed.
- 2026-10-27: Dictated vitals fill the examination; known conditions are offered "from the history", not as
  the working diagnosis. Why: the model dropped them and a false gap followed.
- 2026-10-27: Low-confidence SBS suggestions stay visible with a warning; "N lead" beside an ECG is an
  electrode; a code reached only through inclusion terms is never "high".
- 2026-11-03: Payer memory comes only from each organization's own answers (organization-wide, codes and
  counts, groups of at least 20); the SGH file is not used for others. Why: consent; it is PA data.
- 2026-11-05: Prior-auth output is pre-submission advice, never an authorization.

## Denial Recovery

- 2026-10-23: The recovery agent comes first; a person approves every package that leaves. Why: the most
  valuable and riskiest component.
- 2026-10-23: The synthetic world uses real payer names with `SYN-` contracts in a sandbox only; the admin
  uploads real contracts, prices and regulations; with nothing uploaded the agent decides with what is on
  file.
- 2026-10-27: The rules make the package at once; a model only refines an unreviewed draft in the background.
  Why: a package took minutes with the model in the request.
- 2026-10-27: Every package carries an NPHIES action sheet; a letter only where NPHIES does not reach. A
  reason read from the payer's words is quoted, not stated as their code; Arabic letters are Arabic
  throughout.
- 2026-10-28: Copy the human denial specialist before adding data: shadow two specialists on 50 real denials,
  then run the agent beside them. Why: expert behaviour, not numbers alone.
- 2026-10-28: A resubmission carries all services of the original, approved ones too. Why: the IG.
- 2026-10-29: Two-stage intake: every denied line goes to ready, one paper, close or review with its NPHIES
  pathway; one named paper is asked and read on the spot. Why: a specialist never asks for "the medical file".
- 2026-10-29: The paper gate is rules first and verbatim; the API path reads with no model; a sandbox never
  sends a paper to a model.
- 2026-10-29: The action sheet follows the NPHIES re-submission guide: supporting information is a
  re-adjudication Communication; wrong information is cancel (WI) and a new claim; the item is named in text.
- 2026-10-29: A paper read for a real organization is kept as an encrypted claim document with its reading
  (and the encrypted original for the portal PDF); a synthetic tenant keeps nothing.
- 2026-10-29: Rejected outside proposals: relaxing the leakage guard, a model guessing codes from free text,
  suggesting a code "the payer accepts", a fixed paper per code. Why: correctness and compliance.
- 2026-10-29: The designed test bench lives in the demo and CI; it measures behaviour, not real accuracy.
- 2026-11-03: Never cancel (WI) a claim with a paid item; a partial approval is answered by a Communication
  per item. Hard block, no override. Why: the NPHIES guide and the IG cancel page.
- 2026-11-03: Official code meanings win over memory (AD-2-5 late submission, CV-1-5 urgency not met and
  appealable, CV-1-1 out of network, SE-1-2 history of present illness, BE-1-5 inconsistent with the
  approval).
- 2026-11-03: No MCG or InterQual content; criteria cards in our own words with citations, each source
  checked.
- 2026-11-03: Money states (prepared, submitted, recovered, written off, lapsed) are never mixed in any
  report.
- 2026-11-03: Start from the denial sheet only, any layout through the column mapper; coverage and approvals
  are asked only when a line needs them. Why: teams work from HIS and clearinghouse Excel.
- 2026-11-03: Two queues (specialist and claims physician); other departments get at most three request
  packets, largest money first; contracting is asked only for the denied codes' prices.
- 2026-11-03: Default order = expected money today, from expert priors, then each organization's measured
  rates.
- 2026-11-03: A write-off basket approved by the manager; emergency visits never written off by a rule (they
  go to review); CV-1-8 goes to patient accounts; an MN line under 100 SAR (editable) never goes to a doctor.
- 2026-11-03: Output per organization: portal copy and merged PDF by default, FHIR on request, plus the
  settlement file.
- 2026-11-03: The claims physician is a role and approves clinical appeals. Treating doctors answer through a
  phone link with a PIN or a printed round sheet, no login, with balanced choices; links are sent by hand
  first. Unanswered questions escalate to the medical director after 48 hours.
- 2026-11-03: The clinical reviewer is a strong model behind a patient-data scrubber, with the verdict by
  rules and a verbatim verifier. Release gate: 200 labelled real lines, at least 90% agreement, zero
  unverified statements; supervised in pilots, which build the labelled set.
- 2026-11-03: Until D17 and D18 are answered: the reviewer model is off (shadow only when turned on); cards
  are drafts never used until a named clinician approves them; a late entry reaches the payer only after the
  claims physician confirms it is in the medical record.
- 2026-11-03: Specialty paths in this order: inpatient days, dental, pharmacy (after an SFDA source). MRN and
  visit number are kept encrypted for the hospital's own lists; never names or national ids.
- 2026-11-03: Payer style profiles are editable defaults, never named in marketing. The backtest says
  "actionable", never "would have recovered"; prevention by person only for the medical director.
- 2026-11-04: The extra criteria cards are written as unsourced drafts by Claude; an outside agent's installer
  is not applied. Why: correctness.
- 2026-11-04: People can talk to the agent about a package; every change is a re-verified proposal; the
  organization's style guide is versioned and approved by an admin; learning only proposes, never silently.
- 2026-11-05: Queues are named "Administrative and technical" and "Clinical". People work by line and never
  see "package": a reply covers the claim's lines; Denied lines ends at prepare and approve; Follow-up lists
  later stages by next due date.
- 2026-11-05: The small-lines batch, the "My payers" filter and demo-only test tools leave the customer's
  view.
- 2026-11-05: Work is per line: a partial response leaves unanswered lines open; adjudication is not cash;
  readiness, timeliness, responsibility and money are separate; an overdue target never closes a line by
  itself; receipt dates are stored apart from decision dates.
- 2026-11-05: The 15 days of art. 90-13 (calendar days) are an operational target; the conflict with AR.10.2
  (30 days) is not silently resolved: a deadline is "estimated" unless a payer policy reference is recorded.

- 2026-11-12 (from the audit of that day; confirmed by the owner 2026-11-13): the money denied on a line is
  measured against what was claimed from the payer, after the contractual discount and the patient's share,
  read from the strongest figures the sheet gives; a share is never subtracted on a guess, and the basis is
  kept on the item. Why: the mapper read a "Gross Amount" column as the claimed amount, so a line paid in full
  looked partly denied and a letter could state the list price as denied.
- 2026-11-12 (for the first outside trial; confirmed by the owner 2026-11-13): a claim met again in a sheet is
  merged, not refused and not doubled; a sheet is read with its title rows, merged cells, totals and credit
  lines; Insights and the Auditor take any claims sheet through the column mapper when it is sure. Why: an
  RCM company brings its own files, never our template.
- 2026-11-13: a duplicate denial whose other claim is on another date goes to a person's review, never to an
  automatic appeal; the agent evaluation's 93.6% (standard world) is the accepted figure. Why: asserting "not a
  duplicate" from two dates alone is not safe clinically or commercially.
- 2026-11-13: a line marked approved and paid below the claimed amount, with the gap not in a patient-share
  column, is a short payment: partly rejected and open to a claim, in Recovery and in Insights alike, with the
  same figures. A sheet read through the column mapper follows this in both. The prior-authorization export
  keeps its measured rule (its Grade column carries the co-payment), so its labels and models do not change.
- 2026-11-12: an outside audit brief written for another layout (five services on five ports, a streaming
  voice pipeline, a constrained coding tree, six specialty pathways) was checked against this repository.
  Taken: its money identity (denied = net claimed less approved), FDI tooth numbers and surfaces, and its
  checklist as an audit list. Not taken: the layout itself (one image and profiles stay, MASTER_PLAN), a model
  choosing codes level by level (codes come from the catalogues and a doctor ticks them), clinical thresholds
  per specialty written from memory (cards stay drafts until a named clinician approves, D17), drug and
  bundling rules without a source. Why: correctness, and the decisions above. The findings and what is left
  open are in docs/FABLE_5_2_AUDIT_AND_FIX_REPORT.md.

## Platform and security

- 2026-10-27: Two planes: Teriaq's owner console apart from each organization's admin console; the owner never
  holds hospital passwords (invitations); hospital sign-in through OpenID Connect.
- 2026-10-27: Support access only with the organization's permission, a reason, at most 2 hours,
  administration only, audited. Why: minimum necessary.
- 2026-10-27: Network ranges are an extra lock: off by default, monitor before enforce, anti-lockout, owner
  break-glass.
- 2026-10-27: Entitlements (owner) are separate from scope (the admin picks branches) and from roles per
  service; branch admins exist; four eyes is optional, off by default. Why: B2B practice; one-person clinics.
- 2026-11-02: Two-step sign-in is required by default only in prod; a browser can be trusted for 30 days;
  sessions renew silently for 30 days of use; the owner may make it optional per organization.
- 2026-11-07: Existing demo and subscriber deployments stay on `suite`; restricted production profiles need
  explicit subscriptions; model processing is off in the product baseline until a customer-specific data-flow
  review.
- 2026-11-10: The service split (design in ARCHITECTURE.md, "Service split"). One profile per service
  (`recovery`, `insights`, `prior_auth`, `claims`, `documentation`) plus `control`, each with its own
  database; `suite` is the demo only and `prediction` is retired. Recovery and Insights have accounts; the
  three APIs take keys with one prefix per service (`tq_pa_`, `tq_cl_`, `tq_doc_`; `tq_live_` read only during
  the move), issued in Control and checked locally against a SHA-256 hash. Each deployment pulls a signed
  entitlement snapshot from Control every 60 s; Control never calls a product. In prod a deployment serves 72
  hours from its last valid snapshot, then fails closed (503). Why: each service sold, hosted and revoked on
  its own, with no inbound channel into the products.
- 2026-11-10: The owner accepted the split's five open answers. On the three API services only Teriaq's
  operator accounts sign in (rules, mapping, models, uploads); hospitals call by key. Prior-auth Excel
  batches, the stored-claim check, the dictation claim link and `/v1/outcomes/recovery/*` stay in `suite`.
  Outside `suite`, approve-and-predict answers `not_assessed`. The fail-closed grace is 72 hours, with a
  Control alert after 5 minutes of silence. Why: each service stands alone and calls no other.
- 2026-11-10: Monthly volume. Per-minute limits stay hard (429). When an organization passes 100% of its
  monthly plan, the meter records the overage and Control alerts the owner; the service keeps answering. It
  stops (429 `api_monthly_quota`) only above 105% of the plan. Why: a hospital's live integration must not
  break mid-shift at exactly 100%, and the overage is billed, not lost.
- 2026-11-11: Control is the one console for servers, deployments, the demo and data. It moves to a small
  always-on server, so stopping the main server never stops Control. It may start and stop the main server
  and run a fixed allow-list of scripts on it through AWS Session Manager. The owner chose: no extra two-step
  check per action, a full audit of every action; two-step confirmation is added if he asks. Risk accepted:
  whoever holds the owner's Control sign-in can act on the main server.

## Hosting and operations

- 2026-10-23: Files in S3, services on EC2; the instance role has least-privilege S3 access and no access keys
  live on the machines.
- 2026-11-03: Real patient data only on Kingdom-hosted servers, after a data processing agreement; dev and
  demo hold synthetic data only.
- 2026-11-09: Control runs on its own hostname on the existing subscriber server, with its own project,
  database and identity, and no new paid resource. Why: the operator plane stays apart from clinical data.
- 2026-11-09: One AWS server until the first paying customer, one Compose project per deployment; a production
  deployment moves to the Kingdom when the first customer signs (details in MASTER_PLAN.md, "Hosting").
- 2026-11-10: Consultation booking on the static landing page is a free Google Calendar booking page,
  embedded or linked (D1). No payment: PayPal and Paymob leave the site, and the booking backend leaves
  the servers at step 3.4. Why: the Denial X-ray is free anyway, and a free scheduler needs no backend.
- 2026-11-11: No service runs before a customer signs. The subscribers' `suite` platform
  (app.teriaqhealth.com, test accounts only, D4) is retired: its database is in S3 (encrypted) and its
  volumes stay on the server until 2026-11-18. When a client subscribes, only the service they chose is
  deployed, and Control issues its organization, subscription and keys. The one server then runs the demo and
  Control only, so the memory question of step 3.5 is gone; the owner may stop the server when unused.

## Open questions

- D17: who writes, cites and approves the criteria cards (a named claims physician or medical advisor), and
  the budget.
- D18 (narrowed 2026-11-13: no hosted model): whether a model reviews clinical necessity at all, and which local
  one.
- D19: the Kingdom hosting provider and timing; it must be ready, with the DPA, before the validation month.
- D20: prices and plan shapes.
- D21: an RCM partner workspace now or after the first hospital (recommended: after).
- Which resubmission window governs per payer: art. 90-13's 15 days or AR.10.2's 30 days.
- AD-DUP-SERVICE-IN-REQUEST and AD-MISSING-FIELD as info rules? Both measured "note only", still soft.
- When to review SE-NO-CLINICAL-DOCUMENTATION's conditions.
- What SubRequestFollowupFrequency means (it may be a resubmission counter).
- Should payer memory follow branch scope? Should offers get an extra discount?
- Confirm with the hospital that the SGH file is prior-authorization data. Is there an official SBS V3 Excel?
- Do payers accept a coding correction through a Communication? Measure with the first hospital.
- The NPHIES attachment size limit (5 MB default until checked in the IG).
- Are emergencies exempt from limits by a CHI rule? Until the clause is read, they go to review.
- SFDA registered pack sizes, any no-split rule, and product information for indication matching.
- Expert claims to measure at the pilot: PA answer windows, small lines in one click, MN evidence already in
  the record, minutes per claim, doctor turnaround, payer answer times, dental share of polyclinic revenue,
  overturn rates per tier.
