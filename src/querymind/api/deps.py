"""Route dependencies: who is asking, their own model key, and per-visitor rate limits."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, Header, HTTPException, Request

from querymind.auth import current_user
from querymind.config import ConfigError, ModelSpec
from querymind.providers import PROVIDERS
from querymind.ratelimit import check, visitor

# A route parameter of this type receives the signed-in user (401 when nobody is signed in).
User = Annotated[dict[str, Any], Depends(current_user)]

# For routes that need a signed-in user but do not use it.
signed_in = Depends(current_user)


def limited(kind: str, what: str) -> Any:
    """A route dependency counting the request against the visitor's `kind` limit (see
    `querymind.ratelimit.Limits`; there are none when running QueryMind for yourself)."""

    def count(http: Request, user: User) -> None:
        limits = http.app.state.limits
        check(getattr(limits, kind) if limits else None, visitor(http, user["id"]), what)

    return Depends(count)


@dataclass(frozen=True)
class OwnKey:
    """A person's own model and key for one request (never stored or logged)."""

    spec: ModelSpec
    key: str

    @property
    def label(self) -> str:
        info = PROVIDERS.get(self.spec.provider)
        return info.label if info else self.spec.provider

    def redact(self, text: str) -> str:
        """`text` with the key taken out, for error messages that may quote it."""
        return text.replace(self.key, "[your key]")


def own_key(
    key: Annotated[str | None, Header(alias="X-QueryMind-Key")] = None,
    model: Annotated[str | None, Header(alias="X-QueryMind-Model")] = None,
) -> OwnKey | None:
    """The model and key from the request headers, if the person sent their own."""
    if not key:
        return None
    if not model:
        raise HTTPException(400, "Choose a model for your key (the X-QueryMind-Model header).")
    try:
        spec = ModelSpec.parse(model, "X-QueryMind-Model")
    except ConfigError as exc:
        raise HTTPException(400, str(exc)) from exc
    return OwnKey(spec, key)


OwnKeyHeaders = Annotated[OwnKey | None, Depends(own_key)]
