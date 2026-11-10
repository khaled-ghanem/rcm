import boto3
import pytest
from moto import mock_aws

from rcm.batch.storage import fetch_file, read_file, remove_file, write_file
from rcm.config.settings import Settings
from rcm.platform.sealing import MAGIC
from rcm.services import s3_storage
from rcm.services.s3_storage import LocalStore, S3Store, StoreError, appeal_key, audio_key

BUCKET = "teriaq-test"


@pytest.fixture()
def s3(monkeypatch):
    for name, value in {"AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing", "AWS_DEFAULT_REGION": "me-central-1"}.items():
        monkeypatch.setenv(name, value)
    with mock_aws():
        client = boto3.client("s3", region_name="me-central-1")
        client.create_bucket(Bucket=BUCKET, CreateBucketConfiguration={"LocationConstraint": "me-central-1"})
        yield client
    s3_storage.reset()


def test_s3_store_round_trip_encrypts_at_rest_and_lists_under_a_prefix(s3):
    store = S3Store(BUCKET, prefix="prod", client=s3)
    key = audio_key("h1", "ENC-1", ".wav")
    assert key == "uploads/doctor_audio/h1/ENC-1.wav"
    store.put_bytes(key, b"RIFF....", "audio/wav")
    head = s3.head_object(Bucket=BUCKET, Key="prod/" + key)
    assert head["ServerSideEncryption"] == "AES256" and head["ContentType"] == "audio/wav"
    assert store.get_bytes(key) == b"RIFF...." and store.exists(key)
    store.put_bytes(appeal_key("h1", "ENC-1-necessity.json"), b"{}")
    assert store.keys("exports/") == ["exports/recovery_appeals/h1/ENC-1-necessity.json"]
    store.delete(key)
    assert not store.exists(key)
    with pytest.raises(StoreError):
        store.get_bytes(key)


def test_local_store_keeps_keys_inside_its_folder(tmp_path):
    store = LocalStore(tmp_path)
    store.put_bytes("uploads/a.wav", b"x")
    assert store.get_bytes("uploads/a.wav") == b"x" and store.keys("uploads") == ["uploads/a.wav"]
    with pytest.raises(StoreError):
        store.put_bytes("../escape.txt", b"x")


def test_batch_files_are_mirrored_and_fetched_back_on_another_machine(s3, tmp_path, monkeypatch):
    from cryptography.fernet import Fernet

    from rcm.config import get_settings

    monkeypatch.setattr(get_settings(), "data_key", Fernet.generate_key().decode())
    settings = Settings(_env_file=None, s3_bucket=BUCKET, data_dir=tmp_path / "data")
    store = s3_storage.configure(settings)
    store._s3 = s3  # the moto client
    path = tmp_path / "data" / "batches" / "b1.input.csv"
    path.parent.mkdir(parents=True)
    write_file(path, b"VisitDateTime,CategoryName\n")
    stored = s3.get_object(Bucket=BUCKET, Key="batches/b1.input.csv")["Body"].read()
    assert stored.startswith(MAGIC)  # encrypted before it left the machine
    path.unlink()  # another machine: the file is not here
    assert fetch_file(path) and read_file(path) == b"VisitDateTime,CategoryName\n"
    remove_file(path)
    assert not path.exists() and not store.exists("batches/b1.input.csv")
    assert fetch_file(tmp_path / "elsewhere.txt") is False  # outside data_dir: never mirrored


def test_without_a_bucket_nothing_is_mirrored(tmp_path):
    s3_storage.configure(Settings(_env_file=None, data_dir=tmp_path))
    assert s3_storage.mirror() is None and isinstance(s3_storage.get_store(), LocalStore)
    s3_storage.reset()
