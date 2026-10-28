# Standard codes: SBS V3 validity and mapping hospital codes (roadmap phase 2)

Built 2026-10-23. Code in `src/rcm/codes/` (sbs_parse, sbs, matcher, mapping), `src/rcm/api/code_routes.py`, the
"Service codes" tab of `/claims`. Measured in [reports/sbs_mapping.md](reports/sbs_mapping.md).

## Why it returns money

From **1 January 2026 only SBS V3 codes are valid** for services billed to Saudi payers (CHI; 9,937 active codes, 412
retired). NPHIES rejects a claim that carries a retired or malformed code before any payer reads it: the claim must be
corrected and resent, and the filing window keeps running. A code that does not match the service (a brain MRI code on a
lumbar MRI) draws a denial or an audit. Hospitals bill with internal codes and keep a map to SBS; this layer checks the
codes and builds or repairs the map.

## The catalogue (`codes/sbs_parse.py`, `codes/sbs.py`, `ml/build_sbs.py`)

CHI publishes V3 as a PDF book ([Tabular List](https://www.chi.gov.sa/Rules/DocLib2/SBS_V3_Tabular%20List.pdf)); the
Excel / CSV release files named in its implementation guide are not publicly posted. `ml/build_sbs.py` downloads the
book, reads it with `pdftotext -layout` and writes `src/rcm/codes/data/sbs_v3.json.gz` (244 KB, committed, attributed
"Source: Council of Health Insurance"). The book's appendix code list gives the authoritative active set (9,937 codes,
the official count) with blocks; the body gives each code its description, synonyms and inclusion terms (exclusion
notes are kept out on purpose), its block title and chapter (from the running page header). 31 codes appear only in
the appendix and 48 descriptions are scrambled by the PDF layout: those are flagged `partial` and never matched with
"high" confidence.

`SbsCatalog.validate(code, on)`: `active`; `not_active` (retired or never existed) with suggestions from the same
5-digit stem (the same middle pair, the "-00" code V3 made of retired unilateral/bilateral pairs, the nearest number;
suggestions only, the official map is in CHI's technical list); `bad_format`; `not_checked` for services before
2026-01-01 (V2, whose list is not published openly).

Not covered yet: the age and sex edits of CHI's technical list (not public; NPHIES reasons AD-3-7 / AD-3-8 would
follow), and drugs (SFDA / GTIN: SFDA publishes no downloadable list with GTINs; the hospital's own formulary file is
the way in).

## Matching a hospital's service names (`codes/matcher.py`)

BM25 over each code's description (counted twice), synonyms and block title, after the same normalisation on both
sides: British / American spelling, dotted abbreviations (I.V., E.C.G.), common lab, imaging and dental abbreviations
(CBC, HbA1c, SGPT, TSH, MRI, CT, US, OPG, HBsAg, HCV...), typos seen in real lists (LUMBER, ANAMOLY), a light stem and
medical endings (psychiatric / psychiatrist). Hospital-side synonyms (consultation = office assessment, filling =
direct restoration, KUB = urinary tract, 2 sides = bilateral) apply to names only and count half. Rules that follow
coding practice rank candidates down: another specimen (urine, stool) or a narrower setting (dental, neonate, home) than
the name says, a panel for a single-test name, another imaging modality, a code with what the name is "without", an
"Unlisted" catch-all; an unqualified lab name means the total (CK -> total CK); radiography views are counted
(AP & LAT & OBL = 3 views). An optional language model (`rerank`, the configured reader model) chooses among the five
candidates only; a code outside them is dropped.

Results on frequent SGH names labelled from the official texts: on the **untouched set, the right code is first 70% of
the time and in the first five 91%**; "high" confidence is right 21 times in 22 across all sets. So the matcher
proposes and a person decides. The labels are the assistant's reading of the SBS texts and should be reviewed by a
certified coder; `python ml/evaluate_sbs_matcher.py [--rerank]` re-measures.

## The review queue (`codes/mapping.py`, table `code_mappings`)

`POST /v1/codes/mappings/suggest` (items, or `from_claims: true` for every service in the tenant's stored claims,
optional `rerank`) proposes codes, most billed first; it never overwrites a person's decision. `PUT
/v1/codes/mappings/{internal_code}` confirms (only active V3 codes; several codes for a panel billed as components) or
rejects. `GET /v1/codes/mappings`, `GET /v1/codes/sbs/search?q=`, `GET /v1/codes/sbs/{code}?on=`.

## In the claim check

Each item's SBS code is its own (`sbs_code` column of the claims upload, or of the JSON check), else the confirmed
mapping of its internal code, else the service code itself when it is SBS-shaped. Then: a retired code is a **high**
problem `NPHIES-VALIDATION` naming active siblings; a malformed one too; an active code that the service name clearly
contradicts (the matcher is sure of another code and the given one explains clearly less of the name) is a **medium**
`CODING` problem. Items with no known SBS code on services from 2026 add a note ("confirm the mappings"), never a
problem.


## 2026-10-27: ECG leads and inclusion terms

From the dictation review: "12-lead ECG" matched the blood lead measurement. In names, "12 / 15 / 18 lead" means an ECG
and "lead" beside an ECG is an electrode (pacemakers have 1 to 3 leads, so other counts are left alone). A candidate
whose own description shares no word with the name, reached only through its inclusion terms ("Resting ECG" is listed
under the cardiovascular stress test), is never "high". On the labelled sets nothing else moved; `final` went from
69.8% to 71.7% top-1 because one of its names is "12 LEADS E.C.G." (the rule came from the review, not from `final`).
Low-confidence suggestions stay visible: the first one is right 46 times in 57.
