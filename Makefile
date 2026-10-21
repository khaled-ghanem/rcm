PY ?= python
RAW ?= data/raw/approval_data_sent_to_cand.csv

.PHONY: text-supervised tradeoff coverage-doc setup test lint typecheck clean-data train evaluate tune pseudo-member text-experiment reason-weights mine-rules demo api worker web up down

setup:
	$(PY) -m pip install -e ".[dev]"

test:
	$(PY) -m pytest tests -q

lint:
	ruff check src tests

typecheck:
	mypy src

clean-data:
	$(PY) -m rcm.data.clean_cli --raw $(RAW) --out data/processed/claims_clean.parquet

evaluate:
	$(PY) ml/evaluate_holdout.py

tune:
	$(PY) ml/tune.py

train:
	$(PY) ml/train_final.py $(if $(PARAMS),--params $(PARAMS))

reason-weights:
	$(PY) ml/experiment_reason_weights.py

text-experiment:
	$(PY) ml/experiment_text.py

pseudo-member:
	$(PY) ml/experiment_pseudo_member.py

mine-rules:
	$(PY) ml/mine_rules.py

demo:
	$(PY) ml/make_demo_bundle.py

api:
	uvicorn rcm.api.app:create_app --factory --host 0.0.0.0 --port 8000 --reload

worker:
	$(PY) -m rcm.worker.run

web:
	cd web && npm install && npm run dev

up:
	docker compose -f docker/docker-compose.yml up --build

down:
	docker compose -f docker/docker-compose.yml down

coverage-doc:  ## regenerate section D of docs/rule_coverage.md from the NPHIES dictionary
	python ml/build_code_coverage_doc.py

tradeoff:  ## alert-threshold trade-off table for the no_clinical model (no retraining)
	$(PY) ml/threshold_tradeoff.py

text-supervised:  ## experiment: supervised text model (out-of-fold) for the cut model and medical necessity
	$(PY) ml/experiment_text_supervised.py
