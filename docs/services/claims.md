# Claim Check and SBS codes

Claim Check reads the hospital's own claims and checks each one before it is sent: a scrubber of named
problems in English and Arabic, and a risk model that stays hidden until it is trained on real claims. The
same claims tables feed Denial Recovery. Profiles `claims` and `suite` (the stored-claim check: `suite` only).

## Loading claims

- `POST /v1/claims/upload?kind=claims|approvals|coverage|nphies|responses&replace=&site_id=` (operator, 201,
  at most 50 MB). Form fields: `fields` (a JSON mapping), `date_order` (ISO, DMY or MDY), `profile_name`.
- `POST /v1/claims/upload/preview?kind=` proposes the column mapping and stores nothing.
- The column mapper (`src/rcm/claims/mapping.py`) lets any sheet in: English and Arabic header synonyms, the
  date order read from the values (it asks when ambiguous), the outcome from status or amounts, codes pulled
  from free text. Patient names and phones are dropped. Confirmed layouts are saved per organization in
  `upload_profiles` by header signature; an unresolved mapping answers 422 `mapping_needed`.
- `src/rcm/claims/ingest.py` loads canonical rows: ISO dates, at most 200,000 rows, each bad row refused with
  its number as the person's sheet numbers it (422 `invalid_upload`), nothing half-loaded.
- The sheet is read as an export really is (`ingest.read_table`, `mapping.apply`): .xlsx, .xlsm or .csv (UTF-8,
  UTF-16 or Windows Arabic; comma, semicolon or tab); of several sheets the one whose header names the most
  known fields; the header row found under a title; blank rows, total rows, a claim's own heading row and
  credit lines (a negative amount, "(500)") left out and counted in the answer (`left_out`); a line under
  merged cells takes its claim number, payer, date and diagnosis from the row above, never across a blank or a
  total row. Amounts read "1,250.50 SAR", Arabic and Persian digits and "ر.س". A status that is no answer
  (pending, under process, submitted) leaves the line a draft even when the approved amount is 0.
- A claim already on file is merged, never doubled (`ingest._merge`): the same sheet twice changes nothing;
  next month's sheet adds its new claims, the new lines of a claim on file and, for a line whose answer
  changed and is not older, the next round. Nothing on file (lines, answers, papers) is deleted. The answer
  counts `claims` and `items` (new), `updated` and `unchanged`. `replace=true` deletes those claims first with
  their answers and documents, and loads them afresh.
- A claim whose sheet gave no submission date has `submission_known` false (alembic 0034): its `submitted_on`
  only stands in, and nothing is said about when it was filed.

| Kind | Required columns |
|---|---|
| claims | claim_ref, payer, service_date, service_code, quantity and unit_price or amount |
| approvals | pa_ref, member_id, payer, service_code, approved_qty, decided_on, valid_until |
| coverage | member_id, payer, policy_start, policy_end |
| responses | claim_ref, item_seq, outcome, decided_on |

- An approval's optional `status` and `requested_qty` are read into approved, partial, rejected or pending
  (`mapping.approval_status`, the same words as a claim's status). Only an approved or partial row with a
  quantity covers a service; a rejected or pending one is kept and never read as an approval, whatever its
  dates (`tools.find_approvals`). Rows loaded before are judged the same way when read.
- Optional claim columns: member_id, encounter_type (outpatient, emergency, inpatient), department,
  submitted_on, pa_refs, diagnoses, item_seq, service_name, service_category, invoice_no, sbs_code, mrn and
  visit_ref (encrypted in `Claim.identifiers`), days_supply, tooth, surface, admission and discharge dates;
  and the answer columns outcome, approved_amount, approved_qty, reason_codes, remark, decided_on.
- The money split (`src/rcm/claims/money.py`): when a sheet carries gross_amount, discount, patient_share,
  net_amount, payer_share or denied_amount, `amount` becomes what was claimed from the payer, and the item
  keeps the parts and the basis (`details.amount_basis`). Order of trust: the payer's own approved plus
  rejected amounts, a payer-share column, a net amount, gross less the discount and the patient's share. The
  patient's share comes off a net amount only when the row's sums prove the net still holds it; an amount of
  unknown make-up (`billed`, `gross`, `net_unproven`) is left as it is and named as such in the upload's
  answer (`amount_basis`). Amounts that cannot all be true refuse the row. A sheet with one amount column
  loads as before.
- An empty amount cell is an empty cell: the row is refused ("unit_price or amount is required"), never
  loaded as a number.
- `kind=nphies`: ClaimResponse items become claim decisions (a new round only when different, never twice);
  CommunicationRequest text lands on the held items. A prior-auth response with its request (the Claim with use
  `preauthorization`, which names the services) in the same file becomes `pa_records` rows; a rejected item, or a
  response without its request, is counted and not stored. A PaymentReconciliation line for a claim on file
  becomes a `claim_payments` row: cash, kept apart from the adjudication, per claim. An approval takes the
  patient and payer of a claim that cites it; only when none does is the Coverage's member number read and hashed
  at once. The Patient resource is never read; of an Organization only the insurer's name
  (`src/rcm/adapters/nphies.py`; tests use the IG's CC0 examples in `tests/data/nphies`).
- `kind=responses`: payers' answers in bulk for Denial Recovery.
- Privacy: member ids become HMAC(secret:tenant); diagnoses and document sections are encrypted; prod refuses
  uploads without `RCM_DATA_KEY`; a sandbox tenant refuses uploads (409 `sandbox_tenant`).

## The check

- `POST /v1/claims/check` takes JSON and stores nothing (callable with an API key, metered). `POST
  /v1/claims/{ref}/check?as_of=` checks a stored claim. A claim without an answer is a draft, checked as of
  today; an answered claim is checked as of its submission.
- `src/rcm/claims/context.py` builds each item's context through the recovery agent's tools, then
  `scrubber.py` names problems:
  - High: an approval exists but is not referenced; approval expired (AD-2-6); approval missing (BE-1-4);
    price above the contract (BE-1-3); filing window passed (AD-2-5); not covered (CV-2-1); excluded (CV-1-4);
    same-day duplicate (AD-2-4); SBS code retired or malformed (`NPHIES-VALIDATION`).
  - Medium: quantity above the approval (BE-1-5); window closing within 5 days; follow-up inside the free
    period (CV-1-9); required documents missing, named (SE-1-6); high MN rate without a justification
    (MN-1-1); the name reads as another SBS code (`CODING`); dental charting (`CODING`,
    `src/rcm/codes/dental.py`): a tooth that is not an FDI number (permanent 11 to 48, primary 51 to 85), a
    letter that is no surface, an occlusal surface on a front tooth or an incisal edge on a back tooth, and
    more "each additional surface" units than the surfaces on record less the first. The check reads `tooth`
    and `surface` from the sheet or from the JSON item; a line that gives neither raises nothing.
  - Info: billed below the contract; price changed by an amendment.

- Verdict: fix if any high, review if any medium, else ready. A problem whose value is unknown stays unknown,
  with a note on what could not be checked.
- Risk model (`src/rcm/claims/model.py`): one LightGBM head per family (authorization, billing, coverage,
  administrative, documentation, necessity); P(cut) = 1 - product of (1 - head); the largest head names the
  reason. Trained by `ml/train_claims_model.py` on the synthetic world (registry `models/registry/claims`).
- No risk number is shown while any head is trained on synthetic claims (`trained_on_real_claims()` false):
  the answer has no risk or expected cut, `numbers_shown` false and the note `risk_hidden`; the scrubber's
  problems stay (docs/reports/claims_model.md).

## Routes and screen

`GET /v1/claims?state=draft|answered|cut&payer&q&limit&offset&site`, `GET /v1/claims/{ref}`, `DELETE
/v1/claims/{ref}` (admin; uploaded claims and their papers), `POST /v1/claims/{ref}/documents` (201). Web:
`/claims` is the check; service codes are at `/documentation/codes`.

## SBS V3 codes

- Catalogue `src/rcm/codes/data/sbs_v3.json.gz`, built by `ml/build_sbs.py` from CHI's official Tabular List
  PDF (needs pdftotext): 9,937 active codes with descriptions, inclusions (never exclusions), block titles and
  chapters; 48 descriptions flagged `partial`.
- `SbsCatalog.validate(code, on)` (`src/rcm/codes/sbs.py`): active, not_active (with same-stem suggestions),
  bad_format, or not_checked before 2026-01-01.
- Matcher (`src/rcm/codes/matcher.py`, `default_matcher()` cached): BM25 with abbreviations on both sides and
  hospital synonyms at half weight, penalties for specimen, setting, panel, modality, negation and "Unlisted".
  "N lead" beside an ECG is an electrode. "high" needs strong coverage and margin and is never given to a code
  reached only through inclusion terms. The optional `rerank` (the configured model) only reorders the five
  candidates.
- Low-confidence suggestions stay visible with a warning, and a person always confirms: top-1 is right about
  seven times in ten on the untouched final set (docs/reports/sbs_mapping.md). Labelled sets live in
  `tests/data/sbs_*.csv`; do not tune on the final set. Re-measure: `python ml/evaluate_sbs_matcher.py`.
- Review queue `code_mappings` (suggested, confirmed, rejected, unmatched): `GET /v1/codes/mappings`, `POST
  /v1/codes/mappings/suggest` (never overwrites a decision), `PUT /v1/codes/mappings/{internal_code}`
  (confirms only active V3 codes; 422 `invalid_mapping`). Lookups: `GET /v1/codes/sbs/search?q&category`, `GET
  /v1/codes/sbs/{code}?on=`.
- The SBS check also feeds the Auditor through the national rule AD-SBS-NOT-ACTIVE.
- Not covered: SBS age and sex edits (not public) and drug codes (SFDA, GTIN).
