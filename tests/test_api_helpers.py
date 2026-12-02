"""The API's shared helpers: model-failure errors and telling added databases apart by id."""

from querymind.api.deps import OwnKey
from querymind.api.errors import brief, model_failure
from querymind.config import ModelSpec, load_settings
from querymind.connections import is_connection_id
from querymind.databases import is_upload_id

OWN = OwnKey(ModelSpec.parse("openai:gpt-test", "model"), "sk-secret-123")
SETTINGS = load_settings(None, environ={"GROQ_API_KEY": "gsk-site-secret-456"})
TEMPLATES = {"quota": "Quota used up ({message}).", "failed": "Model failed ({message})."}


def test_a_retired_model_on_an_own_key_says_to_choose_another() -> None:
    error = model_failure(RuntimeError("404 NOT_FOUND"), SETTINGS, OWN, **TEMPLATES)
    assert error.status_code == 400
    assert "OpenAI no longer offers the model gpt-test" in error.detail


def test_a_missing_model_on_the_site_key_is_a_plain_failure() -> None:
    error = model_failure(RuntimeError("404 NOT_FOUND"), SETTINGS, None, **TEMPLATES)
    assert error.status_code == 502 and error.detail.startswith("Model failed (")


def test_a_used_up_quota_is_429() -> None:
    error = model_failure(RuntimeError("429 rate limit"), SETTINGS, None, **TEMPLATES)
    assert error.status_code == 429
    assert error.detail == "Quota used up (RuntimeError: 429 rate limit)."


def test_the_own_key_never_appears_in_the_message() -> None:
    exc = RuntimeError(f"Incorrect API key provided: {OWN.key}")
    error = model_failure(exc, SETTINGS, OWN, **TEMPLATES)
    assert error.status_code == 502
    assert OWN.key not in error.detail and "[your key]" in error.detail


def test_the_sites_secrets_never_appear_in_the_message() -> None:
    error = model_failure(RuntimeError("bad key gsk-site-secret-456"), SETTINGS, None, **TEMPLATES)
    assert "gsk-site-secret-456" not in error.detail and "[secret]" in error.detail


def test_an_internal_error_is_a_generic_500() -> None:
    error = model_failure(KeyError("users.password_hash"), SETTINGS, None, **TEMPLATES)
    assert error.status_code == 500 and "password_hash" not in error.detail


def test_templates_without_a_message_are_used_as_they_are() -> None:
    error = model_failure(RuntimeError("429"), SETTINGS, None, quota="Try later.", failed="x")
    assert error.detail == "Try later."


def test_brief_keeps_the_first_line_and_shortens_it() -> None:
    assert brief(ValueError("first\nsecond")) == "ValueError: first"
    assert brief(ValueError("")) == "ValueError"
    assert len(brief(ValueError("x" * 500))) < 200


def test_added_database_ids_are_told_apart_by_prefix() -> None:
    assert is_connection_id("cn-abc") and not is_upload_id("cn-abc")
    assert is_upload_id("db-abc") and not is_connection_id("db-abc")
    assert not is_connection_id("retail") and not is_upload_id("retail")
