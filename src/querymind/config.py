"""Runtime settings loaded from a `.env` file and the process environment."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

SUPPORTED_PROVIDERS = ("google_genai", "groq", "openai", "anthropic")
PROVIDER_KEY_VARS = {
    "google_genai": "GOOGLE_API_KEY",
    "groq": "GROQ_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
}
OAUTH_PROVIDERS = ("google", "github")
MIN_SESSION_SECRET = 32
# Host names the server answers to without sign-in, besides the public URL's and any listed in
# QUERYMIND_ALLOWED_HOSTS. Without sign-in nothing else stops another website from reaching this
# server through DNS rebinding (its own name pointed at this machine), so other names are refused.
LOCAL_HOSTS = ("localhost", "127.0.0.1")
DEFAULT_DEMO_DAILY_LIMIT = 10  # questions per signed-in user per day on the owner's key
DEFAULT_DEMO_GLOBAL_LIMIT = 100  # questions per day across everyone, to protect the owner's quota

DEFAULT_PRIMARY_MODEL = "google_genai:gemini-3.5-flash-lite"
DEFAULT_REQUESTS_PER_MINUTE = 10.0


class ConfigError(ValueError):
    """Raised when a setting is missing or malformed. The message says how to fix it."""


@dataclass(frozen=True)
class S3Settings:
    """An S3-compatible bucket for uploaded databases (Cloudflare R2, Backblaze B2, Amazon S3)."""

    bucket: str
    endpoint: str
    access_key_id: str
    secret_access_key: str = field(repr=False)
    region: str = "auto"


@dataclass(frozen=True)
class ModelSpec:
    """A model reference in `provider:model` form, e.g. `google_genai:gemini-3.5-flash-lite`."""

    provider: str
    name: str

    @classmethod
    def parse(cls, value: str, setting: str = "model") -> ModelSpec:
        provider, sep, name = value.strip().partition(":")
        if not sep or not provider or not name:
            raise ConfigError(
                f"{setting} must look like 'provider:model' "
                f"(e.g. '{DEFAULT_PRIMARY_MODEL}'), got {value!r}."
            )
        if provider not in SUPPORTED_PROVIDERS:
            raise ConfigError(
                f"{setting} uses unknown provider {provider!r}; "
                f"supported providers: {', '.join(SUPPORTED_PROVIDERS)}."
            )
        return cls(provider=provider, name=name)

    def __str__(self) -> str:
        return f"{self.provider}:{self.name}"


@dataclass(frozen=True)
class Settings:
    primary_model: ModelSpec
    fallback_model: ModelSpec | None
    api_keys: Mapping[str, str]
    requests_per_minute: float
    cache_dir: Path | None
    data_dir: Path
    plan: str = "free"  # "free" or "paid": the API plan of the configured keys
    auth: bool = False  # sign-in with Google/GitHub; off means one local user
    app_db_url: str = ""  # SQLAlchemy URL of the app database (users, chats, verified queries)
    session_secret: str | None = None
    public_url: str | None = None  # e.g. https://querymind.example, for OAuth callbacks
    oauth: Mapping[str, tuple[str, str]] = field(default_factory=dict)  # provider: (id, secret)
    demo_daily_limit: int = DEFAULT_DEMO_DAILY_LIMIT
    demo_global_limit: int = DEFAULT_DEMO_GLOBAL_LIMIT
    storage: str = "local"  # where uploaded databases are kept: "local" or "s3"
    s3: S3Settings | None = None
    max_upload_mb: int = 50
    max_databases: int = 10  # uploaded databases per person
    max_storage_mb: int = 200  # uploaded data per person
    allow_private_databases: bool = True  # live connections may reach private network addresses
    credentials_key: str | None = field(default=None, repr=False)  # encrypts saved passwords
    trust_proxy: bool = False  # read the scheme and visitor from X-Forwarded-* headers
    contact_email: str | None = None  # shown on the privacy page
    allowed_hosts: tuple[str, ...] | None = None  # Host headers to answer; None: any

    def api_key_for(self, provider: str) -> str:
        """Return the API key for `provider`, or raise a ConfigError explaining how to set it."""
        var = PROVIDER_KEY_VARS[provider]
        key = self.api_keys.get(var, "")
        if not key:
            raise ConfigError(
                f"{var} is not set. Copy keys.example.env to .env and add your key "
                f"(it is needed for the '{provider}' models)."
            )
        return key


def parse_env_file(text: str) -> dict[str, str]:
    """Parse `KEY=value` lines. Supports comments, blank lines, `export` and quoted values."""
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        values[key] = value
    return values


def load_settings(
    env_file: Path | None = Path(".env"),
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Build Settings from `env_file`, with real environment variables taking precedence."""
    values: dict[str, str] = {}
    if env_file is not None and env_file.is_file():
        values.update(parse_env_file(env_file.read_text(encoding="utf-8")))
    values.update({k: v for k, v in (os.environ if environ is None else environ).items() if v})

    primary = ModelSpec.parse(
        values.get("QUERYMIND_PRIMARY_MODEL") or DEFAULT_PRIMARY_MODEL,
        "QUERYMIND_PRIMARY_MODEL",
    )
    fallback_raw = values.get("QUERYMIND_FALLBACK_MODEL", "")
    fallback = ModelSpec.parse(fallback_raw, "QUERYMIND_FALLBACK_MODEL") if fallback_raw else None

    rpm_raw = values.get("QUERYMIND_REQUESTS_PER_MINUTE") or str(DEFAULT_REQUESTS_PER_MINUTE)
    try:
        rpm = float(rpm_raw)
    except ValueError:
        raise ConfigError(
            f"QUERYMIND_REQUESTS_PER_MINUTE must be a number, got {rpm_raw!r}."
        ) from None
    if rpm <= 0:
        raise ConfigError("QUERYMIND_REQUESTS_PER_MINUTE must be greater than 0.")

    cache_raw = values.get("QUERYMIND_CACHE_DIR", ".cache")
    cache_dir = None if cache_raw.lower() in ("off", "none", "0") else Path(cache_raw)

    plan = values.get("QUERYMIND_API_PLAN", "free").strip().lower()
    if plan not in ("free", "paid"):
        raise ConfigError(f"QUERYMIND_API_PLAN must be 'free' or 'paid', got {plan!r}.")

    data_dir = Path(values.get("QUERYMIND_DATA_DIR", "data"))
    auth = values.get("QUERYMIND_AUTH", "off").strip().lower() in ("on", "true", "1", "yes")
    oauth = {
        provider: (
            values[f"{provider.upper()}_CLIENT_ID"],
            values[f"{provider.upper()}_CLIENT_SECRET"],
        )
        for provider in OAUTH_PROVIDERS
        if values.get(f"{provider.upper()}_CLIENT_ID")
        and values.get(f"{provider.upper()}_CLIENT_SECRET")
    }
    secret = values.get("QUERYMIND_SESSION_SECRET") or None
    if auth:
        if not secret:
            raise ConfigError(
                "QUERYMIND_AUTH=on needs QUERYMIND_SESSION_SECRET, a long random string. "
                'Create one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        if len(secret) < MIN_SESSION_SECRET:
            raise ConfigError(
                f"QUERYMIND_SESSION_SECRET must be at least {MIN_SESSION_SECRET} characters long."
            )
        if not oauth:
            raise ConfigError(
                "QUERYMIND_AUTH=on needs a sign-in provider: set GOOGLE_CLIENT_ID and "
                "GOOGLE_CLIENT_SECRET, or GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET."
            )
    public_url = (values.get("QUERYMIND_PUBLIC_URL") or "").rstrip("/") or None

    storage = values.get("QUERYMIND_STORAGE", "local").strip().lower()
    if storage not in ("local", "s3"):
        raise ConfigError(f"QUERYMIND_STORAGE must be 'local' or 's3', got {storage!r}.")
    s3 = None
    if storage == "s3":
        names = (
            "QUERYMIND_S3_BUCKET",
            "QUERYMIND_S3_ENDPOINT",
            "QUERYMIND_S3_ACCESS_KEY_ID",
            "QUERYMIND_S3_SECRET_ACCESS_KEY",
        )
        missing = [name for name in names if not values.get(name)]
        if missing:
            raise ConfigError(f"QUERYMIND_STORAGE=s3 needs {', '.join(missing)}.")
        s3 = S3Settings(
            *(values[name] for name in names), region=values.get("QUERYMIND_S3_REGION", "auto")
        )

    private = values.get("QUERYMIND_ALLOW_PRIVATE_DATABASES", "").strip().lower()
    if private and private not in ("on", "off", "true", "false", "1", "0", "yes", "no"):
        raise ConfigError(f"QUERYMIND_ALLOW_PRIVATE_DATABASES must be on or off, got {private!r}.")
    # Self-hosting reaches the owner's own databases; a hosted server must not be used to reach
    # its own private network.
    allow_private = private in ("on", "true", "1", "yes") if private else not auth

    proxy = values.get("QUERYMIND_TRUST_PROXY", "").strip().lower()
    if proxy and proxy not in ("on", "off", "true", "false", "1", "0", "yes", "no"):
        raise ConfigError(f"QUERYMIND_TRUST_PROXY must be on or off, got {proxy!r}.")

    allowed_hosts = _allowed_hosts(values.get("QUERYMIND_ALLOWED_HOSTS", ""), auth, public_url)

    contact = (values.get("QUERYMIND_CONTACT_EMAIL") or "").strip() or None
    if contact and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact):
        raise ConfigError(f"QUERYMIND_CONTACT_EMAIL must be an email address, got {contact!r}.")

    return Settings(
        plan=plan,
        auth=auth,
        app_db_url=values.get("QUERYMIND_APP_DB") or f"sqlite:///{data_dir / 'app.sqlite'}",
        session_secret=secret,
        public_url=public_url,
        oauth=oauth,
        demo_daily_limit=_positive_int(
            values, "QUERYMIND_DEMO_DAILY_LIMIT", DEFAULT_DEMO_DAILY_LIMIT
        ),
        storage=storage,
        s3=s3,
        max_upload_mb=_positive_int(values, "QUERYMIND_MAX_UPLOAD_MB", 50),
        max_databases=_positive_int(values, "QUERYMIND_MAX_DATABASES", 10),
        max_storage_mb=_positive_int(values, "QUERYMIND_MAX_STORAGE_MB", 200),
        allow_private_databases=allow_private,
        credentials_key=values.get("QUERYMIND_CREDENTIALS_KEY") or None,
        trust_proxy=proxy in ("on", "true", "1", "yes"),
        contact_email=contact,
        allowed_hosts=allowed_hosts,
        demo_global_limit=_positive_int(
            values, "QUERYMIND_DEMO_GLOBAL_LIMIT", DEFAULT_DEMO_GLOBAL_LIMIT
        ),
        primary_model=primary,
        fallback_model=fallback,
        api_keys={var: values.get(var, "") for var in PROVIDER_KEY_VARS.values()},
        requests_per_minute=rpm,
        cache_dir=cache_dir,
        data_dir=data_dir,
    )


def _allowed_hosts(raw: str, auth: bool, public_url: str | None) -> tuple[str, ...] | None:
    """The Host headers to answer. Without sign-in: this machine's names, the public URL's host
    and any listed. With sign-in, any host unless some are listed (the session cookie only goes
    to the site it came from). "*" answers any host."""
    if raw.strip() == "*":
        return None
    listed = [host.strip().lower() for host in raw.split(",") if host.strip()]
    if auth and not listed:
        return None
    public_host = urlsplit(public_url).hostname if public_url else None
    return tuple(dict.fromkeys([*LOCAL_HOSTS, *([public_host] if public_host else []), *listed]))


def _positive_int(values: Mapping[str, str], name: str, default: int) -> int:
    raw = values.get(name)
    if not raw:
        return default
    try:
        number = int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}.") from None
    if number < 0:
        raise ConfigError(f"{name} cannot be negative.")
    return number
