"""Protections around every request: response headers, request size and the Host header.

- A Content-Security-Policy lets the page run only its own scripts (plus the inline theme script,
  allowed by its hash), so injected markup cannot run code, and no other site can frame the page.
- `nosniff` and a referrer policy are set on every response.
- Over HTTPS, browsers are asked to keep using HTTPS (HSTS).

- Request bodies are limited (`BodyLimit`), so nobody can exhaust the server's memory with one huge
  request; uploads have their own, larger limit.
- Without sign-in, only requests for this machine's own names are answered (`install_host_check`),
  so another website cannot reach the server through DNS rebinding.

The API docs page (/docs) loads Swagger UI from a CDN, so it is served without the policy.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Sequence
from pathlib import Path

from fastapi import FastAPI
from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
_WITHOUT_POLICY = ("/docs", "/redoc")
HSTS = "max-age=31536000"
MAX_BODY_BYTES = 4 * 1024 * 1024  # far above any question or saved chat (at most 2 MB)
TOO_LARGE = "This request is too large."


def inline_script_hashes(index_html: str) -> list[str]:
    """CSP sources ('sha256-…') for each inline script in the page."""
    return [
        f"'sha256-{base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()}'"
        for body in _INLINE_SCRIPT.findall(index_html)
    ]


def content_security_policy(script_hashes: list[str]) -> str:
    scripts = " ".join(["'self'", *script_hashes])
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src {scripts}",
            "style-src 'self' 'unsafe-inline'",  # the charts set inline styles
            "img-src 'self' data:",
            "connect-src 'self'",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
            "frame-ancestors 'none'",
        ]
    )


class SecurityHeaders:
    """ASGI middleware adding the headers to every HTTP response without touching its body, so
    streamed answers stream as before."""

    def __init__(self, app: ASGIApp, policy: str, https: bool) -> None:
        self.app = app
        self.policy = policy
        self.https = https

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with_policy = not scope["path"].startswith(_WITHOUT_POLICY)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if with_policy:
                    headers.setdefault("Content-Security-Policy", self.policy)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                if self.https:
                    headers.setdefault("Strict-Transport-Security", HSTS)
            await send(message)

        await self.app(scope, receive, send_with_headers)


def install_security_headers(app: FastAPI, ui_dir: Path | None, https: bool) -> None:
    index = ui_dir / "index.html" if ui_dir is not None else None
    hashes = inline_script_hashes(index.read_text()) if index and index.is_file() else []
    app.add_middleware(SecurityHeaders, policy=content_security_policy(hashes), https=https)


def _is_upload(scope: Scope) -> bool:
    return scope["method"] == "POST" and scope["path"] == "/api/databases"


class BodyLimit:
    """ASGI middleware refusing request bodies over `max_bytes` with 413, before they are read into
    memory: by the declared Content-Length, or while a body without one arrives. Uploads are left
    to their own, larger limit."""

    def __init__(self, app: ASGIApp, max_bytes: int = MAX_BODY_BYTES) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or _is_upload(scope):
            await self.app(scope, receive, send)
            return
        length = Headers(scope=scope).get("content-length")
        if length is not None and (not length.isdigit() or int(length) > self.max_bytes):
            await JSONResponse({"detail": TOO_LARGE}, status_code=413)(scope, receive, send)
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise HTTPException(413, TOO_LARGE)
            return message

        await self.app(scope, counted, send)


def install_host_check(app: FastAPI, allowed_hosts: Sequence[str] | None) -> None:
    """Answer only requests whose Host header is one of `allowed_hosts` (None: any)."""
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(allowed_hosts))
