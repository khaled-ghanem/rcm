#!/bin/sh
# Container start: on EC2 (a bucket is set) bring the models and reference data down from S3 first, then the command.
set -e
BUCKET="${RCM_S3_BUCKET:-${AWS_S3_BUCKET:-}}"
if [ -n "$BUCKET" ] && [ "${RCM_PULL_MODELS_ON_START:-1}" = "1" ]; then
  python scripts/aws_sync.py pull-s3
fi
exec "$@"
