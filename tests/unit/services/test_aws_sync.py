import argparse
import importlib.util
from pathlib import Path

import boto3
from moto import mock_aws

from rcm.config.settings import Settings

SPEC = importlib.util.spec_from_file_location("aws_sync", Path(__file__).parents[3] / "scripts" / "aws_sync.py")
aws_sync = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(aws_sync)


def tree(root: Path) -> None:
    for rel, size in {"models/registry/full/v1/boosters.joblib": 10, "models/registry/full/v0/boosters.joblib": 9,
                      "models/registry/full/aliases.json": 0, "models/qwen2.5_7b_instruct_base_gguf/m.gguf": 20,
                      "models/qwen2.5_7b_instruct_base_gguf/.cache/huggingface/x.lock": 1,
                      "models/saudi_rcm_whisper_turbo_ct2/model.bin": 30, "data/reference/icd10am.json.gz": 5,
                      "data/raw/approval_data.csv": 99, "data/batches/b1_result.xlsx": 7, "rcm.db": 3}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * size)
    (root / "models/registry/full/aliases.json").write_text('{"production": "v1", "latest": "v1"}')


def test_push_sends_only_the_allowlist_and_pull_brings_it_back(tmp_path, monkeypatch):
    for name, value in {"AWS_ACCESS_KEY_ID": "t", "AWS_SECRET_ACCESS_KEY": "t", "AWS_DEFAULT_REGION": "me-central-1"}.items():
        monkeypatch.setenv(name, value)
    source, fresh = tmp_path / "laptop", tmp_path / "ec2"
    tree(source)
    settings = Settings(_env_file=None, s3_bucket="teriaq-models", s3_prefix="prod")
    with mock_aws():
        s3 = boto3.client("s3", region_name="me-central-1")
        s3.create_bucket(Bucket="teriaq-models", CreateBucketConfiguration={"LocationConstraint": "me-central-1"})
        aws_sync.push_s3(argparse.Namespace(dry_run=False), settings, s3, root=source)
        keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket="teriaq-models")["Contents"])
        assert keys == ["prod/models/qwen2.5_7b_instruct_base_gguf/m.gguf",
                        "prod/models/registry/full/aliases.json", "prod/models/registry/full/v1/boosters.joblib",
                        "prod/models/saudi_rcm_whisper_turbo_ct2/model.bin", "prod/reference_data/icd10am.json.gz"]
        head = s3.head_object(Bucket="teriaq-models", Key="prod/models/qwen2.5_7b_instruct_base_gguf/m.gguf")
        assert head["ServerSideEncryption"] == "AES256"  # never data/raw, batches, the database, the HF cache, old versions
        aws_sync.push_s3(argparse.Namespace(dry_run=False), settings, s3, root=source)  # nothing changed: nothing sent
        aws_sync.pull_s3(argparse.Namespace(), settings, s3, root=fresh)
        assert (fresh / "models/saudi_rcm_whisper_turbo_ct2/model.bin").stat().st_size == 30
        assert (fresh / "data/reference/icd10am.json.gz").is_file() and not (fresh / "data/raw").exists()
