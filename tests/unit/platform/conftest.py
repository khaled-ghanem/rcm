
import pytest
from cryptography.fernet import Fernet

from rcm.config import Settings
from rcm.config.settings import secret_value
from rcm.db.session import create_schema, make_engine, make_session_factory


@pytest.fixture()
def platform_settings(tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()
    settings = Settings(_env_file=None, env="test", data_dir=tmp_path / "data", backup_dir=tmp_path / "backups",
        database_url=f"sqlite:///{tmp_path / 'product.db'}", jwt_secret="j" * 40, hash_secret="h" * 40,
        data_key=key, llm_provider="none", registry_dir=tmp_path / "no-models", history_path=None,
        translate_names=False, mfa_required=False, privacy_enforce=False)
    settings.data_dir.mkdir()
    monkeypatch.setattr("rcm.db.crypto.cipher", lambda: Fernet(key.encode()))
    return settings


@pytest.fixture()
def sessions(platform_settings):
    engine = make_engine(secret_value(platform_settings.database_url))
    create_schema(engine)
    factory = make_session_factory(engine)
    yield factory
    engine.dispose()
