"""Independent operator API with its own database and identity; no patient tables or clinical service startup."""

from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from sqlalchemy import select

from rcm.admin import mfa
from rcm.api.auth_routes import register_auth_routes
from rcm.api.mfa_routes import register_mfa_routes
from rcm.api.products import restrict_routes
from rcm.config import Settings, get_settings
from rcm.config.settings import secret_value
from rcm.control import models  # noqa: F401 (registers control-only tables)
from rcm.control.config import control_settings
from rcm.control.routes import register_routes
from rcm.db.models import Tenant, UserAccount
from rcm.db.session import create_schema, make_engine, make_session_factory
from rcm.logging import configure_logging
from rcm.platform.accounts import bootstrap_admin
from rcm.platform.errors import error_response
from rcm.platform.http import install_http
from rcm.platform.identity import User, require_role


def create_control_app(settings: Settings | None = None) -> FastAPI:
    settings = control_settings(settings or get_settings())
    if (settings.data_dir / ".restore-quarantine").exists():
        raise ValueError("Restored data is quarantined; complete the release checklist before serving it")
    platform = settings.platform_tenant
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="Teriaq Control", version="0.1.0", docs_url=None, redoc_url=None, openapi_url=None)
    engine = make_engine(secret_value(settings.database_url))
    create_schema(engine, scope="control")
    app.state.settings = settings
    app.state.sessions = make_session_factory(engine)
    bootstrap_admin(app.state.sessions, settings.bootstrap_admin_username, secret_value(settings.bootstrap_admin_password), platform)
    register_auth_routes(app)
    register_mfa_routes(app)
    install_http(app)

    @app.get("/healthz")
    def health():
        return {"status": "ok"}

    @app.get("/readyz")
    def ready():
        try:
            with app.state.sessions() as db:
                db.execute(select(1))
            return {"status": "ready"}
        except Exception:
            return error_response(503, "not_ready", "Control database unavailable")

    @app.get("/v1/me")
    def me(request: Request, user: User = Depends(require_role("viewer"))):
        with app.state.sessions() as db:
            account = db.scalar(select(UserAccount).where(UserAccount.username == user.user_id))
            tenant = db.get(Tenant, user.tenant_id)
            return {"user": user.user_id, "name": user.name or user.user_id, "role": user.role,
                    "console": user.console, "tenant_id": user.tenant_id, "tenant_name": "Teriaq Control",
                    "products": [], "subscriptions": [], "service_roles": {}, "tenant_kind": "other", "support": None,
                    "platform_owner": user.tenant_id == platform and user.role == "admin" and user.console == "admin",
                    "mfa": {"enabled": bool(account and mfa.enabled(account)),
                            "required": bool(account and mfa.required(account, tenant.config_json if tenant else None,
                                                                       settings.mfa_required))}}

    @app.get("/v1/site")
    def site():
        return {"contact_email": settings.contact_email or None, "support_email": settings.support_email or None,
                "linkedin_url": None, "whatsapp": None, "booking_fee_usd": None,
                "booking": {"open": False, "currency": "USD", "slot_minutes": 30, "paypal_client_id": None, "card": None}}

    register_routes(app)
    restrict_routes(app, "control")
    return app
