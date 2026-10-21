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
| AD-ICD-FORMAT-INVALID | diagnosis code not a valid ICD-10 shape | ICDCODE | soft (measured lift 0.71 on exported data, see note 1) |
| AD-DUP-SERVICE-IN-REQUEST | same service twice in one request | SubRequest, ServiceCode | soft (lift 2.06) |
| AD-REPEAT-SAME-DAY | same member and service earlier the same day | PatientID/MRN column, else an approximate key | soft (lift 1.06 with the approximate key, see note 2) |
| SE-NO-CLINICAL-DOCUMENTATION | lab without any diagnosis or complaint | ICDCODE, ChiefComplains | soft |
| MN-PALLIATIVE-CARE | palliative/hospice diagnosis (Z51.5) | ICDCODE | soft |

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
