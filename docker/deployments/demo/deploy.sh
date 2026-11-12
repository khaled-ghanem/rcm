#!/usr/bin/env bash
# Run on the server from /srv/teriaq/demo/app/docker/deployments/demo after the code is copied to /srv/teriaq/demo/app.
# 1) the prediction models and the code catalogues from S3 with the instance role (no keys on the machine)
# 2) compose.env must already exist (mode 600; made on a server, never printed): this script never creates secrets
# 3) build the API image and start the services
set -euo pipefail
ROOT=/srv/teriaq/demo
BUCKET="${AWS_S3_BUCKET:-teriaq-dev-assets-651236577715}"
REGION="${AWS_REGION:-us-east-1}"
[ -f "$ROOT/compose.env" ] || { echo "missing $ROOT/compose.env" >&2; exit 1; }
mkdir -p "$ROOT/models" "$ROOT/reference_data" "$ROOT/web-dist"
AWS="docker run --rm -q -v $ROOT:/w amazon/aws-cli:2.22.35 --region $REGION"
$AWS s3 sync "s3://$BUCKET/models/registry/" /w/models/registry/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/models/tuning/" /w/models/tuning/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/reference_data/" /w/reference_data/ --only-show-errors
# the local models for dictation: Qwen (the clinical form) and Whisper (recordings)
$AWS s3 sync "s3://$BUCKET/models/qwen2.5_7b_instruct_base_gguf/" /w/models/qwen2.5_7b_instruct_base_gguf/ --only-show-errors
$AWS s3 sync "s3://$BUCKET/models/saudi_rcm_whisper_turbo_ct2/" /w/models/saudi_rcm_whisper_turbo_ct2/ --only-show-errors
mkdir -p "$ROOT/flags"
docker compose up -d --build
docker compose ps --format "{{.Service}}: {{.Status}}"
