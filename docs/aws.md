# Running Teriaq on AWS: S3 for every file, EC2 for the services, RDS for the database

Decided with the user 2026-10-23: all storage in S3, the services on EC2. Code: `src/rcm/services/s3_storage.py`,
`src/rcm/batch/storage.py`, `scripts/aws_sync.py`, `docker/`.

## The development setup (2026-10-24)

* Account 651236577715, region `us-east-1`, the `default` CLI profile (IAM user KhaledGhanem). Credentials stay in
  `~/.aws`, never in the repository, chat or logs.
* Bucket `teriaq-dev-assets-651236577715`: Block Public Access (all four), default encryption SSE-S3 (AES-256), ACLs
  disabled (BucketOwnerEnforced), a policy refusing non-TLS requests, tags project / environment / data-class
  (non-sensitive), versioning off (each model re-upload would otherwise be stored twice). **Development only: model
  weights, synthetic data, development artifacts. No real patient data or recordings**; real data needs a separate
  region and the hospital's compliance review.
* Contents: the registry versions in use (aliases), the Qwen2.5-7B-Instruct GGUF (base model; the fine-tune was removed 2026-10-24), the Whisper CT2 folder, tuning results,
  the ICD-10-AM development seed: 62 files, 7.07 GB, about USD 0.16 a month.
* EC2 `i-016f35b58bffb5e84` (m7i-flex.large: 2 vCPU Xeon 8488C, 8 GiB, 30 GB, Ubuntu 24.04, us-east-1a). Done
  2026-10-24 with the owner's approval: instance profile `teriaq-dev-ec2` (role of the same name, inline policy
  `teriaq-dev-s3` = `docker/iam/teriaq-dev-ec2-s3-policy.json`: list the bucket, read `models/` and `reference_data/`,
  read/write/delete `batches/`, `uploads/`, `exports/`; verified from the instance: reads and writes where allowed,
  AccessDenied on `models/` writes and on other buckets); 4 GB swap (swappiness 10), Docker + compose. Nothing else was
  created or changed (no security-group change: the app is reached through an SSH tunnel).
* The stack (`docker/ec2/`, started by `deploy.sh` on the instance): **llm** (llama.cpp server, the base Qwen
  2.5-7B Q4_K_M, 4k context, 2 threads), **api** (prod mode, SQLite on a volume, uploads run inline, dictation in the
  background, speech with faster-whisper int8 on CPU, the model over HTTP), **web** (nginx + the built app). Every port
  is bound to 127.0.0.1. Secrets (JWT, hash, data key, the first admin's password) are made on the instance in
  `~/teriaq/.env` (mode 600) and never leave it. Models and the ICD-10-AM seed come from S3 with the instance role.
* Measured there: generation 2.2 tokens/s, prompt 20 tokens/s; a text dictation written by the model in about 80 s
  end to end (the page shows progress and waits); the recording stored encrypted in S3 and transcribed; memory with
  everything loaded about 6-7 of 7.6 GiB (api ~1.9-2.9 GB, llm ~4-5 GB). Fine for trying every service; for real use
  either a 3B model on this machine (about 2.5x faster), a larger CPU instance, or a GPU instance (seconds per
  dictation), each a cost decision for the owner.

**Public link (2026-10-24, the owner's choice): Tailscale Funnel.** `tailscale` runs on the instance (hostname
`teriaq`, the owner's tailnet) and `tailscale funnel --bg 8080` publishes nginx at `https://teriaq.<tailnet>.ts.net`
with HTTPS, without opening a port or changing the security group. Moving to a real domain later (Cloudflare Tunnel or
an Elastic IP + Caddy) changes nothing in the app. The API trusts nginx's X-Forwarded-For (`FORWARDED_ALLOW_IPS=*`,
its port is bound to 127.0.0.1) so sign-in limits count each visitor's own address. Turn it off with
`sudo tailscale funnel --https=443 off`. The instance must stay running for the link to work (cost: docs above).
The server has no synthetic demo world yet (tenant `demo` only), so `RCM_DEMO_TENANT` is unset there.

**The demo instance (2026-10-26, the owner's approval: "new small EC2"; docs/platform.md step 4).**
`i-0a02a76ff52bf67fb`, name `teriaq-demo`, t4g.small (2 vCPU Graviton, 2 GiB) in us-east-1, Ubuntu 24.04 arm64, 20 GB
gp3 encrypted, IMDSv2 only, tags project / environment=demo / data-class=synthetic-only. It reuses the dev instance's
key pair, security group (SSH from the owner's address) and instance profile `teriaq-dev-ec2` (reads the models and
catalogues; the demo writes nothing to the bucket). Priced before creation with the AWS Pricing API: USD 0.0168 an
hour (about 12.3 a month) + disk + public IPv4, about 17.5 a month in all. Docker, Compose and a 2 GiB swap file;
measured API memory with every model loaded about 0.9 GB. `make demo-deploy` builds the platform and runs
`docker/demo/deploy.sh` there; `make demo-stop` stops it (the disk is kept).

Reach it from a laptop (nothing is opened to the internet):

    ssh -i ~/.ssh/teriaq-dev-key.pem -L 8080:127.0.0.1:8080 ubuntu@<instance public IP>
    # then open http://localhost:8080 ; the admin console is http://localhost:8080/admin/login (user khaled)
    # the admin password:  ssh ... 'grep BOOTSTRAP_ADMIN_PASSWORD ~/teriaq/.env'   (change it in the console)

Update the code there: copy `pyproject.toml alembic.ini src rules alembic scripts docker web/nginx.conf
ml/build_icd10am.py` to `~/teriaq/app/` and the built `web/dist/` to `~/teriaq/app/docker/ec2/web-dist/` (rsync over
the same key), then `cd ~/teriaq/app/docker/ec2 && docker compose up -d --build`.

## What lives where

| Thing | Where | How |
|---|---|---|
| Database | RDS PostgreSQL | `DATABASE_URL=postgresql+psycopg://...` (or RCM_DATABASE_URL); tables are created at start, alembic 0001-0014 mirror them |
| Doctor recordings | `s3://<bucket>/<prefix>uploads/doctor_audio/<tenant>/<encounter>.<ext>` | encrypted with RCM_DATA_KEY, then SSE |
| Necessity notes / appeal exports | `.../exports/recovery_appeals/<tenant>/...` | encrypted, then SSE |
| Batch uploads and results | `.../batches/...` (same names as `data/batches/`) | written locally, copied to S3, fetched back when missing (the API and the worker can be on different machines); uploads are deleted when the batch ends |
| Prediction models, Qwen GGUF, Whisper CT2 | `.../models/...` | `scripts/aws_sync.py push-s3` from a laptop; containers `pull-s3` at start |
| Reference catalogues (ICD-10-AM) | `.../reference_data/...` | the same script |

Never copied to S3 by the script: `data/raw`, `data/processed`, `data/batches` (they have their own path), `rcm.db`,
Hugging Face caches.

## Settings (.env.example)

`AWS_S3_BUCKET` (or RCM_S3_BUCKET), `AWS_REGION`, `RCM_S3_PREFIX`, `RCM_S3_KMS_KEY_ID` (optional SSE-KMS),
`DATABASE_URL`, `RCM_DATA_KEY` (required for real data), `LLM_PROVIDER=local_qwen`, `RCM_LLM_GGUF_PATH`,
`RCM_LLM_N_GPU_LAYERS=-1` on a GPU instance, `LOCAL_LLM_BASE_URL` when the model runs in its own server,
`RCM_WHISPER_MODEL`, `RCM_WHISPER_DEVICE=cuda` and `RCM_WHISPER_COMPUTE_TYPE=float16` on a GPU.

Credentials are not settings. On EC2 the instance role gives them; on a laptop AWS_ACCESS_KEY_ID /
AWS_SECRET_ACCESS_KEY (only for `push-s3`).

## The IAM policy the instance role needs (least privilege)

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": ["s3:ListBucket"], "Resource": "arn:aws:s3:::BUCKET"},
  {"Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"], "Resource": "arn:aws:s3:::BUCKET/*"}
]}
```
Add `kms:Encrypt`, `kms:Decrypt`, `kms:GenerateDataKey` on the key when RCM_S3_KMS_KEY_ID is used. The bucket should
block all public access and have versioning on; a lifecycle rule can expire `uploads/doctor_audio/` after the agreed
retention.

## Machines

* **Model**: Qwen2.5-7B Q4 is 4.4 GB and Whisper 1.6 GB. On this laptop's CPU a dictation takes about 100 s; on a GPU
  instance with 24 GB (for example g5.xlarge, A10G) all layers fit (`RCM_LLM_N_GPU_LAYERS=-1`) and it takes seconds.
  Best run as its own service (`docker compose --profile llm`, the llama.cpp `:server-cuda` image) with the API
  pointing at it (`LOCAL_LLM_BASE_URL`), so API processes stay small.
* **API and worker**: CPU instances; the prediction models take about 0.6 GB per process.
* **Region / data residency**: the recordings and claims are health data of Saudi patients. Choose the region with the
  hospital's compliance team (Saudi PDPL and the health regulators' hosting rules) before loading real patients.

## Steps

1. Create the bucket (block public access, versioning, SSE), the RDS database, and an EC2 role with the policy above.
2. On the laptop: `python ml/build_icd10am.py --from-file <licensed list>` (or `--from-package` for development), then
   `AWS_S3_BUCKET=<bucket> python scripts/aws_sync.py push-s3 --dry-run`, then without `--dry-run`.
3. On EC2: the images from `docker/` with `.env` (bucket, region, DATABASE_URL, RCM_DATA_KEY, secrets); the entrypoint
   pulls models and reference data from S3 (`RCM_PULL_MODELS_ON_START=1`), then starts the service.
