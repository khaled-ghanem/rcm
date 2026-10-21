# Update: novelty checks, outlier guard, reason model, tuning, worker

Copy these files over your repo (same relative paths). NEW files are additions; the rest replace the old ones.
Then: `pip install -e ".[dev]"` (adds optuna), delete the dev database `rcm.db` (or run `alembic upgrade head`),
`make train`, `make evaluate`, `make pseudo-member`.
