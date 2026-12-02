"""Turning failures into short, safe messages for the person who asked.

What a person sees never includes a secret (the site's API keys, a person's own key, the session
or credentials keys) or details of QueryMind's own storage and code (database hosts, users, file
paths). Those details go to the server's log instead.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from querymind.api.deps import OwnKey
from querymind.config import Settings
from querymind.llm import is_model_missing_error, is_rate_limit_error

logger = logging.getLogger(__name__)

SERVER_ERROR = "Something went wrong on the server. Please try again."
MIN_SECRET_LENGTH = 8  # shorter values could match ordinary words


def brief(exc: Exception, limit: int = 160) -> str:
    """The error type and the start of its first line: provider errors can embed whole replies."""
    first = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    if len(first) > limit:
        first = first[: limit - 1] + "…"
    return f"{type(exc).__name__}: {first}" if first else type(exc).__name__


def readable(errors: Sequence[Any]) -> str:
    """One sentence for a rejected request body, instead of a list of validation records."""
    for error in errors:
        where = [str(part) for part in error.get("loc", ()) if part != "body"]
        if error.get("type") == "string_too_long" and where == ["question"]:
            limit = error.get("ctx", {}).get("max_length")
            return f"The question is too long: at most {limit:,} characters."
    first = errors[0] if errors else {}
    where = ".".join(str(part) for part in first.get("loc", ()) if part != "body")
    return f"Invalid request ({where}): {first.get('msg', 'unexpected value')}."


def server_secrets(settings: Settings) -> list[str]:
    """Every secret value in the settings."""
    values = [
        *settings.api_keys.values(),
        settings.session_secret,
        settings.credentials_key,
        *(secret for _, secret in settings.oauth.values()),
        settings.s3.secret_access_key if settings.s3 else None,
    ]
    return [v for v in values if v and len(v) >= MIN_SECRET_LENGTH]


def redact(text: str, settings: Settings, own: OwnKey | None = None) -> str:
    """`text` without the person's own key or any of the server's secrets."""
    if own is not None:
        text = own.redact(text)
    for secret in sorted(server_secrets(settings), key=len, reverse=True):
        text = text.replace(secret, "[secret]")
    return text


def is_internal(exc: BaseException) -> bool:
    """An error from QueryMind's own storage or code, rather than from a model provider. Its text
    can name database hosts, users or file paths, so it is never shown."""
    if isinstance(exc, ConnectionError | TimeoutError):  # a provider that cannot be reached
        return False
    return isinstance(
        exc,
        SQLAlchemyError
        | sqlite3.Error
        | OSError
        | LookupError
        | AttributeError
        | TypeError
        | AssertionError,
    )


def server_error(exc: BaseException, doing: str) -> HTTPException:
    """Log an internal error in full and return the generic message for it."""
    logger.error("%s failed", doing, exc_info=exc)
    return HTTPException(500, SERVER_ERROR)


def model_error_brief(exc: Exception, settings: Settings, own: OwnKey | None) -> str:
    """`brief(exc)` without any secret."""
    return redact(brief(exc), settings, own)


def model_failure(
    exc: Exception, settings: Settings, own: OwnKey | None, *, quota: str, failed: str
) -> HTTPException:
    """The HTTP error for a failed model call.

    - A model the person chose for their own key that the provider does not know, or no longer
      offers to that key: 400, saying to choose another. Providers keep listing retired models,
      so one can be chosen and then refused.
    - A used-up rate limit or quota: 429 with `quota`.
    - An error in QueryMind's own storage or code: 500, described only in the server's log.
    - Anything else: 502 with `failed`.

    `quota` and `failed` may contain `{message}`: the error in brief, without any secret.
    """
    if own is not None and is_model_missing_error(exc):
        return HTTPException(
            400,
            f"{own.label} no longer offers the model {own.spec.name} to your key. Choose another "
            "model in Settings → Model & API key.",
        )
    if is_internal(exc):
        return server_error(exc, "A model request")
    message = model_error_brief(exc, settings, own)
    if is_rate_limit_error(exc):
        return HTTPException(429, quota.format(message=message))
    return HTTPException(502, failed.format(message=message))
