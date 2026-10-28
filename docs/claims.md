# Claims: data, the check before sending, the risk model and the workbench

Steps F-H of [claims_and_recovery_architecture.md](claims_and_recovery_architecture.md), built 2026-10-23. Code in
`src/rcm/claims/` (context, scrubber, model, ingest, service), `src/rcm/db/crypto.py`, `src/rcm/api/claims_routes.py` and
the web page `/claims` (`web/src/pages/ClaimsPage.tsx`, `web/src/components/claims/`). The recovery agent that works the
denials: [recovery_agent.md](recovery_agent.md).

## Loading a hospital's data (`claims/ingest.py`, `POST /v1/claims/upload?kind=claims|approvals|coverage`)

Excel or CSV, dates as ISO `YYYY-MM-DD` (a day/month order is never guessed). Column names ignore case and spaces.

| kind | required | optional |
|---|---|---|
| claims (one row per item) | claim_ref, payer, service_date, service_code, quantity, unit_price or amount | member_id, encounter_type (outpatient / emergency / inpatient), department, submitted_on, pa_refs (`;`), diagnoses (`;`), item_seq, service_name, service_category, invoice_no; with the payer's answer: outcome (approved / partial / denied), approved_amount, approved_qty, reason_codes (`;`), remark, decided_on |
| approvals | pa_ref, member_id, payer, service_code, approved_qty, decided_on, valid_until | requested_qty, status |
| coverage | member_id, payer, policy_start, policy_end | policy_class |

* Every bad row is refused with its row number and nothing is half-loaded. A claim already loaded needs `replace=true`.
* The patient identifier never reaches the database: `member_id` becomes an HMAC keyed with the deployment secret and
  the tenant, so the same patient matches across claims, approvals and coverage of one hospital and never across
  hospitals. Payer names are normalized like every other upload (NCCI is Tawuniya).
* A claim without an answer is a **draft** (its `submitted_on` defaults to the service date); the check reads it as of
  today. An answered claim is read as of its submission, which is what was knowable then.
* Document text: `POST /v1/claims/{ref}/documents` (`doc_type`, `title`, `text`, `attached`), split into sections at
  blank lines.
* A sandbox tenant (synthetic world) refuses real data (409 `sandbox_tenant`); `DELETE /v1/claims/{ref}` (admin) removes
  an uploaded claim with its items, answers and documents (synthetic claims cannot be deleted one by one).

### Encryption at rest (`db/crypto.py`)

`claims.diagnoses` and `claim_documents.sections` are `EncryptedJSON` columns: with `RCM_DATA_KEY` set (a Fernet key;
several separated by commas rotate keys: the first encrypts, all decrypt) they are stored as `{"enc": token}` and
decrypted on read, so the tools, the agent and the check see plain values. Without a key they stay plain JSON, which is
for synthetic data only: **in prod, nothing is loaded without the key**. A missing or wrong key on encrypted rows is a
clear 503 `data_key`, never silent garbage. Make a key with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

## The check before sending (`POST /v1/claims/{ref}/check`, `POST /v1/claims/check`)

A stored claim by reference, or a claim sent as JSON (payer, member_id, encounter_type, service_date, submitted_on,
pa_refs, items, documents), which is never stored. Both build the same **claim context** (`claims/context.py`) through
the recovery agent's tools, so the check and the agent never disagree about what is on file. Per item it reads: national
PA category or the payer's threshold, approvals referenced / available but not referenced (named) / expired / short in
quantity, the contract price on the date (and whether an amendment changed it), the filing window (payer setting, else
contract, else the national 30 days), coverage on the date, contract exclusions, duplicates, follow-ups, the documents the
contract requires, the payer's medical-necessity rate for the service (history, smoothed, the claim itself left out), and
whether the attached documents or the record justify the service. Unknown facts stay unknown (no contract means "price
unknown", never "price fine").

The **scrubber** (`claims/scrubber.py`) turns the context into problems: `high` (the payer will deny it: an approval to
add, named; approval expired; no approval where one is needed; price above the contract; window passed; member not
covered; excluded service; same-day duplicate), `medium` (quantity above the approval, window closing within 5 days,
follow-up within the free period, required documents not attached, a high medical-necessity rate with nothing attached
that justifies the service) and `info` (billed below the contract price; a price changed by an amendment). Every problem
names the NPHIES code it would draw and the fix, in English and Arabic.

The answer: a verdict (`fix` / `review` / `ready`), the amount on items the payer will deny, the expected cut from the
risk model, "fix first" (problems by severity, then amount), every item with its problems, risk and (for answered claims)
the payer's actual answer, and **notes on what could not be checked** (no contract, window assumed, PA need unknown, no
coverage on file, no payer history, a synthetic model).

## The risk model (`claims/model.py`, `ml/train_claims_model.py`)

One LightGBM head per reason family on mechanism columns only (authorization, billing, coverage, administrative,
documentation, necessity); P(cut) = 1 - product of (1 - head risk); the largest head names the reason. Trained on the
synthetic world (necessity's main signal, the payer's MN rate, is drawn from the real PA data). Latest:
[reports/claims_model.md](reports/claims_model.md) (version 20261023-042719, combined test ROC-AUC 0.864; scrubber high
flags precision 0.87). The API loads `models/registry/claims` alias `production` when it exists and checks without it
otherwise. Every risk carries its provenance; the check says the numbers are indicative until the heads are retrained on
the hospital's own answered claims (readiness gate: a head switches to `real` when it beats its synthetic version on the
client's held-out months; to build when a client's answered claims exist).

## The workbench (`/claims`, Arabic and English)

* **Recover denials**: the agent's work queue. Every denied claim has its deadline to answer (payer setting, else the
  contract's resubmission clause, else 15 days, CHI art. 90-13). Live deadlines come first (soonest first), then sent
  packages whose payer is late (art. 90-14, marked "late: escalate"), then answers awaited, then lapsed deadlines, larger
  expected recovery first within each group. KPIs from the server: claims, denied amount, expected recovery of open
  packages, recovered. Same-payer-same-reason groups above SAR 1,000 are listed as bulk-dispute candidates.
  The drawer shows the agent's decision per item (action, route, reason, chance, its note in the reader's language),
  the work before sending (owner and task), both letters (editable while a draft; edits are re-verified on approval),
  corrections and attachments, the evidence list with tool and model calls, then approve / reject / prepare again,
  mark as sent, record the payer's answer per item, and prepare the next round.
* **Check before sending**: a stored draft, or a claim typed in (nothing stored), with the report above.
* **Load data**: the three uploads with their columns; viewers can look but not load.

Local look at the sandbox world: `RCM_API_TARGET=http://localhost:8000 VITE_DEV_TENANT=sandbox npm run dev` in `web/`
(the dev sign-in then uses the sandbox tenant; `RCM_API_TARGET` points the dev proxy at another API port).

## Standard codes

Every item's SBS code is checked against SBS V3 (mandatory from 1 January 2026): a retired or malformed code is a high
problem (NPHIES rejects the claim), a code the service name clearly contradicts is a medium coding problem, and internal
codes are mapped through the review queue. Details: [codes.md](codes.md).

## Not built yet

* The readiness gate and per-head retraining on a client's answered claims (needs that data).
* Underpayment detection on items marked approved (needs the patient share per item; approved < billed is often co-pay).
* A whole-item BE-1-5 denial still leaves the approved quantity payable by a corrected resubmission; the world only
  models payers that pay the approved quantity, so the agent closes the excess. Add a world variant and a playbook branch
  when a client's data shows whole-item quantity denials.
* NPHIES message adapters (ClaimResponse in, Claim/Communication out) and the API channel for the check.


## 2026-10-27: no synthetic risk number, named documents, NPHIES answers in

- While every head of the claims model learned from synthetic claims (`claims.model.trained_on_real_claims()` False),
  the check returns no risk number and no expected cut (`model.numbers_shown` false, note `risk_hidden`); the
  scrubber's problems, which come from approvals, contracts and coverage, stay.
- SE-1-6 names the documents still missing (`ItemContext.missing_docs`), in English and Arabic.
- `POST /v1/claims/upload?kind=nphies` (rcm.adapters.nphies) takes the payers' FHIR messages: ClaimResponse items become
  claim decisions (adjudication-outcome; `eligible` as the approved amount; approved-quantity; adjudication-reason codes;
  the notes an item points at) on the claims on file, a new round when the answer differs, never twice; a
  CommunicationRequest's text lands on the items it holds up. Patient, Coverage and Organization resources are never
  read; prior-authorization responses and pended items are counted, not stored. Tested on the NPHIES IG's examples
  (tests/data/nphies).
