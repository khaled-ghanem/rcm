"""Move models and reference data between Hugging Face, this machine and S3.

    python scripts/aws_sync.py pull-hf            # the Qwen GGUF and the trained Whisper CT2 from Hugging Face into models/
    python scripts/aws_sync.py push-s3 [--dry-run] # models/ and reference data up to s3://$RCM_S3_BUCKET/
    python scripts/aws_sync.py pull-s3             # on a fresh EC2 machine at start: everything back down

Only an allowlist moves (`PUSH`): the registry versions an alias points to (production, previous_production...),
the language and speech models, tuning results, and the reference catalogues. The language model is the base
Qwen2.5-7B-Instruct (Q4_K_M): the QLoRA fine-tune was dropped on 2026-10-24 because it wrote stock sentences the
verifier had to remove (docs/services/documentation.md, "Speech and the language model"). Raw exports, processed training data, batch files and databases never go to the
bucket through this script (patient-level data has its own encrypted path, rcm.services.s3_storage). A file already in
the bucket with the same size is skipped, so a second push only sends what changed. Credentials come from the EC2
instance role or the usual AWS variables; the bucket from RCM_S3_BUCKET / AWS_S3_BUCKET.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from rcm.config import get_settings  # noqa: E402

HF_LLM_REPO = "bartowski/Qwen2.5-7B-Instruct-GGUF"
LLM_DIR = "qwen2.5_7b_instruct_base_gguf"
LLM_FILE = "Qwen2.5-7B-Instruct-Q4_K_M.gguf"
HF_ASR_REPO = "khaledghanem00/saudi-rcm-whisper-turbo-ct2"
# (local folder, S3 prefix, glob patterns): what moves, nothing else
PUSH = [
    ("models/registry", "models/registry", ["**/*"]),
    (f"models/{LLM_DIR}", f"models/{LLM_DIR}", ["*.gguf"]),
    ("models/saudi_rcm_whisper_turbo_ct2", "models/saudi_rcm_whisper_turbo_ct2", ["*.bin", "*.json", "*.txt"]),
    ("models/tuning", "models/tuning", ["*.json"]),
    ("data/reference", "reference_data", ["*.json.gz", "*.json", "*.csv"]),
]



def _files(local: Path, patterns: list[str]) -> list[Path]:
    found: set[Path] = set()
    for pattern in patterns:
        found |= {p for p in local.glob(pattern) if p.is_file() and ".cache" not in p.parts}
    if local.name == "registry":
        found = {p for p in found if _in_use(local, p)}
    return sorted(found)


def _in_use(registry: Path, path: Path) -> bool:
    """A registry file moves when it is a model's aliases.json or inside a version an alias points to (all versions of a
    model without aliases)."""
    parts = path.relative_to(registry).parts
    if len(parts) < 2 or parts[1] == "aliases.json":
        return True
    aliases = registry / parts[0] / "aliases.json"
    if not aliases.is_file():
        return True
    return parts[1] in set(json.loads(aliases.read_text()).values())


def _remote_sizes(s3, bucket: str, prefix: str) -> dict[str, int]:
    sizes = {}
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=prefix):
        sizes.update({obj["Key"]: obj["Size"] for obj in page.get("Contents", [])})
    return sizes


def pull_hf(args, settings) -> int:
    from huggingface_hub import snapshot_download

    models = ROOT / "models"
    snapshot_download(args.llm_repo, local_dir=models / LLM_DIR, allow_patterns=[LLM_FILE], token=args.hf_token)
    snapshot_download(args.asr_repo, local_dir=models / "saudi_rcm_whisper_turbo_ct2", token=args.hf_token)
    print(f"models from Hugging Face are in {models}")
    return 0


def _s3(settings):
    import boto3

    if not settings.s3_bucket:
        raise SystemExit("set RCM_S3_BUCKET (or AWS_S3_BUCKET) to the bucket name")
    return boto3.client("s3", region_name=settings.aws_region or None), settings.s3_bucket, settings.s3_prefix.strip("/")


def push_s3(args, settings, s3=None, root: Path = ROOT) -> int:
    client, bucket, prefix = (s3, settings.s3_bucket, settings.s3_prefix.strip("/")) if s3 else _s3(settings)
    extra = {"ServerSideEncryption": "aws:kms", "SSEKMSKeyId": settings.s3_kms_key_id} if settings.s3_kms_key_id \
        else {"ServerSideEncryption": "AES256"}
    sent = skipped = size = 0
    for local, remote, patterns in PUSH:
        base = root / local
        if not base.exists():
            continue
        key_root = f"{prefix}/{remote}" if prefix else remote
        known = _remote_sizes(client, bucket, key_root)
        for path in _files(base, patterns):
            key = f"{key_root}/{path.relative_to(base).as_posix()}"
            if known.get(key) == path.stat().st_size:
                skipped += 1
                continue
            print(("would send " if args.dry_run else "sending ") + f"s3://{bucket}/{key} ({path.stat().st_size / 1e6:.1f} MB)")
            if not args.dry_run:
                client.upload_file(str(path), bucket, key, ExtraArgs=extra)
            sent, size = sent + 1, size + path.stat().st_size
    print(f"{'would send' if args.dry_run else 'sent'} {sent} files ({size / 1e9:.2f} GB), {skipped} already there")
    return 0


def pull_s3(args, settings, s3=None, root: Path = ROOT) -> int:
    client, bucket, prefix = (s3, settings.s3_bucket, settings.s3_prefix.strip("/")) if s3 else _s3(settings)
    got = skipped = 0
    for local, remote, _ in PUSH:
        key_root = f"{prefix}/{remote}" if prefix else remote
        for key, size in _remote_sizes(client, bucket, key_root + "/").items():
            path = root / local / key[len(key_root) + 1:]
            if path.is_file() and path.stat().st_size == size:
                skipped += 1
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            client.download_file(bucket, key, str(path))
            got += 1
    print(f"downloaded {got} files, {skipped} already here")
    return 0


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="command", required=True)
    hf = sub.add_parser("pull-hf")
    hf.add_argument("--llm-repo", default=HF_LLM_REPO)
    hf.add_argument("--asr-repo", default=HF_ASR_REPO)
    hf.add_argument("--hf-token", default=None, help="only for private repositories (or set HF_TOKEN)")
    push = sub.add_parser("push-s3")
    push.add_argument("--dry-run", action="store_true")
    sub.add_parser("pull-s3")
    args = ap.parse_args(argv)
    return {"pull-hf": pull_hf, "push-s3": push_s3, "pull-s3": pull_s3}[args.command](args, settings)


if __name__ == "__main__":
    raise SystemExit(main())
