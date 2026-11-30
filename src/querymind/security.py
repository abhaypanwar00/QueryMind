"""Response headers that make the web app harder to misuse in a browser.

- A Content-Security-Policy lets the page run only its own scripts (plus the inline theme script,
  allowed by its hash), so injected markup cannot run code, and no other site can frame the page.
- `nosniff` and a referrer policy are set on every response.
- Over HTTPS, browsers are asked to keep using HTTPS (HSTS).

The API docs page (/docs) loads Swagger UI from a CDN, so it is served without the policy.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

from fastapi import FastAPI
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.S)
_WITHOUT_POLICY = ("/docs", "/redoc")
HSTS = "max-age=31536000"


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
