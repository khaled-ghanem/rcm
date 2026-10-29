#!/usr/bin/env bash
# Run on the demo instance from ~/teriaq-demo/app/docker/demo (the code is copied there by `make demo-deploy`).
# 1) the prediction models and the code catalogues from S3 with the instance role (no keys on the machine; never the
#    language or speech models: the demo uses the Claude API)
# 2) secrets made once in ~/teriaq-demo/.env (mode 600), never printed; no bucket in it: the demo's files stay on its disk
# 3) build the API image and start the services (the reset service builds the synthetic world on its first run)
set -euo pipefail
BUCKET="${AWS_S3_BUCKET:-teriaq-dev-assets-651236577715}"
REGION="${AWS_REGION:-us-east-1}"
HOME_DIR="$HOME/teriaq-demo"
mkdir -p "$HOME_DIR/models" "$HOME_DIR/reference_data"
AWS="docker run --rm -q -v $HOME_DIR:/w amazon/aws-cli:2.22.35 --region $REGION"
$AWS s3 sync "s3://$BUCKET/models/registry/" /w/models/registry/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/models/tuning/" /w/models/tuning/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/reference_data/" /w/reference_data/ --only-show-errors

ENV_FILE="$HOME_DIR/.env"
if [ ! -f "$ENV_FILE" ]; then
  umask 077
  gen() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
  fernet() { python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; }
  cat > "$ENV_FILE" <<ENV
RCM_JWT_SECRET=$(gen 48)
RCM_HASH_SECRET=$(gen 48)
RCM_DATA_KEY=$(fernet)
RCM_BOOTSTRAP_ADMIN_USERNAME=khaled
RCM_BOOTSTRAP_ADMIN_PASSWORD=$(gen 12)
ENV
  echo "made $ENV_FILE (the admin password is RCM_BOOTSTRAP_ADMIN_PASSWORD in it)"
fi
# the model for dictation: Gemini's free tier unless changed (make demo-llm-key sets the provider and its key)
grep -q '^RCM_LLM_PROVIDER=' "$ENV_FILE" || echo "RCM_LLM_PROVIDER=gemini" >> "$ENV_FILE"
grep -q '^RCM_GEMINI_API_KEY=' "$ENV_FILE" || echo "RCM_GEMINI_API_KEY=" >> "$ENV_FILE"
grep -q '^RCM_ANTHROPIC_API_KEY=' "$ENV_FILE" || echo "RCM_ANTHROPIC_API_KEY=" >> "$ENV_FILE"
docker compose up -d --build
docker compose ps
