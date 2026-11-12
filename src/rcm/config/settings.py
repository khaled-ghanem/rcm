"""Runtime settings, read from environment variables prefixed with RCM_ (or from a .env file).

A few also accept the names AWS and container tooling use (DATABASE_URL, AWS_S3_BUCKET, AWS_REGION, LLM_PROVIDER,
LOCAL_LLM_BASE_URL); the RCM_ name wins when both are set. AWS credentials are never settings: boto3 reads them from the
instance role on EC2 (or AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY on a laptop).
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_DEFAULT_SECRETS = {"change-me", "dev-secret", ""}
# One deployment per service (docs/ARCHITECTURE.md, "Deployments and profiles"); `suite` is the demo, `control` the
# operator's own application. The three API profiles serve hospital systems by key and only operator accounts.
ProductProfile = Literal["suite", "recovery", "insights", "prior_auth", "claims", "documentation", "control"]
API_PROFILES = frozenset({"prior_auth", "claims", "documentation"})
# One service each: their entitlements come from Control (docs/ARCHITECTURE.md, "Control").
SERVICE_PROFILES = frozenset({"recovery", "insights", "prior_auth", "claims", "documentation"})
# An API key names its service: a deployment refuses another service's key before looking it up.
KEY_PREFIXES = {"prior_auth": "tq_pa_", "claims": "tq_cl_", "documentation": "tq_doc_"}
# the services each profile publishes (the routes themselves: rcm.api.products)
PROFILE_SERVICES: dict[str, frozenset[str]] = {
    "suite": frozenset({"recovery", "prior_auth", "claims", "documentation", "insights"}),
    "recovery": frozenset({"recovery"}),
    "insights": frozenset({"insights"}),
    "prior_auth": frozenset({"prior_auth"}),
    "claims": frozenset({"claims"}),
    "documentation": frozenset({"documentation"}),
    "control": frozenset(),
}
LEGACY_KEY_PREFIX = "tq_live_"  # issued by an organization's admin before Control; read until the cut-over
RETIRED_PROFILES = {"prediction": "The prediction profile was split: set RCM_PRODUCT_PROFILE to prior_auth or claims"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RCM_", env_file=".env", extra="ignore", populate_by_name=True)

    env: Literal["dev", "test", "prod"] = "dev"
    # Independent deployments share code, but expose only their product's operations. The demo uses the default.
    product_profile: ProductProfile = "suite"
    control_database_url: SecretStr = SecretStr("")
    # "profile": a single-service database holds only the kernel and its own tables (rcm.db.session.PROFILE_TABLES)
    schema_scope: Literal["all", "profile"] = "all"
    control_agent_url: str = ""
    control_agent_key: SecretStr = SecretStr("")
    control_webhook_url: SecretStr = SecretStr("")
    # Control signs the entitlement snapshots with its Ed25519 private key (Control only, a secret; written by
    # `python -m rcm.control.keys`); every product deployment verifies them with the public key.
    control_signing_key: SecretStr = SecretStr("")
    control_public_key: str = ""
    entitlement_sync_seconds: int = Field(default=60, ge=10, le=3600)
    entitlement_grace_hours: int = Field(default=72, ge=1, le=720)  # then a service profile in prod fails closed
    # Control's server actions (rcm.control.server): the main server it may start, stop and run the one allow-listed
    # SSM document on, through its own instance role (no keys). Empty instance id: the server page is off.
    control_server_instance_id: str = Field(default="", pattern=r"^(i-[0-9a-f]{8,17})?$")
    control_server_region: str = Field(default="us-east-1", pattern=r"^[a-z]{2}(-[a-z]+)+-[0-9]$")
    control_server_document: str = Field(default="teriaq-server-action", pattern=r"^[A-Za-z0-9_.-]{3,128}$")
    # the deployments (folders under /srv/teriaq on that server) an action may name, comma-separated
    control_server_deployments: str = "demo"
    # Control's own public address: a service enrolled from Control reports and pulls there (rcm.control.deploys)
    control_public_url: str = Field(default="https://control.teriaqhealth.com", pattern=r"^https://[^\s/]+$")
    # Cloudflare for a service's hostname: a token limited to the main server's tunnel and the zone's DNS (docs/
    # SECURITY.md), the account, zone and tunnel ids. Without a token Control shows the manual steps instead.
    control_cloudflare_token: SecretStr = SecretStr("")
    control_cloudflare_account_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    control_cloudflare_zone_id: str = Field(default="", pattern=r"^([0-9a-f]{32})?$")
    control_cloudflare_tunnel_id: str = Field(default="", pattern=r"^([0-9a-f-]{36})?$")
    backup_dir: Path = Path("data/backups")
    backup_replica_dir: Path | None = None
    backup_keep_days: int = Field(default=14, ge=1, le=365)
    backup_interval_hours: int = Field(default=24, ge=1, le=168)
    operations_interval_seconds: int = Field(default=60, ge=10, le=3600)
    # a service's maintenance worker leaves the telemetry to its read-only reporter (docker/deployments/service)
    operations_report: bool = True
    operations_api_url: str = "http://127.0.0.1:8000/readyz"
    privacy_enforce: bool | None = None
    privacy_export_max_bytes: int = Field(default=50 * 1024 * 1024, ge=1024, le=1024 * 1024 * 1024)
    metering_enabled: bool = True
    api_max_lines: int = Field(default=200, ge=1, le=5000)
    log_level: str = "INFO"
    log_json: bool = False

    data_dir: Path = Path("data")
    raw_data_path: Path = Path("data/raw/approval_data_sent_to_cand.csv")
    clean_data_path: Path = Path("data/processed/claims_clean.parquet")
    registry_dir: Path = Path("models/registry")
    rules_dir: Path = Path("rules")
    reports_dir: Path = Path("docs/reports")
    # Labelled lines rules are measured on (the cleaned export the model was trained from; its `valid` months are used).
    # One history for every tenant until tenants have their own (built from their answered uploads).
    history_path: Path | None = Path("data/processed/claims_clean.parquet")

    database_url: SecretStr = Field(default=SecretStr("sqlite:///./rcm.db"), validation_alias=AliasChoices("RCM_DATABASE_URL", "DATABASE_URL"))
    redis_url: SecretStr = SecretStr("redis://localhost:6379/0")

    jwt_secret: SecretStr = SecretStr("change-me")
    session_minutes: int = Field(default=720, ge=5)  # how long one web session lasts (12 hours: one shift)
    # staying signed in (rcm.api.grants): the browser renews its session without the password while it is used at least
    # once in this many days (0 = sign in every session)
    refresh_days: int = Field(default=30, ge=0, le=90)
    # a browser where the person passed the second step skips it for this many days if they tick "trust this browser"
    # (0 = always ask); a new password or a reset second step ends it
    trusted_device_days: int = Field(default=30, ge=0, le=90)
    # two-step sign-in (rcm.admin.mfa): when on, administrators (Teriaq's owner included) must use an authenticator app,
    # and a hospital may require it of everyone. Unset: on in prod, off in dev and test. REQUIRE_MFA=0 turns it off on a
    # server (the demo); people who turned it on themselves are still asked for their code.
    mfa_required: bool = Field(default=False, validation_alias=AliasChoices(
        "mfa_required", "RCM_MFA_REQUIRED", "REQUIRE_MFA", "RCM_REQUIRE_MFA"))
    mfa_issuer: str = "Teriaq"  # the name the authenticator app shows next to the account
    # the first admin, made at start when no account has this name (the password only ever comes from the environment)
    bootstrap_admin_username: str = ""
    bootstrap_admin_password: SecretStr = SecretStr("")
    bootstrap_admin_tenant: str = "demo"
    # demo keys (made by the admin after the introductory meeting) open this synthetic tenant (a sandbox world, never
    # real data); empty = no demo keys
    demo_tenant: str = ""
    demo_invite_days: int = Field(default=7, ge=1, le=60)  # how long a new demo key works unless the admin says otherwise
    demo_trial_keep_days: int = Field(default=30, ge=1, le=365)  # a trial space is purged this long after its key ends
    # the public site: the company page and a contact address (the booking page and its service: below)
    site_linkedin_url: str = ""
    site_whatsapp: str = ""  # the site's WhatsApp contact, e.g. +201014689818 (only its digits are used); empty = none
    contact_email: str = ""  # the owner's address: the booking page, the privacy policy and the terms
    support_email: str = ""  # subscribers who cannot reach the platform write here (/signin); empty = contact_email
    # booking a meeting + demo (rcm.booking, its own small service): free times from the owner's Google Calendar, the
    # fee paid with PayPal before the booking exists. booking_fee_usd 0 = free; unset = no fee shown and no payment.
    booking_fee_usd: float | None = Field(default=None, ge=0)
    booking_timezone: str = "Africa/Cairo"  # the owner's clock: the hours below are in it
    booking_hours: str = "sun-thu 10:00-16:00"  # "sun-thu 10:00-16:00; sat 11:00-13:00"
    booking_slot_minutes: int = Field(default=30, ge=15, le=240)  # the free diagnosis session
    booking_days_ahead: int = Field(default=21, ge=1, le=90)
    booking_min_notice_hours: int = Field(default=24, ge=0, le=336)
    booking_hold_minutes: int = Field(default=15, ge=5, le=60)  # a time is kept for a visitor while they pay
    booking_database_url: SecretStr = SecretStr("")  # empty = sqlite in <data_dir>/booking/booking.db (its own database, not the app's)
    google_client_id: str = ""  # an OAuth client of the owner's Google Cloud project (python -m rcm.booking.google_auth)
    google_client_secret: SecretStr = SecretStr("")
    google_refresh_token: SecretStr = SecretStr("")  # made once by google_auth; lets the service read free times and add events
    google_calendar_id: str = "primary"
    paypal_client_id: str = ""  # a PayPal REST app (developer.paypal.com); the client id is public, the secret is not
    paypal_client_secret: SecretStr = SecretStr("")
    paypal_env: Literal["sandbox", "live"] = "sandbox"
    # paying the fee by card with Paymob (Egypt): the visitor pays on Paymob's page and comes back; Paymob also tells
    # the server (notification, HMAC-signed). Keys from Paymob's dashboard, Developers (test keys in Test mode)
    paymob_secret_key: SecretStr = SecretStr("")
    paymob_public_key: str = ""
    paymob_integration_id: int | None = None  # the "Card Online" integration (Test or Live, as the keys)
    paymob_hmac_secret: SecretStr = SecretStr("")
    paymob_currency: str = "EGP"  # the integration's currency
    paymob_amount: float | None = Field(default=None, gt=0)  # the fee by card, in paymob_currency; unset = no card
    paymob_api: str = "https://accept.paymob.com"
    paymob_checkout: str = "https://eg.checkout.paymob.com/"
    site_url: str = ""  # the site's public address (Paymob's return and notification); empty = the visitor's page
    # subscriptions (docs/ARCHITECTURE.md, "Owner console and organization admin"): admins of this tenant run Teriaq's owner console; empty = no owner console
    platform_tenant: str = ""
    owner_email: str = ""  # gets every subscription reminder; also the renewal contact in them
    mail_from: str = ""  # a verified Amazon SES sender; empty = reminders are only logged
    app_url: str = ""  # the platform's address, linked from reminders
    # hospitals' own models (production@<tenant>) kept loaded at once, ~0.6 GB each; 0 = everyone on the general model
    tenant_models_max: int = Field(default=2, ge=0, le=20)
    hash_secret: SecretStr = SecretStr("change-me")
    # Fernet key(s) encrypting clinical text in the claims tables (rcm.db.crypto); required to load real claims in prod
    data_key: SecretStr = SecretStr("")
    cors_origins: list[str] = Field(default_factory=list)

    batch_mode: Literal["inline", "queue"] = "inline"  # inline: API process runs uploads; queue: `make worker` does
    worker_poll_seconds: float = Field(default=2.0, gt=0)
    worker_stale_minutes: int = Field(default=30, ge=1)
    outlier_cut_boost: float = Field(default=0.25, ge=0.0, le=1.0)

    llm_enabled: bool = False
    llm_base_url: str | None = None
    gemini_api_key: SecretStr = SecretStr("")  # RCM_GEMINI_API_KEY; empty means advice uses the standard wording only
    llm_model: str = "gemini-2.5-flash"
    llm_judge: bool = True  # a second model call checks the advice against the evidence before it is shown
    translate_names: bool = True  # machine-translate payer, department and service names for the Arabic interface
    translate_budget_seconds: float = Field(default=90.0, gt=0)
    advice_per_minute: int = Field(default=30, ge=1)
    api_key_per_minute: int = Field(default=60, ge=1)  # metered calls per minute for each hospital-system key
    member_history_days: int = Field(default=120, ge=0)  # cross-request member history kept (0 = not kept at all)
    # the language model of every task (rcm/services/llm_engine.py): the local Qwen unless an external one is named
    llm_provider: Literal["local_qwen", "anthropic", "gemini", "none"] = Field(
        default="local_qwen", validation_alias=AliasChoices("RCM_LLM_PROVIDER", "LLM_PROVIDER"))
    llm_gguf_path: str = "models/qwen2.5_7b_instruct_base_gguf/Qwen2.5-7B-Instruct-Q4_K_M.gguf"
    local_llm_base_url: str = Field(default="", validation_alias=AliasChoices("RCM_LOCAL_LLM_BASE_URL", "LOCAL_LLM_BASE_URL"))
    llm_n_ctx: int = Field(default=8192, ge=1024)
    llm_n_gpu_layers: int = Field(default=0, ge=-1)  # -1 = every layer on the GPU (a 7B Q4 needs about 6 GB)
    llm_threads: int = Field(default=0, ge=0)  # 0 = llama.cpp's choice
    whisper_model: str = "models/saudi_rcm_whisper_turbo_ct2"  # a faster-whisper (CTranslate2) folder or model name
    whisper_device: str = "auto"
    whisper_compute_type: str = "int8"
    icd_catalog_path: Path = Path("data/reference/icd10am.json.gz")  # built by ml/build_icd10am.py
    # storage (rcm/storage): with a bucket every file goes to S3 (EC2); without one it stays under data_dir
    s3_bucket: str = Field(default="", validation_alias=AliasChoices("RCM_S3_BUCKET", "AWS_S3_BUCKET"))
    s3_prefix: str = ""  # e.g. "prod/" to share a bucket between environments
    s3_kms_key_id: str = ""  # SSE-KMS key for the bucket objects; empty = SSE-S3 (AES-256)
    aws_region: str = Field(default="", validation_alias=AliasChoices("RCM_AWS_REGION", "AWS_REGION", "AWS_DEFAULT_REGION"))
    dictation_per_minute: int = Field(default=10, ge=1)
    # process dictations in the background (202, the page polls): for CPU servers where a dictation takes minutes
    dictation_async: bool = False
    # recovery agent models: "auto" follows llm_provider; a name picks that provider for the agent only
    recovery_llm: str = "auto"  # auto | local_qwen | anthropic | gemini | none
    anthropic_api_key: SecretStr = SecretStr("")  # RCM_ANTHROPIC_API_KEY
    recovery_reader_model: str = "claude-haiku-5-5"  # reads records and remarks the rules cannot (many cheap calls)
    recovery_writer_model: str = "claude-opus-5-5"  # polishes appeal letters (few calls, quality matters)
    # the clinical reviewer's model (docs/services/recovery.md, C28, C33): off until the owner chooses the model and
    # where it runs (a legal opinion before clinical text leaves the Kingdom); "on" uses the writer model of a hosted
    # provider, never a small local one, and only ever in shadow (C38)
    recovery_reviewer: str = "off"  # off | on
    # dictations, papers, remarks and claim notes may reach an external model provider (anthropic, gemini) only for the
    # synthetic demo tenant, unless this is set (rcm.platform.clinical_text); the local model is always allowed
    allow_external_llm_clinical: bool = False
    ocr: str = "auto"  # auto (read scanned papers when tesseract with ara + eng is installed) | off
    advise_timeout_ms: int = 1500
    alert_webhook_url: SecretStr | None = None

    @field_validator("product_profile", mode="before")
    @classmethod
    def _name_the_replacement_of_a_retired_profile(cls, value):
        if isinstance(value, str) and value in RETIRED_PROFILES:
            raise ValueError(RETIRED_PROFILES[value])
        return value

    @model_validator(mode="after")
    def _reject_default_secrets_in_prod(self) -> Settings:
        if "mfa_required" not in self.model_fields_set:  # nobody said: required on a production server only
            self.mfa_required = self.env == "prod"
        if self.env == "prod":
            for name in ("jwt_secret", "hash_secret"):
                if secret_value(getattr(self, name)) in _DEFAULT_SECRETS:
                    raise ValueError(f"RCM_{name.upper()} must be set to a non-default value in prod")
        return self


def secret_value(value: SecretStr | str | None) -> str:
    """The plain value of a secret setting, for the one call that needs it; settings print secrets as stars.

    A settings copy made with `model_copy(update=...)` keeps a plain string, so both are accepted."""
    if isinstance(value, SecretStr):
        return value.get_secret_value()
    return value or ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
