import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select, text

from rcm.claims import ingest
from rcm.config import get_settings
from rcm.db.crypto import MissingKey
from rcm.db.world_models import Claim, ClaimDocument

SECRET = "s" * 32
CSV = "claim_ref,payer,service_date,service_code,quantity,amount,diagnoses\nE-1,BUPA,2025-01-01,LAB1,1,100,E11.9;I10\n"


@pytest.fixture()
def key(monkeypatch):
    def use(value: str) -> None:
        monkeypatch.setattr(get_settings(), "data_key", value)
    use("")
    return use


def load(sessions):
    ingest.ingest_claims(sessions, "h1", "u1", ingest.read_table(CSV.encode(), "c.csv"), SECRET)
    ingest.add_document(sessions, "h1", "u1", "E-1", "clinical_note", "Note", "Polyuria for three weeks.", attached=True)


def test_clinical_text_is_encrypted_at_rest(real_sessions, key):
    key(Fernet.generate_key().decode())
    load(real_sessions)
    with real_sessions() as db:
        raw_diagnoses = db.execute(text("SELECT diagnoses FROM claims")).scalar()
        raw_sections = db.execute(text("SELECT sections FROM claim_documents")).scalar()
        assert "E11.9" not in raw_diagnoses and '"enc"' in raw_diagnoses
        assert "Polyuria" not in raw_sections and '"enc"' in raw_sections
        assert db.scalar(select(Claim.diagnoses)) == ["E11.9", "I10"]
        assert db.scalar(select(ClaimDocument.sections))[0]["text"] == "Polyuria for three weeks."


def test_keys_rotate_and_plain_rows_still_read(real_sessions, key):
    load(real_sessions)  # written without a key: plain JSON
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    key(old)
    with real_sessions() as db:
        assert db.scalar(select(Claim.diagnoses)) == ["E11.9", "I10"]
        claim = db.scalar(select(Claim))
        claim.diagnoses = ["J45"]  # rewritten under the old key
        db.commit()
    key(f"{new},{old}")  # the new key encrypts, both decrypt
    with real_sessions() as db:
        assert db.scalar(select(Claim.diagnoses)) == ["J45"]


def test_missing_or_wrong_key_is_a_clear_error(real_sessions, key):
    key(Fernet.generate_key().decode())
    load(real_sessions)
    key("")
    with real_sessions() as db, pytest.raises(MissingKey, match="RCM_DATA_KEY"):
        db.scalar(select(Claim.diagnoses))
    key(Fernet.generate_key().decode())
    with real_sessions() as db, pytest.raises(MissingKey, match="does not open"):
        db.scalar(select(Claim.diagnoses))
