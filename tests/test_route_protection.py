"""With sign-in on, every API route needs a signed-in account: a sweep over all of them, so a route
added later without the `User` dependency fails here."""

import re
from pathlib import Path

import pytest

from test_auth import ADA, make_app, signed_in_as

# Routes anyone may call: the server's status, and whether and how to sign in.
PUBLIC = {("get", "/api/health"), ("get", "/api/me")}


def api_routes(app: object) -> list[tuple[str, str]]:
    paths = app.openapi()["paths"]  # type: ignore[attr-defined]
    return sorted((method, path) for path, item in paths.items() for method in item)


def test_every_api_route_refuses_a_visitor_who_is_not_signed_in(
    tmp_path: Path, shop_db: Path
) -> None:
    client = make_app(tmp_path, shop_db)
    routes = api_routes(client.app)
    assert len(routes) >= 39  # the sweep sees the whole API
    for method, path in routes:
        url = re.sub(r"\{[^}]+\}", "x", path)
        response = client.request(method, url, json={})
        if (method, path) in PUBLIC:
            assert response.status_code == 200, (method, path)
        else:
            assert response.status_code == 401, (method, path, response.status_code)


def test_signing_out_ends_access(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path, shop_db).app
    ada = signed_in_as(app, monkeypatch, ADA)
    assert ada.get("/api/chats").status_code == 200
    assert ada.post("/auth/logout").status_code == 204
    assert ada.get("/api/chats").status_code == 401
