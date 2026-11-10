import pytest
from fastapi.testclient import TestClient

from rcm.api.app import create_app
from rcm.config import Settings
from rcm.config.settings import secret_value
from rcm.models.service import ScoringService
from rcm.platform.identity import create_token


@pytest.fixture()
def settings(tmp_path):
    return Settings(_env_file=None, env="test", database_url=f"sqlite:///{tmp_path / 't.db'}", jwt_secret="s" * 32,
                    hash_secret="h" * 32, translate_names=False, history_path=None,  # never measure on the real export
                    data_dir=tmp_path / "data",  # files (batches, audio) never land in the repository's data/
                    mfa_required=False)  # sign-in tests of one step; tests/api/test_mfa.py turns it on


@pytest.fixture()
def service(registry_with_models):
    return ScoringService(registry_with_models, "rules/rules.yaml", alias="latest")


@pytest.fixture()
def client(settings, service):
    return TestClient(create_app(settings, service), raise_server_exceptions=False)


@pytest.fixture()
def token(settings):
    def make(role="operator", tenant="demo", exp=60):
        return {"Authorization": "Bearer " + create_token(secret_value(settings.jwt_secret), "u1", tenant, role, exp)}
    return make
