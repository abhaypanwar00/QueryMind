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
    "bad", ["gemini-3.5-flash-lite", ":model", "google_genai:", "openai:gpt-5"]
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
