# Teriaq's commands. `make` alone (or `make help`) lists every target from its ## comment; a new target needs one.
# Where they run: this laptop (local-*), the dev server with the subscribers' platform at /app/ (server-*), the demo
# server, the public face with the landing page, its booking and the synthetic demo at /app/ (demo-*), or both
# servers at once (cloud-*). Stop the servers you are not using (make cloud-stop); keep the demo server on.
# Model keys never go in chat, Git or a command line: the *-llm-key targets ask for them hidden. Gemini's free tier
# is for the demo's synthetic data only, never for real patients.
SHELL := /bin/bash
.DEFAULT_GOAL := help
PY ?= $(if $(wildcard .venv/bin/python),.venv/bin/python,python)
LINT_IMPORTS ?= $(if $(wildcard .venv/bin/lint-imports),.venv/bin/lint-imports,lint-imports)
RAW ?= data/raw/approval_data_sent_to_cand.csv
# pytest-xdist workers: 16 workers fill this laptop's 15 GB and its swap; 6 keep the suite fast without swapping
WORKERS ?= 6

##@ Build and check

help:  ## this list, read from the target comments in this Makefile
	@awk 'BEGIN{FS=":.*## "} /^##@ /{printf "\n%s\n", substr($$0, 5); next} \
	  /^[a-zA-Z0-9][a-zA-Z0-9_ -]*:.*## /{t=$$1; if (t ~ / /) t="demo-<command>"; printf "  %-24s %s\n", t, $$2}' $(MAKEFILE_LIST)

setup:  ## install the Python package and the development tools
	$(PY) -m pip install -e ".[dev]"

hooks:  ## once per clone: install the pre-push hook that refuses direct pushes to main
	git config core.hooksPath scripts/git-hooks

test:  ## the whole suite, in parallel (pytest-xdist, WORKERS=6 by default)
	$(PY) -m pytest tests -q -n $(WORKERS)

test-fast:  ## the suite without the slow tests (markers in pytest.ini), in parallel
	$(PY) -m pytest tests -q -n $(WORKERS) -m "not slow"

test-api:  ## only the tests under tests/api
	$(PY) -m pytest tests -q -m api

lint:  ## ruff, then the layer contracts (make imports)
	ruff check src tests
	$(LINT_IMPORTS)

imports:  ## the layer contracts in pyproject.toml: products apart, the kernel and Control below them (import-linter)
	$(LINT_IMPORTS)

typecheck:  ## mypy (keep it at zero errors)
	mypy src

# make backup REMOTE=git@github.com:<you>/<private-repo>.git [MSG="..."]
backup:  ## copy the repository to a private Git remote
	scripts/backup_to_github.sh "$(REMOTE)" "$(MSG)"

##@ On this laptop

# Port 8000 belongs to another project here, so the API runs on 8010; both web dev servers proxy /v1 to it, and the
# site's "sign in" links go to the platform's port.
API_PORT ?= 8010
WEB_PORT ?= 5173
SITE_PORT ?= 5175
VITE = ./node_modules/.bin/vite
# refuses to start when a port is taken, and says by what (so nothing half-starts)
FREE = for port in $(1); do pid=$$(ss -ltnpH "sport = :$$port" 2>/dev/null | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2); \
       if ss -ltnH "sport = :$$port" 2>/dev/null | grep -q .; then \
         echo "port $$port is already in use$${pid:+ by: $$(ps -o args= -p $$pid | cut -c1-90)}"; \
         echo "  stop it with: make local-stop   (or close the terminal that runs it)"; exit 1; fi; done

local:  ## everything: the API, the platform and the site (Ctrl+C stops all three)
	@$(call FREE,$(API_PORT) $(WEB_PORT) $(SITE_PORT))
	@echo "API http://localhost:$(API_PORT)   platform http://localhost:$(WEB_PORT)   site http://localhost:$(SITE_PORT)   (Ctrl+C stops all)"
	@RCM_ENV=dev $(PY) -m uvicorn rcm.api.app:create_app --factory --port $(API_PORT) --reload & api=$$!; \
	(cd web && RCM_API_TARGET=http://localhost:$(API_PORT) exec $(VITE) --mode app --port $(WEB_PORT) --strictPort) & app=$$!; \
	(cd web && RCM_API_TARGET=http://localhost:$(API_PORT) VITE_APP_URL=http://localhost:$(WEB_PORT) exec $(VITE) --mode site --port $(SITE_PORT) --strictPort) & site=$$!; \
	trap 'kill $$api $$app $$site 2>/dev/null; wait' INT TERM; \
	wait $$api $$app $$site

local-api:  ## the API alone on :8010
	@$(call FREE,$(API_PORT))
	RCM_ENV=dev $(PY) -m uvicorn rcm.api.app:create_app --factory --port $(API_PORT) --reload

local-app:  ## the platform (the services) alone on :5173; needs the API
	@$(call FREE,$(WEB_PORT))
	cd web && RCM_API_TARGET=http://localhost:$(API_PORT) $(VITE) --mode app --port $(WEB_PORT) --strictPort

local-site:  ## the marketing site alone on :5175
	@$(call FREE,$(SITE_PORT))
	cd web && RCM_API_TARGET=http://localhost:$(API_PORT) VITE_APP_URL=http://localhost:$(WEB_PORT) $(VITE) --mode site --port $(SITE_PORT) --strictPort

local-stop:  ## free this project's ports (8010, 5173, 5175); never port 8000
	@for port in $(API_PORT) $(WEB_PORT) $(SITE_PORT); do \
	  for pid in $$(ss -ltnpH "sport = :$$port" 2>/dev/null | grep -o 'pid=[0-9]*' | cut -d= -f2 | sort -u); do \
	    echo "port $$port: stopping $$(ps -o args= -p $$pid | cut -c1-80)"; kill $$pid; done; done; echo "the ports are free"

api:  ## the API on :8000 with reload (port 8000 is taken on the owner's laptop: use local-api)
	uvicorn rcm.api.app:create_app --factory --host 0.0.0.0 --port 8000 --reload

worker:  ## the queue worker (only with RCM_BATCH_MODE=queue)
	$(PY) -m rcm.worker.run

web:  ## install the web packages, then the platform's dev server
	cd web && npm install && npm run dev

local-docker:  ## the whole stack in Docker (api :8001, site+platform :8082, postgres :5433, worker)
	docker compose -f docker/docker-compose.yml up --build

local-docker-stop:  ## stop the Docker stack
	docker compose -f docker/docker-compose.yml down

local-demo-data:  ## replace the local sandbox tenant with the demo's synthetic world (+ sample files)
	@api=""; curl -sf http://localhost:$(API_PORT)/readyz >/dev/null && api="--api http://localhost:$(API_PORT)"; \
	$(PY) ml/reset_demo.py $$api

local-booking-google:  ## connect your Google Calendar to the site's booking once (Google's consent page)
	$(PY) -m rcm.booking.google_auth --env .env

local-llm-key:  ## the external model (Gemini free tier or Claude) for this laptop; the key hidden
	@{ $(ASK_LLM); } | $(PY) docker/set_llm_key.py .env

##@ Data and models

clean-data:  ## clean the raw export (data/raw) into data/processed
	$(PY) -m rcm.data.clean_cli --raw $(RAW) --out data/processed/claims_clean.parquet

train:  ## train the prediction models (PARAMS=... for tuned parameters)
	$(PY) ml/train_final.py $(if $(PARAMS),--params $(PARAMS))

evaluate:  ## the hold-out report
	$(PY) ml/evaluate_holdout.py

tune:  ## tune the prediction models
	$(PY) ml/tune.py

world:  ## synthetic claims world + answer key (WORLD_ARGS="--claims 20000 --no-db")
	$(PY) ml/build_world.py $(WORLD_ARGS)

mine-rules:  ## measure the rules and write the candidates
	$(PY) ml/mine_rules.py

demo:  ## the demo bundle
	$(PY) ml/make_demo_bundle.py

coverage-doc:  ## regenerate section D of docs/reports/rule_coverage.md
	python ml/build_code_coverage_doc.py

tradeoff:  ## alert-threshold trade-off table for the no_clinical model (no retraining)
	$(PY) ml/threshold_tradeoff.py

text-experiment:  ## experiment: the free-text features
	$(PY) ml/experiment_text.py

text-supervised:  ## experiment: supervised text model (out-of-fold)
	$(PY) ml/experiment_text_supervised.py

pseudo-member:  ## experiment: pseudo member ids
	$(PY) ml/experiment_pseudo_member.py

reason-weights:  ## experiment: reason weights
	$(PY) ml/experiment_reason_weights.py

##@ The server (server-*) and the demo on it (demo-*)

# One server (MASTER_PLAN, "Hosting"): the demo at /srv/teriaq/demo (demo.teriaqhealth.com) and Control. The landing
# page is on Cloudflare Pages. No public port is open: the sites come through Cloudflare Tunnel, and these commands
# reach the server through AWS Session Manager (scripts/ssh_config; needs session-manager-plugin on this laptop).
# Services for a client are deployed only when the client subscribes (docs/DECISIONS.md, 2026-11-11).
RCM_RELEASE ?= $(shell git rev-parse --short HEAD)
REGION ?= us-east-1
INSTANCE ?= i-016f35b58bffb5e84
AWS_EC2 = aws ec2 --region $(REGION)
SSH = ssh -F scripts/ssh_config
SERVER = teriaq
DEMO_DIR = /srv/teriaq/demo
DEMO_COMPOSE = cd $(DEMO_DIR)/app/docker/deployments/demo &&
TUNNEL_PORT ?= 9090
# the ml scripts the API image carries (docker/Dockerfile.api copies the same list)
IMAGE_ML = ml/__init__.py ml/build_icd10am.py ml/build_world.py ml/make_demo_export.py ml/reset_demo.py ml/train_tenant.py \
           ml/configs/costs.yaml
# asks for the model provider and its key (the key is not shown) and prints both for set_llm_key.py on stdin
ASK_LLM = read -p "Provider: gemini (free tier) or anthropic [gemini]: " p; p=$${p:-gemini}; \
          read -s -p "API key (not shown): " k; echo >&2; printf '%s\n%s\n' "$$p" "$$k"

server-status:  ## state, type and start time
	@$(AWS_EC2) describe-instances --instance-ids $(INSTANCE) \
	  --query 'Reservations[0].Instances[0].{state:State.Name,type:InstanceType,launched:LaunchTime}' --output table

server-start:  ## start it and wait until it answers (the services start by themselves)
	@$(AWS_EC2) start-instances --instance-ids $(INSTANCE) --query 'StartingInstances[0].CurrentState.Name' --output text
	@echo "waiting for the instance to run..."; $(AWS_EC2) wait instance-running --instance-ids $(INSTANCE)
	@echo "waiting for Session Manager..."; \
	for i in $$(seq 1 60); do $(SSH) -o BatchMode=yes $(SERVER) true 2>/dev/null && break; sleep 5; done; \
	$(SSH) -o BatchMode=yes $(SERVER) true || { echo "the server does not answer through Session Manager"; exit 1; }; \
	echo "up. The services start by themselves (about a minute)."

server-stop:  ## stop it (the disk stays; the demo and Control stop; the landing page stays up)
	@$(AWS_EC2) stop-instances --instance-ids $(INSTANCE) --query 'StoppingInstances[0].CurrentState.Name' --output text
	@echo "waiting for the instance to stop..."; $(AWS_EC2) wait instance-stopped --instance-ids $(INSTANCE); echo stopped

# make server-ssh                      an interactive shell
# make server-ssh CMD="docker ps"     one command (never re-quoted)
server-ssh:  ## a shell on the server; CMD="docker ps" runs one command
	@$(SSH) $(SERVER) $(if $(CMD),"$(subst ",\",$(CMD))")

server-ps:  ## the running containers and the free memory
	@$(SSH) $(SERVER) 'docker ps --format "{{.Names}}: {{.Status}}"; free -m | sed -n 2p'

server-tunnel:  ## the demo on this laptop through Session Manager (localhost:9090)
	@echo "open http://localhost:$(TUNNEL_PORT)   Ctrl+C closes the tunnel"; \
	$(SSH) -N -o ExitOnForwardFailure=yes -L $(TUNNEL_PORT):127.0.0.1:8180 $(SERVER)

server: server-start server-tunnel  ## server-start, then server-tunnel

# Control's server actions run this one script through AWS Systems Manager (docker/iam/teriaq-server-action.json).
# It goes to /srv/teriaq/bin root-owned and 0755, written to a new file first and then moved into place.
server-install:  ## install scripts/server/teriaq-action on the server as /srv/teriaq/bin/teriaq-action (root, 0755)
	@$(SSH) $(SERVER) 'sudo install -d -o root -g root -m 0755 /srv/teriaq/bin'
	@$(SSH) $(SERVER) 'sudo tee /srv/teriaq/bin/.teriaq-action.new >/dev/null && \
	  sudo chown root:root /srv/teriaq/bin/.teriaq-action.new && sudo chmod 0755 /srv/teriaq/bin/.teriaq-action.new && \
	  sudo mv -f /srv/teriaq/bin/.teriaq-action.new /srv/teriaq/bin/teriaq-action' < scripts/server/teriaq-action
	@echo "installed /srv/teriaq/bin/teriaq-action ($$(git rev-parse --short HEAD))"

demo-deploy:  ## build the demo platform, copy it with the code to the server, back up, rebuild there
	cd web && APP_BASE=/ VITE_SITE_URL=https://teriaqhealth.com npx vite build --mode app --outDir dist/demo-root
	rsync -az --delete -e "$(SSH)" --exclude __pycache__ --exclude '*.pyc' pyproject.toml alembic.ini src rules alembic \
	  scripts $(SERVER):$(DEMO_DIR)/app/
	rsync -azR -e "$(SSH)" $(IMAGE_ML) .dockerignore docker/Dockerfile.api docker/entrypoint.sh docker/backup_db.sh \
	  docker/set_llm_key.py docker/deployments/demo/ $(SERVER):$(DEMO_DIR)/app/
	rsync -az --delete -e "$(SSH)" web/dist/demo-root/ $(SERVER):$(DEMO_DIR)/web-dist/
	$(SSH) $(SERVER) '$(DEMO_COMPOSE) ../../backup_db.sh && RCM_RELEASE=$(RCM_RELEASE) ./deploy.sh'

demo-backup:  ## copy the demo's database now (~/teriaq-backups on the server, newest 14 kept)
	@$(SSH) $(SERVER) '$(DEMO_COMPOSE) ../../backup_db.sh'

demo-logs:  ## follow the demo's logs (SVC=api to see one); Ctrl+C stops following
	@$(SSH) -t $(SERVER) '$(DEMO_COMPOSE) docker compose logs --tail=100 -f $(SVC)'

demo-restart:  ## restart the demo's services (SVC=api for one)
	@$(SSH) $(SERVER) '$(DEMO_COMPOSE) docker compose restart $(SVC) && docker compose ps --format "{{.Service}}: {{.Status}}"'

demo-reset:  ## put the demo back to its first state now (fresh world; also runs nightly)
	@$(SSH) $(SERVER) '$(DEMO_COMPOSE) docker compose restart reset && echo "reset started: about two minutes"'

demo-llm-key:  ## the demo's external model (Gemini free tier or Claude): asks here, the key hidden
	@{ $(ASK_LLM); } | $(SSH) $(SERVER) \
	  'python3 $(DEMO_DIR)/app/docker/set_llm_key.py $(DEMO_DIR)/compose.env && $(DEMO_COMPOSE) docker compose up -d --force-recreate api >/dev/null && echo "the demo API restarted with it"'

.PHONY: help setup hooks test test-fast test-api lint imports typecheck backup local local-api local-app \
        local-site local-stop api worker web local-docker local-docker-stop local-demo-data local-booking-google \
        local-llm-key clean-data train evaluate tune world mine-rules demo coverage-doc tradeoff text-experiment \
        text-supervised pseudo-member reason-weights server-status server-start server-stop server-ssh server-ps \
        server-tunnel server server-install demo-deploy demo-backup demo-logs demo-restart demo-reset demo-llm-key
