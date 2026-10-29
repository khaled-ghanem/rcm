# Denial Recovery: the two-stage intake (2026-10-29)

The owner's brief (the "NPHIES denial agent blueprint" and two notes, 2026-10-29): a standalone service, not wired into
the hospital's systems, that takes the denials file (and, later, one paper per line) and works it the way a denial
specialist does, ending in a proposed answer or action. Two stages:

1. **Smart triage and document router.** Only the denials are uploaded (claims with the payers' answers as Excel/CSV, or
   the payers' NPHIES messages). Every denied line lands in one bucket with its next step; a line that needs evidence
   asks for exactly one named paper, never "the medical file".
2. **Clinical adjudication.** When that paper is uploaded, the agent reads it: if it is enough, the justification and the
   NPHIES message are ready; if not, a precise question goes to the treating doctor. Nothing is invented.

The deterministic agent stays the source of truth: stage 1 is the agent's own investigation (playbooks, tools,
evidence) read as a specialist's triage, and a paper read in stage 2 feeds back into the agent's package.

## Stage 1: the buckets (`rcm/recovery_agent/triage.py`)

| Bucket | What lands there | NPHIES pathway |
|---|---|---|
| **ready** (no paper) | an appeal the agent can make from what is on file (approval, contract, payments, coverage, filing date, record); a claim sent with wrong information (approval number missing, diagnosis coding AD-1-1..AD-1-4, diagnosis type SE-1-7, an uncovered diagnosis CV-1-3 the coder can fix); a technical NPHIES error (numeric error code: the message was excluded, never adjudicated); a denial with no usable reason | re-adjudication Communication; cancel (WI) and a new claim; fix and resend; ask the payer for the reason (art. 98) |
| **document** (one paper) | the record lacks what the payer needs (medical necessity, documentation codes, proof the service was done, a follow-up that was a new complaint); no approval on file (its notice); no contract on file (the administrator uploads it once) | re-adjudication Communication, or a Communication answering the payer's CommunicationRequest; cancel and reissue for an approval notice; dispute for the contract |
| **close** | the denial is right: true duplicate, filed late, member not covered, approval expired or used, above the contract price, excluded service | do not resubmit; the team where it started is named (registration, approvals, coding, documentation, billing, coverage, integration) |
| **review** | a reason no playbook covers yet (CV-3-2, CV-4-8, CV-1-8 ...) | a person decides |

The blueprint had three buckets; the fourth (review) is there so a code the agent does not understand is never forced
into "ready" or "close". Lines also carry the deadline (payer setting, else the contract's resubmission clause, else 15
days under CHI art. 90-13; none while a sent package waits for the payer), the claim's package, and the money. They are
sorted by bucket, then live deadlines first, then lines waiting for the payer, then lapsed deadlines, the larger amount
first. The triage is computed once per change of the tenant's claims, answers, documents, papers read, packages or
knowledge base (`revision`), kept for 32 tenant x branch views: ~6 s for the sandbox's 2,385 lines, then ~10 ms.

### Which paper (`rcm/recovery_agent/router.py`)

Three facts decide, as a specialist decides: the payer's words, the code, and for medical necessity the kind of service
(SBS chapter, else category and name) and of visit (AMB / EMER / IMP).

| Situation | The one paper | What makes it enough |
|---|---|---|
| the payer's note or request names a paper ("attach the ECG") | that paper | its own content (the result, the plan, the approval number ...) |
| SE-1-1 vital signs, SE-1-2 history of present illness, SE-1-3 chief complaint, SE-1-4 examination, SE-1-5 past history, SE-1-8 treatment plan, SE-1-9 quantity | the visit's note, vital signs record, treatment plan or prescription | the element the code names |
| SE-1-6 investigation result | the radiology report, ECG or lab result of the service | the result |
| BE-1-2 service not performed | operative report / lab result / radiology report / dispensing record / visit note | the service named, done |
| BE-1-4 / BE-1-5 / AD-2-6 with no approval on file | the prior-authorization response | the approval number and the service |
| MN, inpatient | discharge summary | why the patient was admitted, and why this service |
| MN, procedure | operative report (or the clinic note for a clinic procedure) | why this service |
| MN, emergency | the emergency physician's note | why this service, and the examination |
| MN, medicine | the lab result or the clinic note | why this service |
| MN, scan in the clinic | the visit's note | why this service, and the examination |
| MN, lab test or anything else in the clinic | the visit's note | why this service |
| CV-1-9 free follow-up | this visit's note | a new complaint and when it started |

Each request says why the paper answers the payer and what the agent will look for; the elements that decide are
marked "needed", the rest are quoted when they are there.

## Stage 2: reading the paper (`extract.py`, `sufficiency.py`)

- **Reading.** PDF with a text layer (pypdf, page by page as "p1", "p2" ...), Word (.docx) or text (UTF-8, UTF-16 with
  its mark, Windows Arabic), up to 15 MB and 60 pages; or pasted text; or a paper already on file. A scan or a photo is
  refused with a plain message in both languages: OCR is not built, and guessing at a scan would put words in a
  doctor's mouth.
- **The gate.** The paper is split into its own sentences (a full stop followed by a space, so "TSH 9.8" stays whole)
  and each element is looked for. Pertinent negatives do not count ("no fever, weight loss or night pain", "denies chest
  pain", "MRI not indicated"); a clause after "but" starts afresh. An abnormal result needs a qualifier next to what was
  measured ("HbA1c elevated", "positive culture"): "BP 149/90 mmHg" is a vital sign and "low back pain" is not a result.
  A sentence that says it is the examination ("O/E: ...", "On examination ...") is preferred to a history that mentions
  a finding word ("pain and swelling for 6 weeks").
  **For medical necessity the standard is the agent's own (`reader.py`):** a sentence that names this service with a
  statement of need, and a clinical reason in it or in the sentence before. An order line ("Ordered: MRI BRAIN"), a vague
  aim ("requested to rule out pathology") and a reason written for another service of the claim (another service's
  name is taken out first, so "IRON" is not read inside "TIBC (TOTAL IRON BINDING CAPACITY)") do not count. Every quote
  is a piece of the paper, as written. A language model may add quotes the rules missed, kept only when they are in the
  paper word for word (and, for the reason, only when they name the service); the API reads by rules only (it waits for
  no model) and a synthetic tenant never sends a paper to a model.
- **Not enough: the question to the doctor (CDI).** What the paper records, what it does not say, and how to add it
  honestly: a dated addendum marked as an addendum, or a plain "it was not assessed", in which case nothing is sent.
- **Enough: the justification**, four parts in English (what is sent) and Arabic: the reference (claim, item, service,
  code and its official meaning); the clinical evidence, quoted with the paper's name and page; what supports it on file
  (the payer's own request when it named the paper; CHI art. 90-13 when the regulation is in the knowledge base); the
  request (re-adjudicate the item, the amount). Every number, date and code is checked with the agent's token rule; any
  that is in neither the claim nor the paper is listed for the reviewer (`unsupported`, empty in every test).
- **The NPHIES message.** A Communication with reasonCode `re-adjudication` about the claim, the justification as
  `payload.contentString` and the paper as `payload.contentAttachment`; the notes say what the provider's integration
  adds (identifier, subject, sender, recipient, the claim's own identifier with its system, the message Bundle, the
  file's data) and, when the payer asked, to put its CommunicationRequest in `basedOn`.
- **An approval notice** with its number becomes a correction instead: cancel the claim (WI) and send it again with
  `Claim.insurance.preAuthRef` = that number.
- **Kept or not.** For a real organization the paper's text is stored as a claim document (encrypted with
  RCM_DATA_KEY; prod refuses without it) and the reading as `recovery_resolutions` (encrypted), so the line moves to
  "ready" and the agent's package cites the paper (`Investigator._uploaded` for SE and MN: the quoted sentences are the
  evidence, the route re-adjudication, or information when the payer asked). The file itself is never kept. A synthetic
  tenant reads and keeps nothing. Every reading is audited (claim, item, paper kind, verdict; never text).

## NPHIES facts behind it (checked 2026-10-29)

- IG package nphies-fs 1.0.0 (2025-12-03, CC0; sha256 78f02cd955aaeb9d0a82bffa32eca4422dac0e38f5893c87f8233e35509695fb):
  communication-reason codes info-correct, missing-attach, missing-info, re-adjudication ("Claim Re-adjudication
  Request"); Communication `about` 1..1, `payload` 1..*, slices string / attachment / reference, `reasonCode` optional and
  bound to communication-reason; the IG's example Communication answering a CommunicationRequest puts it in `basedOn`
  and the claim in `about` (the Information Submission page says `about`); adjudication-reason meanings (AD-1-1..AD-1-4,
  BE-1-2..BE-1-6, MN-1-1, SE-1-1..SE-1-9, CV-1-3, CV-3-2, AD-2-4, AD-2-5); 100 adjudication-error codes
  (src/rcm/explain/data/nphies_errors.json). **There is no ClaimItemSequence extension in the package.**
- NPHIES "Claim Re-submission" guide (portal.nphies.sa/ig/Claim%20Re-submission%20Guide.pdf, February 2024; sha256
  8e1bd63800e439ebabe00538b581e7d06a69a17a4bcb807d8df8551a90c46abc): an appeal of a rejected or partly approved service
  with supporting information goes as a Communication with reasonCode re-adjudication naming the item ("ClaimItemSequence
  extension"); the payer reissues the ClaimResponse (reissue-reason adjudication) or sends a CommunicationRequest
  (category notification) with its reason; a claim with wrong information is cancelled (reasonCode WI) and sent again.
  The action sheet (`sheet.py`) follows it since 2026-10-29: justified -> re-adjudication Communication; corrected ->
  cancel (WI) + a new claim related to the original as "prior" with all its services (the IG's claim use case).

## Where the blueprint was changed

1. The ClaimItemSequence extension it names is not defined in the published IG package: the item number is written in
   the text and the extension is left to the provider's integration, never invented.
2. A fourth bucket, review, for reasons no playbook covers; they are not forced into ready or close.
3. The sufficiency gate is deterministic and verbatim; a model is optional, its quotes kept only when found word for
   word; the API path uses no model.
4. "Policy alignment" cites only what is on file: the payer's own words and the CHI regulation in the knowledge base. No
   clinical guideline is quoted that the agent has not read; a criteria library per service is the next step (the
   clinical reviewer, docs/denial_specialist.md).
5. Cancel and reissue is only for wrong information (approval number, coding); an appeal with supporting information
   goes by Communication, as the NPHIES guide says.
6. Excluded lines (numeric NPHIES error codes) are their own path: fix and resend, no letter.

## Measured (sandbox world v1-s7-n6000-fc569d, 2026-10-29)

- 2,385 denied lines: ready 1,111 (SAR 415,361), one paper 696 (SAR 232,936), close 578 (SAR 231,544), review 0 (the
  world has playbook codes only; real data has review lines). Papers asked: emergency note 183, lab result 169, approval
  notice 114, visit note 114, contract 87, operative report 22 ...; 440 of the 696 have a paper of that kind on file.
- The gate against the world's answer key on the 263 medical-necessity lines with a paper on file: precision 1.000 (no
  unjustified record called enough), recall 0.840 (0.859 after the bench's fixes). Before tightening it called 417 of 440 unjustified papers enough
  (vital signs read as results, "Ordered: X" read as a reason, decimals splitting sentences, another service's reason).
- Tests: tests/unit/recovery_agent/test_two_stage.py (router, gate, negatives, decoys, model quotes, texts, files,
  triage, workbook), tests/api/test_recovery_routes.py (a real organization's whole loop, errors, the sandbox),
  web/src/test/triage.test.tsx.

## The test bench (2026-10-29, `rcm/recovery_agent/evaluation/bench.py`)

29 designed denied lines (claims `SAMPLE-01` .. `SAMPLE-29`) with what a denial specialist would do, covering every
bucket and path: an NPHIES error, coding (AD-1-2, SE-1-7, CV-1-3), an approval on file not linked, coverage on file, the
need already documented, no reason; medical necessity in the clinic (scan, lab, medicine), the emergency, an admission
and a surgery; SE-1-1 / SE-1-4 / SE-1-6 / SE-1-8; a payer asking for the ECG; service not performed; no approval on
file; a free follow-up; no contract; a true duplicate, coverage ended, approval expired, quantity above the approval;
CV-3-2 and CV-4-8 for a person. 22 sample papers as a hospital's system prints them (PDF wrapped over lines, Word,
text, an Arabic note, a scan) with the reading each should get: enough, not enough (no reason, only negatives, only the
order line, a reason written for another service, no vital signs, a vague aim) or unreadable.

- `python -m rcm.recovery_agent.evaluation.bench --tenant sandbox --write [--report docs/reports/intake_evaluation.md]`
  writes the cases into a synthetic tenant (dated from today, so they head each bucket) and measures them; the demo's
  nightly reset (ml/reset_demo.py) writes them after the world. tests/unit/recovery_agent/test_bench.py runs the whole
  bench in CI: a change that breaks one case fails the build.
- In the demo: a "Test cases" panel on the denied lines (run all, expected vs the agent, per case), and in each sample
  line's drawer its papers to download or read in one click. `GET /v1/recovery/bench[?run=true]`,
  `GET /v1/recovery/bench/papers/{key}` (viewer, a synthetic organization only: 409 `not_synthetic`).
- Result 2026-10-29: 29 of 29 lines, 22 of 22 papers (docs/reports/intake_evaluation.md). Building it found three real
  faults, now fixed: "WITHOUT CONTRAST" in a service name read as a negation; an operative report's reason two sentences
  before the statement of need (the gate now looks back two sentences, none about another service); a code's official
  meaning (CV-1-9 "14-day") flagged as an invented number. And one in reading PDFs: a sentence wrapped over printed lines
  was cut at each line (lines that do not end a sentence are joined now). The world check stays at precision 1.000,
  recall now 0.859 (a lab paper's label "Requested for: X" is not a statement of need).
- What it is not: designed cases show the agent does what a specialist would on these situations; how often real
  denials look like them, and how well the agent does on them, needs real denials labelled by a specialist.

## API and web

- `GET /v1/recovery/triage?bucket=&payer=&owner=&q=&limit=&offset=&site=` (viewer): `summary` (every line in reach),
  `lines`, `total`, `payers`, `synthetic`.
- `GET /v1/recovery/triage.xlsx?lang=en|ar&...` (viewer): the lines, the justifications, the doctors' queries.
- `POST /v1/recovery/claims/{ref}/items/{seq}/evaluate` (operator; recovery preparer), multipart `file` or `text` or
  `doc_ref`: 422 `unreadable_document` (details[0].ar is the Arabic message), 409 `no_paper_needed`, 422
  `invalid_request`, 404 `not_found`, 503 `data_key`.
- Web: Denial Recovery opens on "Denied lines" (`/recovery`, TriagePanel): four bucket cards (money, lines, claims), the
  teams where closed denials started, filters, Excel; a line opens TriageDrawer: what the payer said, what to do, the
  one paper (what the agent looks for, papers on file, upload or paste), the reading (verdict, quotes, what is missing,
  the text in either language, the Communication JSON and its notes), and the claim's package. The claims queue moved to
  `/recovery/queue`.

## Not built yet

OCR for scans; the payer-policy and clinical-criteria library (the clinical reviewer); model reading in the background
(like the package refiner); the NPHIES importer keeping error responses as numeric codes (the triage already handles
them); the contact log and follow-up dates; shadowing real specialists to tune the router and the gate.
