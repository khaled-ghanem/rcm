# Denial Insights and the Denial X-ray

Insights reads the payers' answer files and shows where money is lost, why, and what to fix first. The Denial
X-ray is the same numbers on one printable page for a prospect. Profiles `insights` (answer files read without
the prediction model, so no back-test) and `suite`.

## Input

- The answers file is uploaded as `POST /v1/batches?kind=adjudicated` in the export layout (see
  [prior_auth.md](prior_auth.md), "The raw export and the one normalizer"); a file is adjudicated when at
  least half its lines carry a status. Web: `components/outcomes/AnswersUpload.tsx`.
- A sheet in another layout (a hospital's or an RCM company's own rejections sheet) is rewritten in the export
  layout at upload by `src/rcm/adapters/sheet.py` with the claims reader and the column mapper: the request
  amount is the amount claimed from the payer, the status goes in the export's words, a claim number that is
  not all digits gets a running request number, and no patient name or number is carried. The mapper must be
  sure (names found, date order read from the values, or a layout the organization confirmed in Recovery or
  Claim Check); otherwise the upload answers 422 `layout_not_recognized` with what is missing. The Auditor's
  batch upload takes the same path.
- `src/rcm/outcomes/ingest.py` writes one outcomes row per line plus a blind Auditor score of the same line
  (light, p_cut, assessed) for the back-test.
- `outcomes/store.combine` merges the tenant's finished answer files, deduplicated on request, service code
  and service name, newest kept.

## Intelligence

`build_intelligence` (`src/rcm/outcomes/intelligence.py`):

- KPIs with 95% Wilson intervals; the monthly trend (edge months under 0.3 of the median are dropped); reasons
  with owner, fixability and action (`outcomes/reasons.py`); opportunities; the back-test of the Auditor.
- Opportunities are ranked by `what_if` over payer, service, department and service category. A segment needs
  at least `min_lines` (30 by default) and a Wilson low above the overall rate; the top 10 are shown.
- Filters (`apply_filters`): months, payer, reason group, department, service, category. A reason filter keeps
  every line and counts only that reason's denials (and late approvals), so rates keep their denominator.
- Breakdowns show groups of at least 20 lines (`MIN_CELL`), 15 at most, most money lost first.
- In a synthetic tenant the back-test on drawn answers is dropped and `measured` (the Auditor's real hold-out)
  is returned instead.

## Routes and screen

- `GET /v1/outcomes/intelligence?lang&from_month&to_month&payer&reason&department&service&category&min_lines
  &top` (viewer).
- `GET /v1/outcomes/lines` (viewer): the denied lines of the same filters, most money first, 25 per page. The
  payer's remark is never sent.
- Recovery cases from answer files: `GET /v1/outcomes/recovery/cases`, `/summary`, `PUT /status`, `POST
  /letter`. A case is one request plus its first CHI code (else its reason group); status lives in
  `recovery_cases`. Letters use the configured model through the advice verifier, else a fixed English and
  Arabic template (`outcomes/appeal.py`).
- Web: `/insights` (`IntelligencePage`). Filters live in the URL; month bars, reason bars, rows and
  opportunities are buttons that set them; chips remove them. `MeasuredCard` shows in a synthetic tenant.

## Denial X-ray

- `python ml/denial_xray.py --raw answers.csv --out xray.html [--lang ar|en] [--organization N] [--synthetic]`
  (`src/rcm/outcomes/xray.py`). One self-contained printable HTML page in Arabic or English.
- It shows the Insights numbers: KPIs with intervals, reasons with owner and usual action, payer, department
  and service breakdowns, each payer's first reason codes with the usual way back (`ROUTE_HINTS`), what-if
  opportunities and months.
- Aggregates only: no line, patient, member, diagnosis or remark; groups of at least 20 lines; a "synthetic"
  banner on every page when `--synthetic` is set. It has no line list and no "recoverable before the
  deadline": those come from Denial Recovery's triage.
- Command line only, no API route. A sample input: `python ml/make_demo_export.py --out x.csv`.

## Payer memory

- `src/rcm/outcomes/memory.py`: per payer and service code (else service name) at the organization: lines,
  denied, a Wilson interval, the first two reason codes and their share, months covered. Groups of at least
  20.
- Built from the tenant's answer files (cached per set of files, 64 tenants). Added at read time to
  `/v1/batches/{id}/lines` and to every `/v1/score` line as `payer_memory`, and shown in the line drawer.
- Organization-wide: contracts are signed with the organization. Codes and counts only.
