# Matching hospital service names to SBS V3

Catalogue: SBS 3.0 from CHI's official Tabular List (9,937 active codes, 9,906 with a description, 48 flagged as scrambled by the PDF layout). Names: the most frequent non-pharmacy services of the SGH export, labelled from the official SBS texts (a code is right when it is one of the label's acceptable codes; panels list their component tests). Labels are the assistant's reading of the SBS texts and should be reviewed by a certified coder.

| set | role | names | top-1 | top-5 | top-1 by volume | top-5 by volume |
|---|---|---|---|---|---|---|
| gold | development (tuned on) | 71 | 100.0% | 100.0% | 100.0% | 100.0% |
| holdout | development (tuned on after a first look) | 50 | 96.0% | 98.0% | 95.9% | 97.7% |
| test | test used for one round of general fixes | 64 | 76.6% | 96.9% | 76.0% | 96.9% |
| final | untouched test, evaluated once | 53 | 69.8% | 90.6% | 70.4% | 90.9% |

Confidence of the first candidate (all sets): high: 21 of 22 right; low: 46 of 58 right; medium: 138 of 157 right; none: 0 of 1 right.

What it means: on names it has never seen, the right code is in the first five candidates about nine times in ten and first about seven in ten; so the matcher proposes and a person confirms (the review queue), and nothing is mapped automatically. Misses on the untouched set:

- HBS AG & HCV ABS (medium): ranked 73000-00-80, 73050-48-90, 73050-49-00; expected 73050-48-90, 73100-27-60
- PULPOTOMY (CHILDREN) (low): ranked 97414-01-00, 97414-00-00, 96031-00-00; expected 97414-00-00
- X-RAY HAND AP & LAT. & OBL. (medium): ranked 57506-04-11, 57518-00-21, 57506-04-21; expected 57506-04-21
- NEBULIZER (VENTOLINE/ ATROVENT) (none): ranked ; expected 92043-00-00
- X-RAY FEET AP & LAT. IN STANDING (BILATERAL) (low): ranked 58500-00-20, 57506-01-11, 57506-03-11; expected 57518-04-11
- FREE T4 (medium): ranked 73000-03-40, 73050-35-20, 73050-35-10; expected 73050-35-20
- 12 LEADS E.C.G. (low): ranked 73050-22-40, 11700-00-00, 96186-00-00; expected 11700-00-00
- FREE T4 (FT4) (medium): ranked 73000-03-40, 73050-35-20, 73050-35-10; expected 73050-35-20
- HBS AG & HCV AB (medium): ranked 73000-00-80, 73100-27-60, 73100-23-80; expected 73050-48-90, 73100-27-60
- X-RAY WRIST PA. & LAT. & OBLIQUE (medium): ranked 57506-03-11, 57506-03-21, 57518-00-21; expected 57506-03-21
- PTH INTACT (medium): ranked 41566-00-01, 41566-00-02, 73350-07-20; expected 73050-26-70
- DOPPLER. SCROTAL & TESTICULAR (low): ranked 96227-00-00, 96227-01-00, 61401-00-00; expected 55048-00-00
- HCG (HUMAN CHORIONIC GONADOTROPINS) (medium): ranked 73150-01-00, 73050-39-40, 73050-39-50; expected 73050-39-30, 73050-39-40, 73050-39-50
- CT. SPINE (DORSAL REGION) (medium): ranked 56220-00-00, 56221-00-00, 56223-00-00; expected 56221-00-00
- X-RAY ABDOMEN FLAT (KUB) (medium): ranked 58700-00-00, 36546-00-00, 58900-00-90; expected 58900-00-10, 58900-00-90
- ROOT CANAL TREATMENT 3 OR MORE (medium): ranked 97417-00-00, 97415-00-00, 40330-00-00; expected 97420-03-00
