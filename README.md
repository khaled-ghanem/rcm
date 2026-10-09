# RCM denial prevention

Predicts, before a claim is submitted, whether each service line will be approved, partially approved
or rejected, and why. Advisory only: the payer decides.

## Architecture

```
raw export / Excel / API ──► canonical frame ──► claims_parser.clean_claims (one normalization path)
                                                     │
              features (FeatureBlock registry) ◄────┘
                   │
   LightGBM heads (cut, reject) ─► isotonic calibration ─► Predictor (full / no-clinical routing)
                   │
   rules (YAML, operator registry) ─► decision composer (green / yellow / red) ─► template explanations
                   │
        ScoringService ─► FastAPI (/v1/score, /v1/batches, /v1/models) ─► React UI
```

Layout: `src/rcm/{data,features,models,rules,decision,explain,batch,db,api,adapters}`, `rules/rules.yaml`,
`ml/` (training scripts), `web/` (UI), `docker/`, `tests/`.

## Quick start

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
make setup                                              # pip install -e ".[dev]"
make test
```

### With your real data

```bash
mkdir -p data/raw && cp "<path>/approval_data_sent_to_cand.csv" data/raw/
make clean-data          # raw csv -> data/processed/claims_clean.parquet (+ service_code_map.json)
make train               # trains full + no_clinical models, registers them, sets the production alias
make api                 # http://localhost:8000/docs
make web                 # http://localhost:5173
```

### Without real data (synthetic demo)

```bash
make demo && make api
```

### Docker

```bash
make demo        # or make train, so models/registry exists
make up          # api on :8000, UI on :8080, Postgres
```

## Extending

- **New features**: add `FeatureSpec` rows in `features/spec.py` and a `FeatureBlock` subclass decorated with
  `@register_block` (see `features/blocks/`). Leakage tests check every feature's source columns.
- **New rules**: add an entry to `rules/rules.yaml`. `hard` rules must carry measured `precision >= 0.98` and
  `support >= 200`; otherwise use `soft`. New condition operators: `@register_operator` in `rules/operators.py`.
- **New entry points** (FHIR, HL7, queue workers): convert to `CanonicalRequest` and call `ScoringService`.
- **New explanation language**: add a module with the same names as `explain/strings_en.py`.

## Safety rules built in

Post-decision columns never reach the model (`LEAKY_COLUMNS`); thresholds and calibration never touch the
validation split; the database stores hashes, flags and probabilities only; logs never contain request bodies;
the system never suggests ICD codes.
