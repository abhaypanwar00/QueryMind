from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.integrations.starlette_client import OAuthError
from fastapi.testclient import TestClient

from fakes import HashEmbedding, RecordingModel
from querymind import auth
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import Service, create_app, database_names
from querymind.auth import Profile, fetch_profile
from querymind.config import load_settings
from querymind.llm import LLM
from querymind.store import AppStore
from querymind.verified import VerifiedStore

SECRET = "s" * 48


def make_app(
    tmp_path: Path, shop_db: Path, auth_on: bool = True, extra: dict[str, str] | None = None
) -> TestClient:
    environ = {"QUERYMIND_DATA_DIR": str(tmp_path), "GOOGLE_API_KEY": "test", **(extra or {})}
    if auth_on:
        environ |= {
            "QUERYMIND_AUTH": "on",
            "QUERYMIND_SESSION_SECRET": SECRET,
            "GOOGLE_CLIENT_ID": "google-id",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "GITHUB_CLIENT_ID": "github-id",
            "GITHUB_CLIENT_SECRET": "github-secret",
        }
    settings = load_settings(None, environ=environ)
    embed = HashEmbedding()
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    verified = VerifiedStore(store, embed=lambda t: embed(t))
    agent = AgentPipeline(
        LLM(RecordingModel(responses=["x"])), AgentConfig(use_retrieval=False, use_llm_critic=False)
    )
    service = Service(settings, agent, database_names([shop_db]), verified, store)
    return TestClient(create_app(service))


@pytest.fixture
def signed_out(tmp_path: Path, shop_db: Path) -> TestClient:
    return make_app(tmp_path, shop_db)


def fake_provider(monkeypatch: pytest.MonkeyPatch, client: TestClient, profile: Profile) -> None:
    oauth_client = client.app.state.oauth.create_client("google")

    async def token(request: Any) -> dict[str, str]:
        return {"access_token": "t"}

    async def who(provider: str, oauth: Any, token: Any) -> Profile:
        return profile

    monkeypatch.setattr(oauth_client, "authorize_access_token", token)
    monkeypatch.setattr(auth, "fetch_profile", who)


ADA = Profile("g-1", "ada@example.com", True, "Ada Lovelace", "https://img/ada.png")


def test_signed_out_visitors_see_how_to_sign_in(signed_out: TestClient) -> None:
    me = signed_out.get("/api/me").json()
    assert me["auth_enabled"] is True and me["user"] is None
    assert [p["id"] for p in me["providers"]] == ["google", "github"]
    assert signed_out.get("/api/databases").status_code == 401
    assert signed_out.post("/api/ask", json={"question": "q"}).status_code == 401
    assert signed_out.get("/api/health").status_code == 200


def test_login_redirects_to_the_provider(signed_out: TestClient) -> None:
    response = signed_out.get("/auth/google/login", follow_redirects=False)
    assert response.status_code in (302, 303, 307)
    target = urlparse(response.headers["location"])
    query = parse_qs(target.query)
    assert target.netloc == "accounts.google.com"
    assert query["client_id"] == ["google-id"]
    assert query["redirect_uri"] == ["http://testserver/auth/google/callback"]
    assert "state" in query  # protects the callback against forged sign-ins
    assert signed_out.get("/auth/twitter/login", follow_redirects=False).status_code == 404


def test_callback_signs_in_and_logout_signs_out(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_provider(monkeypatch, signed_out, ADA)
    response = signed_out.get("/auth/google/callback?code=c&state=s", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/"
    cookie = response.headers["set-cookie"]
    assert "querymind_session=" in cookie and "httponly" in cookie.lower()
    assert "samesite=lax" in cookie.lower()

    me = signed_out.get("/api/me").json()
    assert me["user"]["email"] == "ada@example.com" and me["user"]["name"] == "Ada Lovelace"
    assert signed_out.get("/api/databases").status_code == 200

    assert signed_out.post("/auth/logout").status_code == 204
    assert signed_out.get("/api/me").json()["user"] is None
    assert signed_out.get("/api/databases").status_code == 401


def test_failed_sign_in_returns_home_with_a_flag_and_logs_why(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    oauth_client = signed_out.app.state.oauth.create_client("google")

    async def refused(request: Any) -> dict[str, str]:
        raise OAuthError(error="incorrect_client_credentials", description="Wrong client.")

    monkeypatch.setattr(oauth_client, "authorize_access_token", refused)
    with caplog.at_level("WARNING", logger="querymind.auth"):
        response = signed_out.get("/auth/google/callback?code=c&state=s", follow_redirects=False)
    assert response.headers["location"] == "/?signin=failed"
    assert signed_out.get("/api/me").json()["user"] is None
    # Why it failed is in the server log (no code, token or secret), so it can be fixed.
    [record] = [r for r in caplog.records if r.name == "querymind.auth"]
    assert "google" in record.getMessage() and "incorrect_client_credentials" in record.getMessage()
    assert "code=c" not in record.getMessage()


def test_without_sign_in_everything_belongs_to_the_local_user(
    tmp_path: Path, shop_db: Path
) -> None:
    client = make_app(tmp_path, shop_db, auth_on=False)
    me = client.get("/api/me").json()
    assert me == {
        "auth_enabled": False,
        "user": {"id": "local", "email": None, "name": "Local user", "avatar_url": None},
        "providers": [],
        "demo": None,
    }
    assert client.get("/api/databases").status_code == 200
    assert client.get("/auth/google/login", follow_redirects=False).status_code == 404


class FakeResponse:
    def __init__(self, data: Any) -> None:
        self.data = data

    def json(self) -> Any:
        return self.data


class FakeGitHub:
    def __init__(self, emails: Any) -> None:
        self.emails = emails

    async def get(self, path: str, token: Any) -> FakeResponse:
        if path == "user":
            return FakeResponse({"id": 42, "login": "ada", "name": None, "avatar_url": "a.png"})
        return FakeResponse(self.emails)


@pytest.mark.parametrize(
    ("emails", "email", "verified"),
    [
        (
            [
                {"email": "old@example.com", "primary": False, "verified": True},
                {"email": "ada@example.com", "primary": True, "verified": True},
            ],
            "ada@example.com",
            True,
        ),
        (
            [{"email": "ada@example.com", "primary": True, "verified": False}],
            "ada@example.com",
            False,
        ),
        ({"message": "Not available"}, None, False),
    ],
)
def test_github_profile_uses_the_primary_verified_email(
    emails: Any, email: str | None, verified: bool
) -> None:
    import asyncio

    profile = asyncio.run(fetch_profile("github", FakeGitHub(emails), {"access_token": "t"}))
    assert (profile.subject, profile.name, profile.email, profile.email_verified) == (
        "42",
        "ada",
        email,
        verified,
    )


# --- privacy between accounts -------------------------------------------------------------


def signed_in_as(app: Any, monkeypatch: pytest.MonkeyPatch, profile: Profile) -> TestClient:
    """A separate browser (its own cookies) signed in as `profile`."""
    client = TestClient(app)

    async def token(request: Any) -> dict[str, str]:
        return {"access_token": "t"}

    async def who(provider: str, oauth: Any, token: Any) -> Profile:
        return profile

    monkeypatch.setattr(app.state.oauth.create_client("google"), "authorize_access_token", token)
    monkeypatch.setattr(auth, "fetch_profile", who)
    client.get("/auth/google/callback?code=c&state=s", follow_redirects=False)
    return client


ALAN = Profile("g-2", "alan@example.com", True, "Alan Turing", None)
CHAT = {"database": "shop", "title": "How many customers?", "turns": [{"question": "q"}]}
COUNT_SQL = "SELECT COUNT(*) FROM customers"


def test_accounts_never_see_each_others_data(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    alan = signed_in_as(signed_out.app, monkeypatch, ALAN)

    assert ada.put("/api/chats/c1", json=CHAT).status_code == 204
    saved = ada.post(
        "/api/feedback", json={"question": "How many?", "sql": COUNT_SQL, "rating": "up"}
    ).json()

    assert [c["id"] for c in ada.get("/api/chats").json()] == ["c1"]
    assert ada.get("/api/chats/c1").json()["turns"] == [{"question": "q"}]
    assert [q["question"] for q in ada.get("/api/verified").json()] == ["How many?"]

    assert alan.get("/api/chats").json() == []
    assert alan.get("/api/chats/c1").status_code == 404
    assert alan.put("/api/chats/c1", json=CHAT).status_code == 403  # Ada's chat id
    assert alan.delete("/api/chats/c1").status_code == 404
    assert alan.patch("/api/chats/c1", json={"pinned": True}).status_code == 404
    assert alan.get("/api/verified").json() == []
    assert alan.delete(f"/api/verified/{saved['verified_id']}").status_code == 404
    assert [q["id"] for q in ada.get("/api/verified").json()] == [saved["verified_id"]]


def test_chats_can_be_renamed_and_pinned(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    ada.put("/api/chats/c1", json=CHAT)
    assert ada.patch("/api/chats/c1", json={"title": "Customer count"}).status_code == 204
    assert ada.patch("/api/chats/c1", json={"pinned": True}).status_code == 204
    [chat] = ada.get("/api/chats").json()
    assert (chat["title"], chat["pinned"]) == ("Customer count", True)
    assert ada.patch("/api/chats/c1", json={"title": ""}).status_code == 422
    assert ada.patch("/api/chats/c1", json={"title": "x" * 301}).status_code == 422
    assert ada.patch("/api/chats/missing", json={"pinned": True}).status_code == 404


def test_deleting_an_account_removes_its_data_and_signs_out(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    ada.put("/api/chats/c1", json=CHAT)
    ada.post("/api/feedback", json={"question": "q", "sql": "SELECT 1", "rating": "down"})
    store = signed_out.app.state.service.store
    user_id = ada.get("/api/me").json()["user"]["id"]

    assert ada.delete("/api/account").status_code == 204
    assert ada.get("/api/me").json()["user"] is None
    assert store.get_user(user_id) is None
    assert store.list_chats(user_id) == [] and store.count_feedback(user_id) == 0


def test_local_user_has_no_account_to_delete(tmp_path: Path, shop_db: Path) -> None:
    client = make_app(tmp_path, shop_db, auth_on=False)
    assert client.delete("/api/account").status_code == 400


def test_chat_payloads_are_checked(signed_out: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    assert ada.put("/api/chats/c1", json={"title": "no database"}).status_code == 422
    huge = {**CHAT, "turns": [{"rows": ["x" * 1000] * 2500}]}
    assert ada.put("/api/chats/c1", json=huge).status_code == 413


# --- free demo allowance ------------------------------------------------------------------


def test_demo_questions_are_counted_and_limited(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make_app(tmp_path, shop_db, extra={"QUERYMIND_DEMO_DAILY_LIMIT": "2"}).app
    ada = signed_in_as(app, monkeypatch, ADA)
    assert ada.get("/api/me").json()["demo"] == {"limit": 2, "remaining": 2}

    first = ada.post("/api/ask", json={"question": "How many?"}).json()
    assert first["demo_remaining"] == 1
    assert ada.post("/api/ask", json={"question": "How many?"}).json()["demo_remaining"] == 0
    blocked = ada.post("/api/ask", json={"question": "How many?"})
    assert blocked.status_code == 429 and "own API key" in blocked.json()["detail"]
    assert ada.get("/api/me").json()["demo"] == {"limit": 2, "remaining": 0}

    # With their own key the demo allowance does not apply.
    app.state.service.user_models.get = lambda spec, key: LLM(RecordingModel(responses=["x"]))
    headers = {"X-QueryMind-Key": "k", "X-QueryMind-Model": "openai:m"}
    own = ada.post("/api/ask", json={"question": "How many?"}, headers=headers)
    assert own.status_code == 200 and own.json()["demo_remaining"] is None


def test_self_hosting_has_no_demo_limit(tmp_path: Path, shop_db: Path) -> None:
    client = make_app(tmp_path, shop_db, auth_on=False)
    assert client.get("/api/me").json().get("demo") is None
    body = client.post("/api/ask", json={"question": "How many?"}).json()
    assert body["demo_remaining"] is None


def test_the_privacy_page_is_public_and_names_the_contact(tmp_path: Path, shop_db: Path) -> None:
    client = make_app(tmp_path, shop_db, extra={"QUERYMIND_CONTACT_EMAIL": "privacy@example.com"})
    page = client.get("/privacy")  # signed out
    assert page.status_code == 200 and page.headers["content-type"].startswith("text/html")
    text = page.text
    assert "privacy@example.com" in text
    assert "never stored" in text and "Delete account" in text
    assert "Google" in text and "GitHub" in text  # how sign-in works

    (tmp_path / "other").mkdir()
    without = make_app(tmp_path / "other", shop_db, auth_on=False).get("/privacy").text
    assert "@" not in without.split("<body", 1)[1]  # no address set: none shown


def test_a_shared_chat_can_be_read_by_other_accounts_until_sharing_stops(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    alan = signed_in_as(signed_out.app, monkeypatch, ALAN)
    assert ada.put("/api/chats/c1", json=CHAT).status_code == 204

    assert alan.post("/api/chats/c1/share").status_code == 404  # not Alan's chat
    shared = ada.post("/api/chats/c1/share").json()
    token = shared["token"]
    assert shared["url"] == f"/shared/{token}"
    assert ada.post("/api/chats/c1/share").json()["token"] == token
    assert ada.get("/api/chats").json()[0]["shared"] is True

    seen = alan.get(f"/api/shared/{token}")
    assert seen.status_code == 200
    body = seen.json()
    assert set(body) == {"title", "database", "turns", "updated_at"}  # nothing about Ada
    assert (body["title"], body["database"], body["turns"]) == (
        "How many customers?",
        "shop",
        [{"question": "q"}],
    )
    assert TestClient(signed_out.app).get(f"/api/shared/{token}").status_code == 401

    assert alan.delete("/api/chats/c1/share").status_code == 404
    assert ada.delete("/api/chats/c1/share").status_code == 204
    assert alan.get(f"/api/shared/{token}").status_code == 404
    assert alan.get("/api/shared/nope").status_code == 404


def test_sign_in_returns_to_a_shared_chat_and_nowhere_else(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_provider(monkeypatch, signed_out, ADA)
    path = "/shared/" + "a" * 32
    for wanted, landed in [
        (path, path),
        ("https://evil.example/shared/x", "/"),
        ("//evil.example", "/"),
        ("/settings", "/"),
        ("/shared/../api/account", "/"),
    ]:
        browser = TestClient(signed_out.app)
        browser.get("/auth/google/login", params={"next": wanted}, follow_redirects=False)
        response = browser.get("/auth/google/callback?code=c&state=s", follow_redirects=False)
        assert response.headers["location"] == landed, wanted


def test_an_account_shows_its_details_and_usage(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    account = ada.get("/api/account").json()
    assert account["sign_in_with"] == ["Google"]
    assert account["created_at"]
    assert account["databases"] == {"used": 0, "max": 10}
    assert account["storage"] == {"used_mb": 0.0, "max_mb": 200}
    assert account["demo"]["remaining"] == account["demo"]["limit"]
    assert signed_out.get("/api/account").status_code == 401


def test_all_chats_can_be_exported_and_cleared(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    alan = signed_in_as(signed_out.app, monkeypatch, ALAN)
    ada.put("/api/chats/c1", json=CHAT)
    ada.put("/api/chats/c2", json={**CHAT, "title": "Orders?"})
    alan.put("/api/chats/c3", json=CHAT)

    exported = ada.get("/api/chats/export").json()
    assert sorted(c["id"] for c in exported) == ["c1", "c2"]
    assert all(c["turns"] == [{"question": "q"}] for c in exported)

    assert ada.delete("/api/chats").json() == {"deleted": 2}
    assert ada.get("/api/chats").json() == []
    assert [c["id"] for c in alan.get("/api/chats").json()] == ["c3"]  # only Ada's


def test_saved_choices_are_private_to_each_account(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch, shop_db: Path
) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(
        '[[glossary]]\nterm = "gross revenue"\ndefinition = "Before discounts."\n'
        '[[glossary]]\nterm = "net revenue"\ndefinition = "After discounts."\n'
        '[[glossary]]\nterm = "revenue"\ndefinition = "Either."\n'
        'options = ["gross revenue", "net revenue"]\n'
    )
    ada = signed_in_as(signed_out.app, monkeypatch, ADA)
    alan = signed_in_as(signed_out.app, monkeypatch, ALAN)
    body = {"database": "shop", "term": "revenue", "choice": "net revenue"}
    saved = ada.post("/api/choices", json=body).json()
    assert alan.get("/api/choices").json() == []
    assert alan.delete(f"/api/choices/{saved['id']}").status_code == 404
    assert [c["id"] for c in ada.get("/api/choices").json()] == [saved["id"]]
