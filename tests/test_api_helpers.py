"""The API's shared helpers: model-failure errors and telling added databases apart by id."""

from querymind.api.deps import OwnKey
from querymind.api.errors import brief, model_failure
from querymind.config import ModelSpec
from querymind.connections import is_connection_id
from querymind.databases import is_upload_id

OWN = OwnKey(ModelSpec.parse("openai:gpt-test", "model"), "sk-secret-123")
TEMPLATES = {"quota": "Quota used up ({message}).", "failed": "Model failed ({message})."}


def test_a_retired_model_on_an_own_key_says_to_choose_another() -> None:
    error = model_failure(RuntimeError("404 NOT_FOUND"), OWN, **TEMPLATES)
    assert error.status_code == 400
    assert "OpenAI no longer offers the model gpt-test" in error.detail


def test_a_missing_model_on_the_site_key_is_a_plain_failure() -> None:
    error = model_failure(RuntimeError("404 NOT_FOUND"), None, **TEMPLATES)
    assert error.status_code == 502 and error.detail.startswith("Model failed (")


def test_a_used_up_quota_is_429() -> None:
    error = model_failure(RuntimeError("429 rate limit"), None, **TEMPLATES)
    assert error.status_code == 429
    assert error.detail == "Quota used up (RuntimeError: 429 rate limit)."


def test_the_own_key_never_appears_in_the_message() -> None:
    exc = RuntimeError(f"Incorrect API key provided: {OWN.key}")
    error = model_failure(exc, OWN, **TEMPLATES)
    assert error.status_code == 502
    assert OWN.key not in error.detail and "[your key]" in error.detail


def test_templates_without_a_message_are_used_as_they_are() -> None:
    error = model_failure(RuntimeError("429"), None, quota="Try later.", failed="x")
    assert error.detail == "Try later."


def test_brief_keeps_the_first_line_and_shortens_it() -> None:
    assert brief(ValueError("first\nsecond")) == "ValueError: first"
    assert brief(ValueError("")) == "ValueError"
    assert len(brief(ValueError("x" * 500))) < 200


def test_added_database_ids_are_told_apart_by_prefix() -> None:
    assert is_connection_id("cn-abc") and not is_upload_id("cn-abc")
    assert is_upload_id("db-abc") and not is_connection_id("db-abc")
    assert not is_connection_id("retail") and not is_upload_id("retail")
