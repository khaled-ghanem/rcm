# Domain glossary

The words of the Saudi revenue cycle as Teriaq uses them. The code and the official data files are the source:
`src/rcm/explain/data/nphies_reasons.json` (reason codes), `src/rcm/world/official.py` (CHI articles, NPHIES
sections, PA categories), `src/rcm/data/claims_parser.py` (payers, outcomes, reason groups) and
`src/rcm/recovery_agent/types.py` (agent actions and routes).

## Parties

- **Payer**: the insurer that adjudicates a claim. Raw column `CategoryName`, normalized by the ordered
  `PAYER_RULES` regexes to canonical names (TAWUNIYA, BUPA, AL RAJHI, ...). NCCI is TAWUNIYA's old name and is
  merged into it everywhere.
- **Payer type** (`PAYER_TYPES`): government (MOH, GOSI); internal (EXPENSE ACCOUNT, DIRECT ACCOUNT, CHARITY,
  RED CRESCENT / EMERGENCY, PRINCE CATEGORY); everything else commercial.
- **Internal account**: a hospital account (expenses, charity, direct), not an insurance claim. Excluded from
  training (`exclude_reason=internal_payer`) and never scored by the model.
- **CHI**: the Council of Health Insurance, the regulator. It owns the Executive Regulation, SBS and the
  Conciliation and Settlement Center.
- **NPHIES**: the national platform that carries every insurance message as HL7 FHIR R4 (eligibility, prior
  authorization, claims, information requests, payment). It validates and relays; the payer adjudicates.
- **TPA**: a claims administrator acting for insurers. **RCM company**: submits claims for a provider (art.
  90-7). TPAs are not a target customer.

## NPHIES messages and actions

- **Claim**: immutable once submitted. Approvals go in `insurance.preAuthRef`, documents in `supportingInfo`.
- **ClaimResponse**: the payer's decision on the claim and each item: approved, partial, rejected, pended or
  not-required. `eligible` is what the payer recognises before the patient share; reasons are adjudication
  reason codes; the payer's own words are in `processNote`.
- **CommunicationRequest**: the payer asks for more information (inside a response or on its own).
- **Communication**: the provider's answer. An information submission (`basedOn` the request), or an appeal
  with reasonCode `re-adjudication` naming the item, with the justification and attachments.
- **Re-adjudication**: an appeal with supporting information sent as a Communication (pathway
  `re_adjudication`).
- **Cancel (WI)**: a cancel request with reasonCode WI (wrong information), then a new claim related to the
  original as "prior" carrying ALL its services, approved ones too (pathway `cancel_reissue`).
- **Never cancel a claim that has a paid item**: the payer reverses its funds. Answer a partial approval with
  a Communication per unpaid item.
- **Resubmission**: a new claim referencing the original with relationship "prior"; the payer re-evaluates the
  whole set.
- **Adjudication error (excluded claim)**: a numeric NPHIES error code (for example 273 "Missing element
  Claim.diagnosis"). NPHIES refused the message, so nothing was adjudicated: fix the field and resend, with no
  cancel and no letter (pathway `fix_resend`; `src/rcm/explain/data/nphies_errors.json`).
- **Batch**: at most 200 claims for one payer; each claim in it is adjudicated alone.
- **Dispute**: NPHIES has no appeal transaction. A disagreement left after resubmission is raised under the
  provider and payer contract (`contract_dispute`), then at the CHI center (`settlement`).

## Prior authorization

- **Prior authorization (PA)**: approval before the service. Which services need it is payer policy and
  contract. The CHI framework categories are in `PA_CATEGORIES`: advanced imaging; endoscopy, catheterization
  and biopsy; genetic and send-out labs; major dental; physiotherapy from the second session; chronic
  medicines of two or more packs; biologics, oncology and hormones; durable equipment; plus admissions and day
  cases.
- **Payer PA threshold** (`pa_threshold_sar`, per payer): an outpatient request above it may need PA; routine
  consultations below it do not.
- **Emergency**: needs no PA and no referral, even out of network (arts. 94, 103). The provider notifies the
  payer within 24 hours (art. 109). Emergency lines are never written off by a rule.

## Reason codes

71 official adjudication reason codes with English and Arabic wording: CV 26, AD 23, BE 10, SE 10, MN 2.

| Family | Meaning | Important codes |
|---|---|---|
| MN | Medical necessity | MN-1-1 not clinically justified per guideline; MN-1-2 hospice or palliative care |
| SE | Supporting evidence | SE-1-1 vitals, -2 illness, -3 complaint, -4 exam, -6 results, -7 diagnosis type |
| CV | Coverage | CV-1-1 out of network, -1-5 urgency, -1-8 annual limit, -1-9 follow-up, CV-4-x drugs |
| BE | Billing | BE-1-2 not performed, -1-3 not per contract, -1-4 PA not obtained, -1-5 not as approved |
| AD | Administrative | AD-1-1..1-4 diagnosis vs provider, AD-2-4 duplicate, AD-2-5 late, AD-2-6 PA expired |

- **Correction codes** (`CORRECTION_CODES`): AD-1-1 to AD-1-4, SE-1-7 and CV-1-3 mean wrong information on the
  claim. The coder fixes it (action `correct`); no clinician, no letter.
- **History-dependent codes** (`HISTORY_DEPENDENT_CODES`): AD-2-4, CV-3-2, CV-1-8, CV-4-8, CV-1-9, CV-3-1,
  CV-3-3, CV-3-4, CV-1-6, CV-1-7. They need the member's earlier visits or spend; one line cannot predict
  them.
- **Reason group**: each cut line goes to the first match: history_dependent, medical_necessity,
  documentation, coverage_billing_admin, free_text_only, no_reason.
- Official meanings win over memory: AD-2-5 is late submission; CV-1-5 is urgency criteria not met
  (appealable); CV-1-1 is out of network; SE-1-2 is history of present illness; BE-1-5 is inconsistent with
  the approval.

## CHI Executive Regulation: articles and windows

| Article | Rule | Constant |
|---|---|---|
| 89 | Services follow professional standards, limited to medical need | |
| 90-4 | The insurer answers a PA request within 60 minutes and gives reasons for a refusal | |
| 90-6 | No PA answer in time counts as approval, once receipt is confirmed | |
| 90-7, 97 | Claims are filed within 30 days of the service, unless excused | `FILING_DAYS=30` |
| 90-8, 98 | Complete claims are paid within 30 days; rejected claims come with reasons | |
| 90-13 | The provider answers a rejection with documents within 15 calendar days | `RESPONSE_DAYS=15` |
| 90-14 | The insurer reviews the documents and pays within 15 days | `PAYER_REVIEW_DAYS=15` |
| 90-15 | Without agreement the case goes to the CHI Conciliation and Settlement Center | `ROUTE_SETTLEMENT` |
| 124 | A complaint to the CHI General Secretariat within 90 days of the dispute | `COMPLAINT_DAYS=90` |

- The 15 days of 90-13 are an operational target: CHI classification AR.10.2 states 30 calendar days for
  resubmission. A deadline is "estimated" unless a payer policy reference is recorded
  (`src/rcm/recovery_agent/deadlines.py`).
- Art. 98 is why an unexplained denial is answered by asking for the reason (action `request_reason`).

## Codes

- **SBS V3**: CHI's Saudi Billing System service codes, mandatory for services from 2026-01-01; 9,937 active
  codes. A code not in V3 is rejected by NPHIES; earlier service dates are "not checked"
  (`src/rcm/codes/sbs.py`).
- **ICD-10-AM**: the diagnosis classification (10th edition), licensed from IHACPA and not shipped. The repo
  holds only an unofficial development seed; codes are suggestions a doctor picks (`src/rcm/codes/icd.py`).
- **SFDA / GTIN**: drug registration and codes. No source is loaded, so CV-4-10 lines say "not checked".

## Revenue-cycle words in Teriaq

- **Outcome**: approved_full, approved_partial, rejected or unknown. Approved below requested is co-pay or
  contract price, not partial; partial means a lower approved quantity.
- **Cut**: partial or rejected (`y_cut`).
- **Triage bucket**: ready, document (one named paper), close or review.
- **Pathway**: re_adjudication, cancel_reissue, information_submission, dispute, settlement, ask_reason,
  fix_resend, patient_collection or none.
- **Agent action**: appeal, not_recoverable, clinician_task, obtain_knowledge, request_reason, accept,
  human_review or correct. Only appeal, request_reason and correct send something.
- **Round**: one exchange in which the hospital sends and the payer answers.
- **Write-off**: a correct denial closed without appeal, approved by the manager in the write-off basket.
- **Patient accounts**: CV-1-8 (limit exhausted) is billed as the patient's share, not appealed.
- **Money states**: prepared, submitted, recovered (accepted by the payer, not cash collected), written_off,
  patient_collection, lapsed. They are never added together.
- **Claimed amount**: what a line asks the payer for: the gross (list) amount less the contractual discount
  and the patient's share (deductible or co-payment). It is the `amount` of a claim item; the gross amount,
  the discount, the patient's share and the basis the amount was read on stay on the item. **Denied money**
  is the claimed amount less the approved amount, never the difference from the list price.
- **CDI query**: the question to the treating doctor when a paper does not answer the payer. It says what the
  paper records and what it lacks, and asks for an honest dated addendum or "not assessed".
- **Late entry (addendum)**: written from the doctor's own choices through a link and PIN; it reaches the
  payer only after the claims physician confirms it is in the medical record.
- **Queues**: "Administrative and technical" (the specialist) and "Clinical" (the claims physician, for MN and
  SE lines).
- **Criteria card**: what the record must show for a service to be necessary, in Teriaq's own words (no MCG or
  InterQual content). A draft until a named clinician approves and activates it.
- **Joint committee**: the reconciliation meeting with a payer on lines still denied after appeals; outcomes
  agreed_paid, agreed_closed or to_chi; the dossier needs the finance approver.

## How a denial specialist works

The recovery agent copies this method (`docs/services/recovery.md`):

1. Read exactly what the payer said.
2. Tell an excluded claim (NPHIES error) from a rejected one.
3. Tell a technical denial from a clinical one.
4. Check whether the denial is right before arguing.
5. Order the work by value times chance times deadline.
6. Answer the payer's own criteria with objective facts from the record.
7. Talk peer to peer on judgment calls and log every contact.
8. Send a package the payer can match to the claim and item.
9. Follow up and escalate: resubmission, contract dispute, CHI center.
10. Tag the root cause to the owning team; never return a denial to the person who entered it.
