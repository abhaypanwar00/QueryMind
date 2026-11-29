"""Runtime settings loaded from a `.env` file and the process environment."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_PROVIDERS = ("google_genai", "groq")
PROVIDER_KEY_VARS = {"google_genai": "GOOGLE_API_KEY", "groq": "GROQ_API_KEY"}

DEFAULT_PRIMARY_MODEL = "google_genai:gemini-3.5-flash-lite"
DEFAULT_REQUESTS_PER_MINUTE = 10.0


class ConfigError(ValueError):
    """Raised when a setting is missing or malformed. The message says how to fix it."""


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

    return Settings(
        plan=plan,
        primary_model=primary,
        fallback_model=fallback,
        api_keys={var: values.get(var, "") for var in PROVIDER_KEY_VARS.values()},
        requests_per_minute=rpm,
        cache_dir=cache_dir,
        data_dir=Path(values.get("QUERYMIND_DATA_DIR", "data")),
    )
