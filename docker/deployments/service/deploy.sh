#!/usr/bin/env bash
# Run by scripts/server/teriaq-action (deploy) from app/docker/deployments/service, with the service's
# deployment.env loaded (RCM_SERVICE_DIR, the compose project and file). The prediction models and the code
# catalogues come from S3 with the instance role (no keys on the machine); then the image is built and started.
# compose.env, agent.env and reporter.env must exist (made by provision); this script never creates secrets.
set -euo pipefail
ROOT="${RCM_SERVICE_DIR:?run through teriaq-action}"
BUCKET="${AWS_S3_BUCKET:-teriaq-dev-assets-651236577715}"
REGION="${AWS_REGION:-us-east-1}"
for file in compose.env agent.env reporter.env; do
  [ -f "$ROOT/$file" ] || { echo "missing $ROOT/$file (provision the service first)" >&2; exit 1; }
done
mkdir -p "$ROOT/models" "$ROOT/reference_data"
AWS="docker run --rm -q -v $ROOT:/w amazon/aws-cli:2.22.35 --region $REGION"
$AWS s3 sync "s3://$BUCKET/models/registry/" /w/models/registry/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/models/tuning/" /w/models/tuning/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/reference_data/" /w/reference_data/ --only-show-errors
docker compose up -d --build
docker compose ps --format "{{.Service}}: {{.Status}}"
