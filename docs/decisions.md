# Decisions

What was decided, when, and why, so nobody has to dig through code or chat to learn it. "Owner" is Teriaq's product
owner; "default" marks a choice made while building that the owner can still change. Newest first within each area.
Details live in the linked documents.

## Product and offers

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-11-03 | **Sprint 3 built with two safe defaults**: the clinical reviewer's model is off (`RCM_RECOVERY_REVIEWER=off`; when switched on it runs only in shadow, after the scrubber, with a hosted strong model); the ten criteria cards are drafts without sources and are never used for what a hospital sees until a named clinician approves and activates them. Treating doctors answer from a link + PIN (no account), and a late entry reaches the payer only after the claims physician confirms it was copied into the medical record | decisions 17 (who writes the cards) and 18 (the model and where it runs) are still the owner's; nothing clinical leaves the server meanwhile | docs/recovery_change_plan.md "Sprint 3" |
| 2026-11-03 | **The first contract is preceded by a validation month on the customer's own data** (a closed month's rejection sheet + its settlement, the open batch of the two largest payers, their PA exports; no IT integration; a data processing agreement before any file; the data deleted if they do not subscribe); real data comes only with that first customer, and the landing page says so (#start step 3, FAQ) | the owner: earn trust by proving it on their data before they sign; it replaces "a Recover pilot" of 2026-10-27 | site HomePage `home.start.3`, docs/recovery_change_plan.md round 6 |
| 2026-11-03 | **Denial Recovery redesign approved as recommended**: sections A-C of the decisions sheet (two queues, request packets, priority by expected money, write-off basket, no cancel of a claim with a paid item, the claims physician, doctor links, the AI clinical reviewer behind a measured release gate, money states never mixed...) | seven rounds with an outside expert, each claim checked against the official texts | docs/recovery_decisions_sheet.md, docs/recovery_change_plan.md |
| 2026-11-03 | Marketing specialises: the site and the campaign lead with Denial Recovery for three audiences only (private hospitals and medical complexes with a denials team; RCM operating companies; small clinics and polyclinics), name Saudi Arabia and NPHIES (reverses the 2026-10-24 "no country on the site"), keep the other services on the site but smaller, and offer the free Denial X-ray then a subscription at a launch price; TPAs and insurers are not addressed (they sit across the table) | the owner, after the marketing research (marketing/01_research.md) | marketing/02_strategy.md |
| 2026-10-27 | Two offers: **Recover** (Denial Recovery + Denial Insights) leads, **Prevent** (Claim Auditor + Claim Check + Documentation & coding) beside it, smaller | recovery has the clearest return (money back, counted); the rest proves the platform fits each organization | docs/app.md, site |
| 2026-10-27 | The offers are part of the price book: a selection that is exactly an offer takes that offer's extra % (default 0) after the bundle discount | the numbers start the conversation, the contract settles it | rcm/subscriptions/pricing.py |
| 2026-10-27 | How we start: a free 30-minute diagnosis session, then the Denial X-ray within 48 hours, then a Recover pilot | a first step that costs the customer nothing and shows their own numbers | site, docs/service_review.md |
| 2026-10-27 | Pricing: a monthly "from" price per service per branch, smart discounts (branches, bundle, yearly), the real number in the contract; the customer's admin picks the branches within the number bought | | docs/access_model.md |
| 2026-10-23 | Recovery agent first; a person approves every package that leaves | the most valuable component, and the riskiest to get wrong | docs/claims_and_recovery_architecture.md |

## Honesty of numbers

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-10-27 | Only real measurements are shown: a synthetic tenant sees the Auditor model's real hold-out (precision 0.74, recall 0.46 on 319,483 lines), never a back-test on drawn-at-random answers | the demo's ~11% "caught" was an artifact of synthetic answers | rcm/models/measured.py |
| 2026-10-27 | Claim Check shows no risk number while its model is trained on synthetic claims; the rules' problems stay | a made-up percentage reads as a promise | rcm/claims/model.py `trained_on_real_claims` |
| 2026-10-27 | The Denial X-ray is aggregates only, groups of 20 lines or more, and says "synthetic" on every page when it is | it is shown to people outside the hospital's billing team | rcm/outcomes/xray.py |
| 2026-10-22 | Rule SE-NO-CLINICAL-DOCUMENTATION stays disabled until its conditions are reviewed | precision 0.34 and mostly re-flags what the model already flags | CLAUDE.md section 17 |

## Recovery

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-11-04 | The outside agent's sprint 4 work came as a one-file installer, not on GitHub; on review it was not applied (a claimed bug that did not exist, an OMR that took its answers as input, OCR that hid a missing engine, sources it could not have opened). Claude built the first part of sprint 4 instead and wrote the 20 cards from its family list, as drafts with no sources (the approving clinician cites them) | correctness; nothing reaches the code without a test | docs/recovery_change_plan.md "Sprint 4" |
| 2026-11-03 | The remaining 20 criteria cards (of the 30 in C31) are drafted by the outside AI agent (Argon), writing as a claims physician with long payer-review experience, who may also revise the ten existing drafts; every card stays a draft (author marked as an AI draft, sources marked unchecked) until a named human clinician approves it | speed; owner decision 17 is answered for drafting only, the clinician who approves is still open | docs/argon_sprint4_prompt.md, rcm/recovery_agent/cards.py |
| 2026-10-29 | A designed test bench (29 lines, 22 sample papers, each with the specialist's answer) lives in the demo and in CI; it measures behaviour on known situations, not real-world accuracy | the owner asked to measure the agent on synthetic cases in the demo | rcm/recovery_agent/evaluation/bench.py |
| 2026-10-29 | Not taken from an outside design proposal: letting the leakage guard pass the payers' answer columns (the agent reads the claims tables, never the model's features; the guard protects the pre-submission model); guessing a free-text denial's code with the reason model (it predicts from the claim before any answer; the payer's own words are read instead); suggesting an alternative code "the payer accepts" (that is coding to be paid, not to the record: the agent only corrects to what the record says); a static paper per code (the paper depends on the payer's words, the service and the visit) | correctness and compliance | docs/recovery_two_stage.md |
| 2026-10-29 | The two-stage intake (the owner's blueprint): Denial Recovery opens on every denied line in one of four buckets (ready / one paper / close / review), each with its NPHIES pathway; a line that needs evidence asks for ONE named paper, and the paper is read on the spot: enough -> justification + re-adjudication Communication, not enough -> a question to the doctor | a specialist never asks for "the medical file"; review is a fourth bucket so an uncovered code is never forced into ready or close | docs/recovery_two_stage.md |
| 2026-10-29 | The paper gate is rules first and verbatim; for medical necessity it uses the agent's own standard (a stated need naming this service, with a reason); the API reads with no model, a sandbox never sends a paper to one | precision 1.000 against the world's answer key (it was 0.45 before the stricter rules) | rcm/recovery_agent/sufficiency.py |
| 2026-10-29 | The action sheet follows the NPHIES "Claim Re-submission" guide: an appeal with supporting information = Communication reasonCode re-adjudication; wrong information = cancel (WI) + new claim; the ClaimItemSequence extension the guide names is not in the IG package, so the item goes in the text | official guide (Feb 2024) + IG package nphies-fs 1.0.0 | rcm/recovery_agent/sheet.py |
| 2026-10-29 | A paper read for a real organization is kept as an encrypted claim document plus its reading, so the line moves to ready and the package cites it; the file itself is never kept; a synthetic tenant keeps nothing | | recovery_resolutions (alembic 0024) |
| 2026-10-27 | The rules make the package at once; a language model only refines it in the background, and only a draft nobody has reviewed is updated | a package took ~11 minutes with the local model in the request | RecoveryService.refine |
| 2026-10-28 | Copy the human denial specialist before adding data: shadow two specialists on 50 real denials, then run the agent beside them; a clinical reviewer for medical necessity, a talk-to-the-payer kit, an excluded-vs-rejected track | the owner: smart like an expert, not from numbers | docs/denial_specialist.md |
| 2026-10-27 | Every package carries an action sheet in NPHIES terms: a new claim related to the original as "prior" with all its services, approved ones too (corrected 2026-10-28 from the IG), a cancel-request first when content changes (approval in `insurance.preAuthRef`, documents as `supportingInfo`), a Communication for an information request; the letter only where NPHIES does not reach | NPHIES claims are immutable; the biller should not re-key a letter (relationship codes checked in the IG: extend, associated, prior, appealing) | rcm/recovery_agent/sheet.py |
| 2026-10-27 | A reason the agent read from the payer's words is quoted in the letter, not stated as the payer's code | the verifier removed those lines; the code is ours, the words are theirs | drafting._reason |
| 2026-10-27 | Arabic letters are Arabic throughout (the payer's Arabic name, Arabic evidence lines); quoted record and contract text stays as written | | drafting.summary_ar |
| 2026-10-23 | Real payer names in the synthetic world; contracts, prices and regulations uploaded by the admin; with nothing uploaded the agent decides with what is available | | docs/claims_world.md |

## Data in

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-10-27 | Payers' NPHIES messages (ClaimResponse, CommunicationRequest) are a first-class upload; only claims, items, amounts, reason codes and the payer's notes are read, never the patient resources | the cheapest real feed every provider already has | rcm/adapters/nphies.py |
| 2026-10-27 | The NPHIES IG's own examples (CC0) are the importer's test fixtures; a denied variant is derived on the element the profile binds to the reason list, because the guide has no denied example | | tests/data/nphies/README.md |
| 2026-10-27 (default) | Payer memory is the organization's, not a branch's: codes and counts only, groups of 20 lines or more, read when lines are shown | contracts are signed with the organization; aggregates reveal no line | rcm/outcomes/memory.py |
| 2026-10-23 | NCCI is TAWUNIYA (its old name) in every use and model | | claims_parser |

## Clinical documentation and codes

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-10-27 | Dictated vital signs fill the examination by plain patterns; known conditions from the history are offered for ICD coding, marked "from the history", and do not count as the working diagnosis | the local model dropped them and a false gap followed | rcm/dictation/facts.py |
| 2026-10-27 (default) | Low-confidence SBS suggestions stay visible with a warning instead of being hidden | on the labelled sets the first low-confidence suggestion is right 46 times in 57 | CodePicker, codes/matcher.py |
| 2026-10-27 | "N lead" beside an ECG is an electrode; a code reached only through its inclusion terms is never "high" | "12-lead ECG" matched the blood lead test; "resting ECG" is listed under the stress test | codes/matcher.py |
| 2026-10-24 | Serve the base Qwen2.5-7B model; the QLoRA fine-tune was deleted (kept only in the owner's Hugging Face repo) | it scored the same after the verifier but needed more removals | docs/local_ai.md |
| 2026-10-23 | ICD-10-AM codes are suggestions a doctor ticks; nothing unapproved is used | | CLAUDE.md section 15 |

## Platform, access and site

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-11-02 | Two-step sign-in is required by default only in prod (`REQUIRE_MFA`; the demo sets 0); "trust this browser" for 30 days; sessions renewed silently for 30 days of use (refresh cookie, rotated, revocable); the owner may make it optional for one organization | the owner: the code at every sign-in slowed work and testing | docs/admin.md (Sessions) |
| 2026-11-02 | Each service takes its own file in its own workspace: the shared upload centre and the header's upload button are gone (old `/upload?type=` links land in the owning service); Recovery is two steps (the denied claims file, then the worklist with one paper asked on the line that needs it) | the owner: the services are sold and used apart, and the shared upload confused specialists | docs/app.md |
| 2026-11-02 | The platform's surface is calm: flat white cards on slate, teal-navy header with the services as tabs, status colours only for status, at most four numbers over a worklist and none before data is loaded; the marketing site keeps its look | the owner: the app looked generated and cluttered for people who work in lists all day | docs/app.md |
| 2026-10-27 | Booking is free and called "free diagnosis session (30 minutes)"; no person's name or title anywhere on the site; WhatsApp number is a setting (RCM_SITE_WHATSAPP) | | docs/booking.md |
| 2026-10-27 | Owner console apart from each hospital's admin; branches with network ranges (monitor before enforce); invitations instead of passwords; support sessions only with the hospital's permission; two-step sign-in required for admins; the hospital's own sign-in through OpenID Connect | | docs/admin.md |
| 2026-10-27 | Roles per service, branch admins, optional four eyes per organization | | docs/access_model.md |
| 2026-10-24 | Marketing home, recovery first, no side panel, separate admin sign-in; the public site names no country or region | | docs/app.md |

## Infrastructure

| Date | Decision | Why | Where |
|---|---|---|---|
| 2026-10-27 | Real patient data only in its own place after a compliance review with the hospital; the dev and demo servers hold synthetic data | owner's standing rule | docs/aws.md |
| 2026-10-27 | Hosting estimate in the Kingdom, nothing provisioned: Oracle Jeddah (live) about $430/month with the local model, $210 without; Google Dammam about $1,050 / $420; AWS (December 2026) and Azure (November 2026) to be priced when they open | | docs/hosting_ksa.md |
| 2026-10-27 | Work is committed on branch `teriaq/platform-2026-10` (tag v0.9.0 on the first commit); nothing is pushed until the owner asks | | git |

## Open: waiting for the owner

- Hosting for the first pilot (docs/hosting_ksa.md) and the EC2 speed/cost choice.
- The domain (blocks a verified LinkedIn page and a professional address); the Paymob live test.
- AD-DUP-SERVICE-IN-REQUEST and AD-MISSING-FIELD as info rules (both measured "note only").
- The meaning of SubRequestFollowupFrequency.
- Real data for the honest numbers: contracts and denied claims with appeal outcomes, approval timestamps, a coder to
  review the SBS labels, the licensed ICD-10-AM list, 50+ real dictations (docs/data_requests.md).
- Whether payer memory should follow branch scope, and whether the offers get an extra discount.
- Pushing the branch and tags to the remote.
