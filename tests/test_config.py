from pathlib import Path

import pytest

from querymind.config import (
    DEFAULT_PRIMARY_MODEL,
    ConfigError,
    ModelSpec,
    load_settings,
    parse_env_file,
)


def write_env(tmp_path: Path, text: str) -> Path:
    path = tmp_path / ".env"
    path.write_text(text, encoding="utf-8")
    return path


def test_parse_env_file_handles_comments_quotes_and_export() -> None:
    text = """
# a comment
GOOGLE_API_KEY=abc123
export GROQ_API_KEY="quoted value"
SINGLE='x'
INLINE=value # trailing comment
EMPTY=
not a pair
"""
    assert parse_env_file(text) == {
        "GOOGLE_API_KEY": "abc123",
        "GROQ_API_KEY": "quoted value",
        "SINGLE": "x",
        "INLINE": "value",
        "EMPTY": "",
    }


def test_model_spec_parse_keeps_slashes_and_colons_in_model_name() -> None:
    spec = ModelSpec.parse("groq:openai/gpt-oss-120b")
    assert spec == ModelSpec("groq", "openai/gpt-oss-120b")
    assert str(spec) == "groq:openai/gpt-oss-120b"


@pytest.mark.parametrize(
    "bad", ["gemini-3.5-flash-lite", ":model", "google_genai:", "mistral:large"]
)
def test_model_spec_rejects_malformed_or_unknown(bad: str) -> None:
    with pytest.raises(ConfigError):
        ModelSpec.parse(bad)


def test_defaults_when_env_file_missing(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / "missing.env", environ={})
    assert str(settings.primary_model) == DEFAULT_PRIMARY_MODEL
    assert settings.fallback_model is None
    assert settings.cache_dir == Path(".cache")
    assert settings.requests_per_minute == 10.0


def test_env_file_values_are_loaded(tmp_path: Path) -> None:
    env = write_env(
        tmp_path,
        "GOOGLE_API_KEY=g-key\n"
        "QUERYMIND_PRIMARY_MODEL=google_genai:gemini-3.1-flash-lite\n"
        "QUERYMIND_FALLBACK_MODEL=groq:openai/gpt-oss-120b\n"
        "QUERYMIND_CACHE_DIR=off\n",
    )
    settings = load_settings(env, environ={})
    assert settings.primary_model == ModelSpec("google_genai", "gemini-3.1-flash-lite")
    assert settings.fallback_model == ModelSpec("groq", "openai/gpt-oss-120b")
    assert settings.api_key_for("google_genai") == "g-key"
    assert settings.cache_dir is None


def test_environment_overrides_env_file(tmp_path: Path) -> None:
    env = write_env(tmp_path, "GOOGLE_API_KEY=from-file\n")
    settings = load_settings(env, environ={"GOOGLE_API_KEY": "from-env"})
    assert settings.api_key_for("google_genai") == "from-env"


def test_empty_environment_value_does_not_erase_file_value(tmp_path: Path) -> None:
    env = write_env(tmp_path, "GOOGLE_API_KEY=from-file\n")
    settings = load_settings(env, environ={"GOOGLE_API_KEY": ""})
    assert settings.api_key_for("google_genai") == "from-file"


def test_missing_key_error_explains_the_fix(tmp_path: Path) -> None:
    settings = load_settings(tmp_path / "missing.env", environ={})
    with pytest.raises(ConfigError, match=r"GROQ_API_KEY is not set.*keys\.example\.env"):
        settings.api_key_for("groq")


@pytest.mark.parametrize("value", ["fast", "0", "-5"])
def test_invalid_requests_per_minute(value: str) -> None:
    with pytest.raises(ConfigError, match="QUERYMIND_REQUESTS_PER_MINUTE"):
        load_settings(None, environ={"QUERYMIND_REQUESTS_PER_MINUTE": value})


def test_new_providers_are_supported() -> None:
    from querymind.config import ModelSpec

    assert str(ModelSpec.parse("openai:some-model")) == "openai:some-model"
    assert str(ModelSpec.parse("anthropic:some-model")) == "anthropic:some-model"
    settings = load_settings(None, environ={"OPENAI_API_KEY": "o", "ANTHROPIC_API_KEY": "a"})
    assert settings.api_key_for("openai") == "o" and settings.api_key_for("anthropic") == "a"


def test_hosting_settings_default_to_local_use(tmp_path: Path) -> None:
    settings = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path)})
    assert settings.auth is False
    assert settings.app_db_url == f"sqlite:///{tmp_path / 'app.sqlite'}"
    assert settings.oauth == {}
    assert (settings.demo_daily_limit, settings.demo_global_limit) == (10, 100)


def test_sign_in_needs_a_secret_and_a_provider() -> None:
    base = {"QUERYMIND_AUTH": "on"}
    with pytest.raises(ConfigError, match="QUERYMIND_SESSION_SECRET"):
        load_settings(None, environ=base)
    secret = {**base, "QUERYMIND_SESSION_SECRET": "x" * 40}
    with pytest.raises(ConfigError, match="GOOGLE_CLIENT_ID"):
        load_settings(None, environ=secret)
    with pytest.raises(ConfigError, match="at least 32"):
        load_settings(None, environ={**base, "QUERYMIND_SESSION_SECRET": "short"})
    settings = load_settings(
        None,
        environ={
            **secret,
            "GITHUB_CLIENT_ID": "id",
            "GITHUB_CLIENT_SECRET": "secret",
            "QUERYMIND_APP_DB": "postgresql+psycopg://u:p@host/db",
            "QUERYMIND_PUBLIC_URL": "https://querymind.example/",
            "QUERYMIND_DEMO_DAILY_LIMIT": "3",
        },
    )
    assert settings.auth and settings.oauth == {"github": ("id", "secret")}
    assert settings.app_db_url.startswith("postgresql+psycopg://")
    assert settings.public_url == "https://querymind.example"
    assert settings.demo_daily_limit == 3


def test_upload_storage_settings(tmp_path: Path) -> None:
    settings = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path)})
    assert settings.storage == "local" and settings.s3 is None
    assert (settings.max_upload_mb, settings.max_databases, settings.max_storage_mb) == (
        50,
        10,
        200,
    )
    with pytest.raises(ConfigError, match="QUERYMIND_S3_BUCKET"):
        load_settings(None, environ={"QUERYMIND_STORAGE": "s3"})
    s3 = load_settings(
        None,
        environ={
            "QUERYMIND_STORAGE": "s3",
            "QUERYMIND_S3_BUCKET": "uploads",
            "QUERYMIND_S3_ENDPOINT": "https://example.r2.cloudflarestorage.com",
            "QUERYMIND_S3_ACCESS_KEY_ID": "id",
            "QUERYMIND_S3_SECRET_ACCESS_KEY": "secret",
            "QUERYMIND_MAX_UPLOAD_MB": "20",
        },
    )
    assert s3.s3 is not None and s3.s3.bucket == "uploads" and s3.s3.region == "auto"
    assert s3.max_upload_mb == 20
    with pytest.raises(ConfigError, match="QUERYMIND_STORAGE"):
        load_settings(None, environ={"QUERYMIND_STORAGE": "ftp"})


def test_connection_settings_follow_sign_in(tmp_path: Path) -> None:
    alone = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path)})
    assert alone.allow_private_databases and alone.credentials_key is None
    hosted = {
        "QUERYMIND_AUTH": "on",
        "QUERYMIND_SESSION_SECRET": "s" * 48,
        "GOOGLE_CLIENT_ID": "id",
        "GOOGLE_CLIENT_SECRET": "secret",
    }
    assert not load_settings(None, environ=hosted).allow_private_databases
    opened = load_settings(None, environ=hosted | {"QUERYMIND_ALLOW_PRIVATE_DATABASES": "on"})
    assert opened.allow_private_databases
    closed = load_settings(None, environ={"QUERYMIND_ALLOW_PRIVATE_DATABASES": "off"})
    assert not closed.allow_private_databases
    keyed = load_settings(None, environ={"QUERYMIND_CREDENTIALS_KEY": "k" * 44})
    assert keyed.credentials_key == "k" * 44 and "k" * 44 not in repr(keyed)
    with pytest.raises(ConfigError, match="QUERYMIND_ALLOW_PRIVATE_DATABASES"):
        load_settings(None, environ={"QUERYMIND_ALLOW_PRIVATE_DATABASES": "maybe"})


def test_proxy_headers_are_trusted_only_when_asked(tmp_path: Path) -> None:
    base = {"QUERYMIND_DATA_DIR": str(tmp_path)}
    assert not load_settings(None, environ=base).trust_proxy
    assert load_settings(None, environ={**base, "QUERYMIND_TRUST_PROXY": "on"}).trust_proxy
    assert not load_settings(None, environ={**base, "QUERYMIND_TRUST_PROXY": "off"}).trust_proxy
    with pytest.raises(ConfigError, match="QUERYMIND_TRUST_PROXY"):
        load_settings(None, environ={**base, "QUERYMIND_TRUST_PROXY": "maybe"})


def test_contact_email_must_look_like_one(tmp_path: Path) -> None:
    base = {"QUERYMIND_DATA_DIR": str(tmp_path)}
    assert load_settings(None, environ=base).contact_email is None
    with_email = {**base, "QUERYMIND_CONTACT_EMAIL": " help@example.com "}
    assert load_settings(None, environ=with_email).contact_email == "help@example.com"
    with pytest.raises(ConfigError, match="QUERYMIND_CONTACT_EMAIL"):
        load_settings(None, environ={**base, "QUERYMIND_CONTACT_EMAIL": "not an address"})
