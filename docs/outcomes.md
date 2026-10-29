# Denial Intelligence and Denial Recovery

Both sections read files that carry the payers' answers (status, approved amount, rejection reason). The Claim Auditor
never reads those columns; these two sections exist to read them.

## Flow
1. Upload (`POST /v1/batches?kind=adjudicated`). The worker checks the file really has answers (`detect_file_kind`);
   a file without them fails with a clear message ("upload it in the Claim Auditor").
2. `rcm.outcomes.ingest` turns every line into one outcomes row (`<batch>_outcomes.parquet` + summary). Copay or a
   contracted price on an approved line is **not** a denial. The Auditor is also run blind on the same lines, so the file
   shows what it would have caught.
3. All finished adjudicated files of a tenant are combined (`store.combine`); the same line in two files counts once.

## Intelligence (`GET /v1/outcomes/intelligence`)
KPIs with a 95% Wilson interval, monthly trend (edge months marked), reason groups with owner/fixability/action, ranked
opportunities (payer / service / department / category x reason) and the Auditor back-test.
A segment is ranked only with at least `min_lines` lines (default 30) and a rate whose interval lower bound is above the
portfolio rate. `what_if` = money kept had the segment been denied at the portfolio rate: an estimate of size, not a promise.

## Recovery (`/v1/outcomes/recovery/*`)
A case = one request + one reason (first CHI code, else reason group). Checklist and owner per reason group
(`rcm.outcomes.reasons`, wording in `rcm.outcomes.words`, both languages). Evidence: how often lines with the same payer
and reason were approved later in spite of a rejection code (shown only with >= 20 lines), and the team's own closed
cases (>= 5). Status, recovered amount and note are saved per case (`recovery_cases`, keyed by an HMAC of request+reason;
no patient data) and build the appeal history over time.

## Appeal letters (`POST /v1/outcomes/recovery/letter`)
Evidence (case facts only) -> Gemini JSON -> the same verifier as the advice (language, numbers and codes only from the
evidence, no promises, no links) -> otherwise a fixed template. Always a draft for a person to review and sign.


## 2026-10-27: the Denial X-ray and payer memory

- `rcm.outcomes.xray` + `ml/denial_xray.py`: one printable page (Arabic or English) from a payers' answers file:
  what is denied (with a Wilson interval), why (reason groups with owner, fixability and action), where (payer,
  department, service), the payers' first reason codes with the usual way back, the opportunities and the months.
  Aggregates only, groups of 20 lines or more, a banner when the data are synthetic.
- `rcm.outcomes.memory`: from the same answer files, per payer and service, how many lines were answered and denied,
  with the first reason codes; shown beside each Auditor line and returned by `/v1/score`. Codes and counts only.
