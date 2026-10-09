import pytest

from rcm.config.settings import Settings


def test_defaults_are_dev():
    s = Settings(_env_file=None)
    assert s.env == "dev"
    assert str(s.raw_data_path).endswith("approval_data_sent_to_cand.csv")


def test_prod_refuses_default_secrets():
    with pytest.raises(ValueError):
        Settings(_env_file=None, env="prod")


def test_prod_accepts_real_secrets():
    s = Settings(_env_file=None, env="prod", jwt_secret="x" * 32, hash_secret="y" * 32)
    assert s.env == "prod"
