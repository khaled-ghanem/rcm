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

##@ Dev server (server-*)

# The public IP changes on every start (no Elastic IP), so every command asks AWS for it. The host key is pinned under
# one alias per server, not the IP. SSH is allowed only from the address in the security group `teriaq-dev-ssh`: if
# your internet address changes, update that rule.
RCM_RELEASE ?= $(shell git rev-parse HEAD)
REGION ?= us-east-1
SSH_KEY ?= $(HOME)/.ssh/teriaq-dev-key.pem
SSH_USER ?= ubuntu
AWS_EC2 = aws ec2 --region $(REGION)
# the dev server (defaults); demo-* runs the same command with the demo server's values (DEMO below)
INSTANCE ?= i-016f35b58bffb5e84
HOST_ALIAS ?= teriaq-dev
TUNNEL_PORT ?= 9090
COMPOSE_DIR ?= teriaq/app/docker/ec2
ENV_PATH ?= teriaq/.env
TS_NAME ?= teriaq
NAME ?= server
DEMO_INSTANCE ?= i-0a02a76ff52bf67fb
DEMO_TUNNEL_PORT ?= 9091
DEMO = INSTANCE=$(DEMO_INSTANCE) HOST_ALIAS=teriaq-demo TUNNEL_PORT=$(DEMO_TUNNEL_PORT) \
       COMPOSE_DIR=teriaq-demo/app/docker/demo ENV_PATH=teriaq-demo/.env TS_NAME=teriaq-demo NAME=demo
# the public links; override these when building for another environment
SITE_LINK ?= https://teriaqhealth.com
APP_LINK ?= https://app.teriaqhealth.com/app
SERVER_IP = $$($(AWS_EC2) describe-instances --instance-ids $(INSTANCE) --query 'Reservations[0].Instances[0].PublicIpAddress' --output text)
SSH = ssh -i $(SSH_KEY) -o HostKeyAlias=$(HOST_ALIAS) -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10
NEED_IP = ip=$(SERVER_IP); [ "$$ip" != "None" ] || { echo "the $(NAME) server is stopped: make $(NAME)-start"; exit 1; }
APP_DIR = teriaq/app
# the ml scripts the API image carries (docker/Dockerfile.api copies the same list)
IMAGE_ML = ml/__init__.py ml/build_icd10am.py ml/build_world.py ml/make_demo_export.py ml/reset_demo.py ml/train_tenant.py \
           ml/configs/costs.yaml
# asks for the model provider and its key (the key is not shown) and prints both for set_llm_key.py on stdin
ASK_LLM = read -p "Provider: gemini (free tier) or anthropic [gemini]: " p; p=$${p:-gemini}; \
          read -s -p "API key (not shown): " k; echo >&2; printf '%s\n%s\n' "$$p" "$$k"

server-status:  ## state, address and type
	@$(AWS_EC2) describe-instances --instance-ids $(INSTANCE) \
	  --query 'Reservations[0].Instances[0].{state:State.Name,ip:PublicIpAddress,type:InstanceType,launched:LaunchTime}' --output table

server-start:  ## start it and wait until SSH answers (the services start by themselves)
	@$(AWS_EC2) start-instances --instance-ids $(INSTANCE) --query 'StartingInstances[0].CurrentState.Name' --output text
	@echo "waiting for the instance to run..."; $(AWS_EC2) wait instance-running --instance-ids $(INSTANCE)
	@ip=$(SERVER_IP); echo "running at $$ip; waiting for SSH..."; \
	for i in $$(seq 1 60); do $(SSH) -o BatchMode=yes $(SSH_USER)@$$ip true 2>/dev/null && break; sleep 5; done; \
	$(SSH) -o BatchMode=yes $(SSH_USER)@$$ip true || { echo "SSH does not answer (is your address still allowed in teriaq-dev-ssh?)"; exit 1; }; \
	echo "SSH is up. The services start by themselves (about a minute)."

server-stop:  ## stop it (the disk and everything on it stay; the public link stops)
	@$(AWS_EC2) stop-instances --instance-ids $(INSTANCE) --query 'StoppingInstances[0].CurrentState.Name' --output text
	@echo "waiting for the instance to stop..."; $(AWS_EC2) wait instance-stopped --instance-ids $(INSTANCE); echo stopped

# make server-ssh                      an interactive shell
# make server-ssh CMD="docker ps"     one command (CMD reaches demo-ssh unchanged: it is never re-quoted)
server-ssh:  ## a shell on the server; CMD="docker ps" runs one command
	@$(NEED_IP); $(SSH) $(SSH_USER)@$$ip $(if $(CMD),"$(subst ",\",$(CMD))")

server-tunnel:  ## the server's web on this laptop through SSH (no public link needed)
	@$(NEED_IP); echo "open http://localhost:$(TUNNEL_PORT)   Ctrl+C closes the tunnel"; \
	$(SSH) -N -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -L $(TUNNEL_PORT):127.0.0.1:8080 $(SSH_USER)@$$ip

server: server-start server-tunnel  ## server-start, then server-tunnel

server-logs:  ## follow the services' logs (SVC=api to see one); Ctrl+C stops following
	@$(NEED_IP); $(SSH) -t $(SSH_USER)@$$ip 'cd $(COMPOSE_DIR) && docker compose logs --tail=100 -f $(SVC)'

server-restart:  ## restart the services (SVC=api for one)
	@$(NEED_IP); $(SSH) $(SSH_USER)@$$ip 'cd $(COMPOSE_DIR) && docker compose restart $(SVC) && docker compose ps --format "{{.Service}}: {{.Status}}"'

server-public:  ## the public HTTPS link (Tailscale Funnel); the first time it prints a sign-in link
	@$(NEED_IP); $(SSH) -t $(SSH_USER)@$$ip 'command -v tailscale >/dev/null || curl -fsSL https://tailscale.com/install.sh | sh; \
	  sudo tailscale up --hostname=$(TS_NAME) && sudo tailscale funnel --bg 8080 >/dev/null && sudo tailscale funnel status'

server-link:  ## print the public link
	@$(NEED_IP); $(SSH) $(SSH_USER)@$$ip 'sudo tailscale funnel status 2>/dev/null | grep -o "https://[^ ]*" | head -1 | grep . || echo "no public link yet: make $(NAME)-public"'

server-llm-key:  ## the external model on the server; asks here, the key hidden, sent over SSH
	@$(NEED_IP); { $(ASK_LLM); } | $(SSH) $(SSH_USER)@$$ip \
	  'python3 $(dir $(COMPOSE_DIR))set_llm_key.py ~/$(ENV_PATH) && cd $(COMPOSE_DIR) && docker compose up -d --force-recreate api >/dev/null && echo "the API restarted with it"'

# Copy the code and the built platform to the dev server and rebuild what changed (the image cache keeps it quick).
# Models, data and the server's .env stay where they are. Same files as docker/ec2/deploy.sh. The dev server is the
# subscribers' platform only (at /app/); the landing page and its booking live on the demo server (demo-deploy).
# Retain old hashed assets and publish entry HTML last for browsers open across a release.
server-deploy:  ## send the code and the platform build, copy the database, rebuild there
	cd web && APP_BASE=/ npm run build:control && APP_BASE=/app/ VITE_SITE_URL=$(SITE_LINK) npm run build:app
	rm -rf web/dist/ec2 && mkdir -p web/dist/ec2 && cp -r web/dist/app web/dist/ec2/app
	@$(NEED_IP); rsh="$(SSH)"; \
	$(SSH) $(SSH_USER)@$$ip 'mkdir -p $(APP_DIR)/ml $(APP_DIR)/docker/ec2/web-dist $(APP_DIR)/web/dist' && \
	rsync -az --delete -e "$$rsh" --exclude __pycache__ --exclude '*.pyc' pyproject.toml alembic.ini src rules alembic scripts $(SSH_USER)@$$ip:$(APP_DIR)/ && \
	rsync -az --delete -e "$$rsh" web/dist/control $(SSH_USER)@$$ip:$(APP_DIR)/web/dist/ && \
	rsync -azR -e "$$rsh" $(IMAGE_ML) $(SSH_USER)@$$ip:$(APP_DIR)/ && \
	rsync -az --delete -e "$$rsh" --exclude web-dist docker/ $(SSH_USER)@$$ip:$(APP_DIR)/docker/ && \
	$(SSH) $(SSH_USER)@$$ip 'export RCM_RELEASE=$(RCM_RELEASE); cd $(APP_DIR)/docker/ec2 && ../backup_db.sh && docker compose up -d --build --remove-orphans && timeout 180 sh -c "until curl -fsS http://127.0.0.1:8001/readyz >/dev/null 2>&1; do sleep 2; done"' && \
	rsync -az -e "$$rsh" --exclude index.html web/dist/ec2/ $(SSH_USER)@$$ip:$(APP_DIR)/docker/ec2/web-dist/ && \
	rsync -az -e "$$rsh" --include "*/" --include index.html --exclude "*" web/dist/ec2/ $(SSH_USER)@$$ip:$(APP_DIR)/docker/ec2/web-dist/ && \
	$(SSH) $(SSH_USER)@$$ip 'cd $(APP_DIR)/docker/ec2 && docker compose restart web && docker compose ps --format "{{.Service}}: {{.Status}}"'

deploy: server-deploy  ## the same as server-deploy

# a consistent copy of the server's database in ~/teriaq-backups on the server (docker/backup_db.sh; every deploy
# makes one first; the newest 14 are kept)
server-backup:  ## copy the dev server's database now
	@$(NEED_IP); $(SSH) $(SSH_USER)@$$ip 'cd $(APP_DIR)/docker/ec2 && ../backup_db.sh'

##@ Demo server (demo-*)

# the demo server: the same commands (CMD and SVC reach the inner make by themselves; never re-quoted here)
demo-status demo-start demo-stop demo-ssh demo-tunnel demo-logs demo-restart demo-public demo-link demo-llm-key:  ## status start stop ssh tunnel logs restart public link llm-key, as server-*
	@$(MAKE) -s $(subst demo-,server-,$@) $(DEMO)

# The demo server is the public face, always on: the landing page at / (+ its booking service) and the demo platform
# at /app/. The site's "Sign in" goes to the subscribers' platform (APP_LINK, the dev server); "I have a demo key"
# opens this server's own /app/login.
demo-deploy:  ## build the landing page and the demo platform, copy them with the code, rebuild there
	cd web && APP_BASE=/ npm run build:control && VITE_SITE_URL=$(SITE_LINK) VITE_APP_URL=$(APP_LINK) VITE_DEMO_URL=/app npm run build:site && APP_BASE=/app/ npx vite build --mode app
	rm -rf web/dist/demo && mkdir -p web/dist/demo && cp -r web/dist/site/. web/dist/demo/ && cp -r web/dist/app web/dist/demo/app
	@ip=$$($(AWS_EC2) describe-instances --instance-ids $(DEMO_INSTANCE) --query 'Reservations[0].Instances[0].PublicIpAddress' --output text); \
	[ "$$ip" != "None" ] || { echo "the demo server is stopped: make demo-start"; exit 1; }; \
	ssh="ssh -i $(SSH_KEY) -o HostKeyAlias=teriaq-demo -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10"; \
	$$ssh $(SSH_USER)@$$ip 'mkdir -p teriaq-demo/app/ml teriaq-demo/app/docker/demo/web-dist teriaq-demo/app/web/dist' && \
	rsync -az --delete -e "$$ssh" --exclude __pycache__ --exclude '*.pyc' pyproject.toml alembic.ini src rules alembic scripts $(SSH_USER)@$$ip:teriaq-demo/app/ && \
	rsync -az --delete -e "$$ssh" web/dist/control $(SSH_USER)@$$ip:teriaq-demo/app/web/dist/ && \
	rsync -azR -e "$$ssh" $(IMAGE_ML) $(SSH_USER)@$$ip:teriaq-demo/app/ && \
	rsync -az --delete -e "$$ssh" --exclude web-dist docker/ $(SSH_USER)@$$ip:teriaq-demo/app/docker/ && \
	$$ssh $(SSH_USER)@$$ip 'export RCM_RELEASE=$(RCM_RELEASE); cd teriaq-demo/app/docker/demo && BOOKING=1 ../backup_db.sh && ./deploy.sh >/dev/null && timeout 180 sh -c "until curl -fsS http://127.0.0.1:8001/readyz >/dev/null 2>&1; do sleep 2; done"' && \
	rsync -az -e "$$ssh" --exclude index.html web/dist/demo/ $(SSH_USER)@$$ip:teriaq-demo/app/docker/demo/web-dist/ && \
	rsync -az -e "$$ssh" --include "*/" --include index.html --exclude "*" web/dist/demo/ $(SSH_USER)@$$ip:teriaq-demo/app/docker/demo/web-dist/ && \
	$$ssh $(SSH_USER)@$$ip 'cd teriaq-demo/app/docker/demo && docker compose restart web >/dev/null && docker compose ps --format "{{.Service}}: {{.Status}}"'

demo-backup:  ## copy the demo server's databases now (the platform's and the booking's)
	@$(MAKE) -s _demo-backup $(DEMO)

_demo-backup:
	@$(NEED_IP); $(SSH) $(SSH_USER)@$$ip 'cd $(COMPOSE_DIR) && BOOKING=1 ../backup_db.sh'

# the booking settings (Google Calendar, PayPal, hours, fee) from this laptop's .env to the demo server, where the
# landing page's booking runs; values travel over SSH stdin, never on a command line, and set_env.py refuses anything else
BOOKING_KEYS = ^RCM_(GOOGLE_[A-Z_]+|PAYPAL_[A-Z_]+|PAYMOB_[A-Z_]+|BOOKING_[A-Z_]+|CONTACT_EMAIL|SUPPORT_EMAIL|SITE_URL|SITE_LINKEDIN_URL|SITE_WHATSAPP|OWNER_EMAIL)=
demo-booking-keys:  ## send the booking settings from this laptop's .env to the demo server, restart booking
	@grep -qE '$(BOOKING_KEYS)' .env || { echo "no RCM_GOOGLE_* / RCM_PAYPAL_* / RCM_BOOKING_* lines in .env (docs/OPERATIONS.md)"; exit 1; }
	@$(MAKE) -s _booking-keys $(DEMO)

_booking-keys:
	@$(NEED_IP); grep -E '$(BOOKING_KEYS)' .env | $(SSH) $(SSH_USER)@$$ip \
	  'python3 $(dir $(COMPOSE_DIR))set_env.py ~/$(ENV_PATH) && cd $(COMPOSE_DIR) && docker compose up -d --force-recreate booking >/dev/null && echo "booking restarted with them"'

demo-reset:  ## put the demo back to its first state now (fresh world + sample files; also nightly)
	@$(MAKE) -s server-ssh $(DEMO) CMD="cd teriaq-demo/app/docker/demo && docker compose restart reset && echo 'reset started: about two minutes'"

##@ Both servers (cloud-*)

cloud-start:  ## start both servers, then print their links
	@$(MAKE) -s server-start && $(MAKE) -s demo-start && $(MAKE) -s cloud-links

cloud-stop:  ## stop both servers (nothing is lost; the links stop until the next start)
	@$(MAKE) -s server-stop; $(MAKE) -s demo-stop

cloud-status:  ## the state and address of both servers
	@echo "dev server:"; $(MAKE) -s server-status; echo "demo server:"; $(MAKE) -s demo-status

cloud-backup:  ## copy both servers' databases now
	@$(MAKE) -s server-backup && $(MAKE) -s demo-backup

cloud-deploy:  ## deploy the current code to both, each after a copy of its database
	@$(MAKE) -s server-deploy && $(MAKE) -s demo-deploy

cloud-links:  ## the public links of both servers
	@printf "landing page + booking + demo (/app/): "; $(MAKE) -s demo-link; printf "subscribers' platform (/app/):         "; $(MAKE) -s server-link

.PHONY: help setup hooks test test-fast test-api lint imports typecheck backup local local-api local-app local-site \
        local-stop api worker web local-docker local-docker-stop local-demo-data local-booking-google \
        local-llm-key clean-data train evaluate tune world mine-rules demo coverage-doc tradeoff text-experiment \
        text-supervised pseudo-member reason-weights server-status server-start server-stop server-ssh \
        server-tunnel server server-logs server-restart server-public server-link server-llm-key server-deploy \
        deploy server-backup demo-status demo-start demo-stop demo-ssh demo-tunnel demo-logs demo-restart \
        demo-public demo-link demo-llm-key demo-deploy demo-backup _demo-backup demo-booking-keys _booking-keys \
        demo-reset cloud-start cloud-stop cloud-status cloud-backup cloud-deploy cloud-links
