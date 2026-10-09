PY ?= python
RAW ?= data/raw/approval_data_sent_to_cand.csv

.PHONY: setup test lint typecheck clean-data dataset baselines tune train demo api worker web up down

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

tune:
	$(PY) ml/tune.py

train:
	$(PY) ml/train_final.py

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
