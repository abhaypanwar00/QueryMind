from dataclasses import replace
from pathlib import Path

import pytest

from querymind.ratelimit import RateLimiter
from test_auth import ADA, ALAN, make_app, signed_in_as


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_each_visitor_gets_a_number_of_requests_per_window() -> None:
    clock = Clock()
    limiter = RateLimiter(limit=2, window_s=60, clock=clock)
    assert limiter.allow("a") and limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.allow("b")  # someone else is unaffected
    clock.now += 61
    assert limiter.allow("a")  # the window has moved on


def test_the_limiter_forgets_idle_visitors() -> None:
    clock = Clock()
    limiter = RateLimiter(limit=1, window_s=10, clock=clock, max_keys=3)
    for key in "abcd":
        limiter.allow(key)
        clock.now += 1
    assert len(limiter) <= 3  # memory stays bounded however many addresses arrive


def test_hosted_sign_in_is_limited_per_visitor(tmp_path: Path, shop_db: Path) -> None:
    client = make_app(tmp_path, shop_db)
    for _ in range(20):
        assert client.get("/auth/github/login", follow_redirects=False).status_code == 302
    refused = client.get("/auth/github/login", follow_redirects=False)
    assert refused.status_code == 429
    assert "Too many sign-in attempts" in refused.json()["detail"]
    assert refused.headers["retry-after"].isdigit()


def test_connection_tests_are_limited_per_account(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path, shop_db).app
    ada = signed_in_as(app, monkeypatch, ADA)
    form = {
        "engine": "mysql",
        "host": "10.0.0.1",
        "database": "d",
        "username": "u",
        "password": "p",
    }
    for _ in range(20):
        assert ada.post("/api/databases/connect/test", json=form).status_code == 400  # private
    assert ada.post("/api/databases/connect/test", json=form).status_code == 429
    assert ada.post("/api/databases/connect", json={**form, "name": "x"}).status_code == 429


def test_self_hosting_is_never_limited(tmp_path: Path, shop_db: Path) -> None:
    client = make_app(tmp_path, shop_db, auth_on=False)
    form = {"engine": "mysql", "host": "127.0.0.1", "port": 9, "database": "d", "username": "u"}
    codes = {client.post("/api/databases/connect/test", json=form).status_code for _ in range(25)}
    assert 429 not in codes


def test_costly_requests_are_limited_per_account(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from querymind.api.routes import system
    from querymind.providers import ModelList

    app = make_app(tmp_path, shop_db).app
    small = {name: RateLimiter(2, 600) for name in ("ask", "query", "keys")}
    app.state.limits = replace(app.state.limits, **small)
    monkeypatch.setattr(system, "list_models", lambda provider, key: ModelList(["m"], "m"))
    ada = signed_in_as(app, monkeypatch, ADA)

    # Questions: each runs the agent (and, streamed, a thread of its own).
    asked = [ada.post("/api/ask", json={"question": "q"}).status_code for _ in range(2)]
    assert 429 not in asked
    refused = ada.post("/api/ask/stream", json={"question": "q"})
    assert refused.status_code == 429 and "Too many questions" in refused.json()["detail"]

    # Exports and ratings run SQL; they share one limit.
    export = {"sql": "SELECT name FROM customers", "database": "shop"}
    assert [ada.post("/api/export", json=export).status_code for _ in range(2)] == [200, 200]
    rating = {"question": "q", "sql": "SELECT 1", "rating": "down", "database": "shop"}
    assert ada.post("/api/feedback", json=rating).status_code == 429

    # Key checks make this server call a provider with any key it is sent.
    check = {"json": {"provider": "openai"}, "headers": {"X-QueryMind-Key": "k"}}
    assert [ada.post("/api/models", **check).status_code for _ in range(3)] == [200, 200, 429]

    alan = signed_in_as(app, monkeypatch, ALAN)  # someone else is unaffected
    assert alan.post("/api/export", json=export).status_code == 200
