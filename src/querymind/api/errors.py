"""Turning failures into short, safe messages for the person who asked."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import HTTPException

from querymind.api.deps import OwnKey
from querymind.llm import is_model_missing_error, is_rate_limit_error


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


def model_error_brief(exc: Exception, own: OwnKey | None) -> str:
    """`brief(exc)` with the person's key taken out."""
    message = brief(exc)
    return own.redact(message) if own else message


def model_failure(exc: Exception, own: OwnKey | None, *, quota: str, failed: str) -> HTTPException:
    """The HTTP error for a failed model call.

    - A model the person chose for their own key that the provider does not know, or no longer
      offers to that key: 400, saying to choose another. Providers keep listing retired models,
      so one can be chosen and then refused.
    - A used-up rate limit or quota: 429 with `quota`.
    - Anything else: 502 with `failed`.

    `quota` and `failed` may contain `{message}`: the error in brief, without the person's key.
    """
    if own is not None and is_model_missing_error(exc):
        return HTTPException(
            400,
            f"{own.label} no longer offers the model {own.spec.name} to your key. Choose another "
            "model in Settings → Model & API key.",
        )
    message = model_error_brief(exc, own)
    if is_rate_limit_error(exc):
        return HTTPException(429, quota.format(message=message))
    return HTTPException(502, failed.format(message=message))
