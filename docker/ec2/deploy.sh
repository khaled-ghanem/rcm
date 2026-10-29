#!/usr/bin/env bash
# Run on the instance from ~/teriaq/app/docker/ec2 (the code is copied there by rsync from a laptop).
# 1) models and reference data from S3 with the instance role (no keys on the machine)
# 2) secrets made once in ~/teriaq/.env (mode 600), never printed
# 3) build the API image and start the three services
set -euo pipefail
BUCKET="${AWS_S3_BUCKET:-teriaq-dev-assets-651236577715}"
REGION="${AWS_REGION:-us-east-1}"
mkdir -p "$HOME/teriaq/models" "$HOME/teriaq/reference_data"
AWS="docker run --rm -q -v $HOME/teriaq:/w amazon/aws-cli:2.22.35 --region $REGION"
$AWS s3 sync "s3://$BUCKET/models/" /w/models/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/reference_data/" /w/reference_data/ --only-show-errors

ENV_FILE="$HOME/teriaq/.env"
if [ ! -f "$ENV_FILE" ]; then
  umask 077
  gen() { python3 -c "import secrets; print(secrets.token_urlsafe($1))"; }
  fernet() { python3 -c "import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())"; }
  cat > "$ENV_FILE" <<ENV
RCM_JWT_SECRET=$(gen 48)
RCM_HASH_SECRET=$(gen 48)
RCM_DATA_KEY=$(fernet)
AWS_S3_BUCKET=$BUCKET
AWS_REGION=$REGION
RCM_BOOTSTRAP_ADMIN_USERNAME=khaled
RCM_BOOTSTRAP_ADMIN_PASSWORD=$(gen 12)
RCM_BOOTSTRAP_ADMIN_TENANT=demo
ENV
  echo "made $ENV_FILE (the admin password is RCM_BOOTSTRAP_ADMIN_PASSWORD in it)"
fi
docker compose up -d --build
docker compose ps
