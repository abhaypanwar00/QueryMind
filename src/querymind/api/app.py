"""The FastAPI application: routes, error handlers, sign-in, security headers and the web app."""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import Scope

from querymind.api.errors import readable
from querymind.api.routes import account, chats, choices, databases, questions, system
from querymind.api.service import Service
from querymind.auth import install_auth
from querymind.config import ConfigError
from querymind.engines import DatabaseUnavailableError
from querymind.ratelimit import Limits
from querymind.security import BodyLimit, install_host_check, install_security_headers

NO_CACHE = "no-cache"  # keep a copy, but ask the server whether it changed before using it
FOREVER = "public, max-age=31536000, immutable"


class WebAppFiles(StaticFiles):
    """The built web app, with cache headers: files under /assets have a hash of their content in
    their names, so browsers may keep them for a year; the page itself (index.html) is checked on
    every visit, so a new release shows up at once."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        immutable = path.startswith("assets/") and response.status_code == 200
        response.headers["Cache-Control"] = FOREVER if immutable else NO_CACHE
        return response


def create_app(
    service: Service, ui_dir: Path | None = None, allowed_hosts: Sequence[str] | None = None
) -> FastAPI:
    """The API; with `ui_dir` (the built frontend), the web app is served at / as well.

    `allowed_hosts`: the Host headers to answer (None: any). `querymind serve` passes the
    settings' `allowed_hosts`, which keep other websites out when sign-in is off.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        service.close()

    app = FastAPI(
        title="QueryMind",
        version=version("querymind"),
        description="Ask questions about your databases in plain English.",
        lifespan=lifespan,
    )
    service.start()
    app.state.service = service
    # Per-visitor limits on actions a stranger could repeat; none when running for yourself.
    app.state.limits = Limits.hosted() if service.settings.auth else None
    install_auth(app, service.settings)
    public = service.settings.public_url or ""
    install_security_headers(app, ui_dir, https=public.startswith("https://"))
    app.add_middleware(BodyLimit)
    install_host_check(app, allowed_hosts)

    @app.exception_handler(ConfigError)
    def config_error(request: Any, exc: ConfigError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=503)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request: Any, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": readable(exc.errors())}, status_code=422)

    @app.exception_handler(DatabaseUnavailableError)
    def database_unavailable(request: Any, exc: DatabaseUnavailableError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=503)

    for area in (system, databases, questions, chats, choices, account):
        app.include_router(area.router(service))

    if ui_dir is not None:  # mounted last, so /api routes take precedence

        @app.get("/shared/{token}", include_in_schema=False)
        def shared_page(token: str) -> FileResponse:
            """The web app, which shows the shared chat (the page reads /api/shared/{token})."""
            return FileResponse(ui_dir / "index.html", headers={"Cache-Control": NO_CACHE})

        # Only the web app's files are compressed: compressing the API would also wrap the answer
        # stream, and a compressor may hold back its small events instead of sending them at once.
        files = WebAppFiles(directory=ui_dir, html=True)
        app.mount("/", GZipMiddleware(files, minimum_size=1024), name="ui")
    return app
