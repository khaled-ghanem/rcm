# Rule coverage: what the Rules Engine handles today, and what data unlocks the rest

Group 1 rejections are the ones a person can prevent before sending. The engine can only check what the uploaded
file contains. This page lists what is covered now, and for everything else, the data that would make it possible.
Uploads are assumed to be BEFORE the NPHIES validation, so raw entry errors are expected in real files.

## A. Covered today (columns already in the upload)

| Rule id | Checks | Needs (already required) | Action |
|---|---|---|---|
| AD-MISSING-FIELD | payer, service code, category, quantity, amount or date empty/unreadable | the 8 required columns | soft |
| BE-INVALID-QUANTITY | quantity zero or negative | RequestQuantity | soft |
| BE-INVALID-AMOUNT | amount negative | RequestAmount | soft |
| AD-DATE-INCONSISTENT | service date before the visit date, or in the future | VisitDateTime, ServiceDate | soft |
| AD-ICD-FORMAT-INVALID | diagnosis code not a valid ICD-10 shape | ICDCODE | info (measured lift 0.71: shown as a note, never turns a line yellow, see note 1) |
| AD-DUP-SERVICE-IN-REQUEST | same service twice in one request | SubRequest, ServiceCode | soft (lift 2.06) |
| AD-REPEAT-SAME-DAY | same member and service earlier the same day | PatientID/MRN column, else an approximate key | info (lift 1.06 with the approximate key: no better than chance, see note 2) |
| SE-NO-CLINICAL-DOCUMENTATION | lab without any diagnosis or complaint | ICDCODE, ChiefComplains | disabled (precision 0.34 on valid; the lines the model does not already alert are cut 23% of the time, see rules.yaml) |
| MN-PALLIATIVE-CARE | palliative/hospice diagnosis (Z51.5) | ICDCODE | soft (fired on 0 lines in 1.8M: real MN-1-2 cuts never carry Z51.5, see section D) |

Plus the learned model (patterns by payer, service, department, period) and the reason model (family and sub-code).

Notes
1. The exported training data already passed NPHIES, so these checks fire on almost nothing there (0 lines for quantity,
   amount, date). Their value can only be measured on a raw, pre-NPHIES file, so they are kept soft. A rule that measures
   below the base rate should be shown as a note, not as a warning light (the "info" action).
2. The approximate key (company, grade, age, department) groups different people. A real PatientID would be much
   sharper. Measure again when a file with PatientID/MRN is available.

## B. Not covered yet: data that would unlock each check

| Problem a rule could prevent | Data needed in the file (or supplied once) | Rule it would enable |
|---|---|---|
| Service needs prior approval but none attached | Approval/pre-auth number per line, plus a list of (payer, service) pairs that require approval | Missing approval: soft, hard if the payer's list is exact |
| Approval used for a different service, quantity or amount | Approval number with approved service, quantity, amount, validity dates | Approval mismatch |
| Policy expired or not yet started on the service date | Policy start and end dates, member/policy number | Ineligible member |
| Member not found or inactive | Member ID plus an eligibility check from the payer or NPHIES | Member eligibility |
| Submitted after the payer's deadline | Submission date and the contract's filing window per payer | Late submission |
| Price above the contract price | Contract price list per payer and service | Price over contract |
| Service not covered by the plan | Plan exclusion list per payer, or the covered-services list | Coverage exclusion (CV) |
| Quantity or frequency over the benefit limit | Benefit limits per plan, plus the member's earlier usage | Limit exceeded (needs history by real member ID) |
| Duplicate of an earlier claim (different request) | A real PatientID/MRN across the files, and ideally past files | Cross-request duplicate (CV-3-2, AD-2-4) |
| Diagnosis does not support the service | A list of (service, accepted diagnoses) from the payer or clinical policy, or enough rejected examples to learn it | MN sub-codes (MN-1-1) as rules |
| Wrong department or doctor for the service | Doctor ID and specialty, plus the allowed specialties per service | Specialty mismatch |
| Missing mandatory attachments (reports, images) | Attachment flags per line | Documentation (SE) |

## C. What to send, in order of value

1. Approval/pre-auth number per line and the payer lists of services that need approval.
2. A real PatientID/MRN (any stable ID is enough; it is hashed in memory and never stored).
3. Policy dates and member number.
4. Contract price lists and plan exclusion lists per payer.
5. Submission date.

Every rule stays soft until it is measured at precision >= 0.98 on at least 200 lines and a person approves it.

## D. Every NPHIES adjudication-reason code

Names are the official NPHIES ones (src/rcm/explain/data/nphies_reasons.json). Kinds:

- **covered**: a rule checks it from the file today (3 codes)
- **model**: learned model only; no exact rule without more data (4 codes)
- **reference**: rule possible with a static reference table supplied once (21 codes)
- **needs_data**: rule possible only if the upload carries more data (31 codes)
- **history**: needs the member's earlier claims (real PatientID across files) (7 codes)
- **payer_side**: decided by the payer; not preventable before submission (5 codes)

| Code | Official name | Kind | What handles it / what is needed |
|---|---|---|---|
| AD-1-1 | Diagnosis is inconsistent with provider type | reference | diagnosis list per provider type |
| AD-1-2 | Diagnosis is inconsistent with clinician specialty | reference | doctor specialty column + diagnosis list per specialty |
| AD-1-3 | Diagnosis is inconsistent with encounter type | reference | encounter type column + diagnosis list per encounter type |
| AD-1-4 | Diagnosis is inconsistent with service/procedure | reference | accepted diagnoses per service (payer/clinical policy) |
| AD-1-5 | Service/procedure is inconsistent with provider type | reference | services allowed per provider type |
| AD-1-6 | Service/procedure is inconsistent with clinician specialty | reference | doctor specialty column + services allowed per specialty |
| AD-1-7 | Service/procedure is inconsistent with encounter type | reference | encounter type column + services allowed per encounter type |
| AD-1-8 | Clinician registration is invalid or expired | needs_data | doctor registration number and its validity dates |
| AD-1-9 | Mismatch in member information | needs_data | member number and the payer's member record |
| AD-2-1 | Date of birth follows date of service/procedure | needs_data | date of birth (the file has age only) |
| AD-2-2 | Date of death precedes the date of service/procedure | needs_data | date of death from the member record |
| AD-2-3 | Date of service/procedure is prior to coverage effective date | needs_data | policy start date |
| AD-2-4 | Duplicate service/procedure code based on the date | covered | AD-DUP-SERVICE-IN-REQUEST and AD-REPEAT-SAME-DAY (same file; real PatientID makes it exact) |
| AD-2-5 | Time limit for submission has expired | needs_data | submission date and the payer's filing window |
| AD-2-6 | Service was performed outside authorization validity date | needs_data | authorization number with its validity dates |
| AD-3-1 | Authorization not required for service/procedure during admitted care | reference | admission flag + list of services exempt from authorization |
| AD-3-2 | Use bundled code | reference | bundling table (which codes must be billed together) |
| AD-3-3 | Room services and food are included in room and board expenses | reference | room-and-board bundle list |
| AD-3-4 | Incorrect DRG calculated | needs_data | DRG grouper inputs (inpatient only) |
| AD-3-5 | Diagnosis is inconsistent with patient's age | reference | age column (in file) + diagnosis age limits table |
| AD-3-6 | Diagnosis is inconsistent with patient's gender | reference | gender column + diagnosis gender table |
| AD-3-7 | Service/procedure is inconsistent with patient's age | reference | age column (in file) + service age limits table |
| AD-3-8 | Service/procedure is inconsistent with patient's gender | reference | gender column + service gender table |
| BE-1-1 | Co-pay was not collected from member | needs_data | co-pay collected amount per line |
| BE-1-2 | Service was not performed | payer_side | payer audit finds the service was not performed |
| BE-1-3 | Submission not compliant with contractual agreement between provider & payer | needs_data | the contract terms per payer |
| BE-1-4 | Preauthorization is required and was not obtained | needs_data | authorization number + payer list of services that need it |
| BE-1-5 | Claim information is inconsistent with preauthorized services | needs_data | authorization number with approved service, quantity and amount |
| BE-1-6 | Calculation discrepancy | needs_data | contract price list (amount vs quantity x price) |
| BE-1-7 | Incorrect billing regime | needs_data | billing regime per payer contract |
| BE-1-8 | Appeal procedures not followed or time limits not met | needs_data | appeal dates and the payer's appeal rules |
| BE-1-9 | Recovery of Payment | payer_side | payer recovers a payment already made |
| BE-1-10 | Fraud | payer_side | fraud review is the payer's investigation |
| CV-1-1 | Provider is out of beneficiary network | needs_data | payer network list per provider |
| CV-1-2 | Provider is not eligible for the service | needs_data | provider eligibility list per service |
| CV-1-3 | Diagnosis is not covered | model | learned from rejected diagnoses per payer; exact check needs the plan exclusion list |
| CV-1-4 | Service/procedure is not covered | model | learned from rejected services per payer; exact check needs the plan exclusion list |
| CV-1-5 | Service/procedure does not meet the criteria of urgency criteria | needs_data | urgency indicator and the payer's urgency criteria |
| CV-1-6 | Pre-existing diagnosis/condition is not covered | payer_side | payer decides from the member's medical history |
| CV-1-7 | Pre-existing diagnosis/condition was not disclosed | payer_side | payer decides from the member's disclosed history |
| CV-1-8 | Annual limit/sublimit amount exceeded | history | annual limit per plan + the member's earlier usage |
| CV-1-9 | Consultation is within 14-day follow up period | history | the member's earlier visit within 14 days (real PatientID across files) |
| CV-1-10 | Work related injury is not covered | needs_data | work-injury flag on the claim |
| CV-2-1 | Patient is not a covered member | needs_data | member number and an eligibility check |
| CV-3-1 | Benefit maximum for this time period or occurrence has been reached | history | benefit maximum per plan + the member's earlier usage |
| CV-3-2 | Service/procedure may be appropriate, but too frequent | history | the member's earlier use of the same service (real PatientID across files) |
| CV-3-3 | Service/procedure exceeds number of times per life | history | the member's lifetime usage |
| CV-3-4 | Service/procedure exceeds number of times per policy | history | the member's usage under the policy |
| CV-3-5 | Service/procedure is above Saudi Riyals threshold per policy | needs_data | SAR threshold per policy + the member's earlier spend |
| CV-4-1 | Inappropriate medication dose | reference | dose per medication; needs dose and strength columns |
| CV-4-2 | Inappropriate medication duration | reference | duration limits per medication; needs duration |
| CV-4-3 | Authorization quantity exceeds prescription quantity | needs_data | prescription quantity vs authorization quantity |
| CV-4-4 | Prescription out of date | needs_data | prescription date |
| CV-4-5 | Medication is not listed in formulary | reference | payer formulary list |
| CV-4-6 | Milk Products do not meet coverage criteria | reference | milk-product coverage criteria |
| CV-4-7 | Device is not consistent with the service/procedure | reference | device-to-service compatibility table |
| CV-4-8 | Refill too soon | history | the member's previous refill date |
| CV-4-9 | Service/procedure/device/medication was included within another service/procedure | reference | bundling table (which service includes which) |
| CV-4-10 | Device/medications is not approved by the Saudi FDA | reference | Saudi FDA registered devices/medications list |
| MN-1-1 | Service is not clinically justified based on clinical practice guideline, without additional supporting diagnosis | model | learned; a supervised text model on diagnosis and complaint is planned (decision 3-C) |
| MN-1-2 | Patient is enrolled in hospice/palliative care | needs_data | the member's hospice/palliative enrolment from the payer: on real data (742 lines) the diagnosis Z51.5 was never present, so the rule MN-PALLIATIVE-CARE cannot see it from the line |
| SE-1-1 | Vital signs are inadequate or missing | needs_data | vital-signs fields |
| SE-1-2 | History of present illness is inadequate or missing | needs_data | history-of-present-illness text |
| SE-1-3 | Chief complaint is inadequate or missing | model | the model reads diagnosis/complaint presence; rule SE-NO-CLINICAL-DOCUMENTATION is disabled (precision 0.34, and 0.23 on the lines the model does not already alert) |
| SE-1-4 | Physical examination is inadequate or missing | needs_data | physical examination text |
| SE-1-5 | Past medical history is inadequate or missing | needs_data | past medical history text |
| SE-1-6 | Investigation result is inadequate or missing | needs_data | investigation results |
| SE-1-7 | Type of diagnosis is inadequate or missing | covered | AD-MISSING-FIELD and AD-ICD-FORMAT-INVALID (partial: diagnosis present and well formed) |
| SE-1-8 | Treatment plan is inadequate or missing | needs_data | treatment plan text |
| SE-1-9 | Quantity of service/procedure is inappropriate or missing | covered | BE-INVALID-QUANTITY (partial: zero or negative quantity) |
| SE-1-10 | Patient occupation is inappropriate or missing | needs_data | patient occupation field |
