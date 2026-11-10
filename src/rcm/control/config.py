"""Resolve a dedicated control database consistently for its API, worker and backup command."""
from pathlib import Path

from pydantic import SecretStr
from sqlalchemy.engine import make_url

from rcm.config import Settings
from rcm.config.settings import secret_value


def control_settings(original: Settings) -> Settings:
    if original.product_profile != "control":
        raise ValueError("Set RCM_PRODUCT_PROFILE=control for the independent operator platform")
    url = secret_value(original.control_database_url)
    if not url:
        directory = original.data_dir / "control"
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        url = "sqlite:///" + str((directory / "control.db").resolve())
    product_url, control_url = make_url(secret_value(original.database_url)), make_url(url)
    if control_url == product_url or (control_url.drivername.startswith("sqlite") and
                                    product_url.drivername.startswith("sqlite") and
                                    Path(control_url.database or "").resolve() == Path(product_url.database or "").resolve()):
        raise ValueError("The operator platform requires a database separate from the product database")
    platform = original.platform_tenant or "teriaq-control"
    return original.model_copy(update={"database_url": SecretStr(url), "platform_tenant": platform, "demo_tenant": "",
                                       "bootstrap_admin_tenant": platform})
