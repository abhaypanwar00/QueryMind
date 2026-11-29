from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.integrations.starlette_client import OAuthError
from fastapi.testclient import TestClient

from fakes import HashEmbedding, RecordingModel
from querymind import auth
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import FeedbackLog, Service, create_app, database_names
from querymind.auth import Profile, fetch_profile
from querymind.config import load_settings
from querymind.llm import LLM
from querymind.verified import VerifiedStore

SECRET = "s" * 48


def make_app(tmp_path: Path, shop_db: Path, auth_on: bool = True) -> TestClient:
    environ = {"QUERYMIND_DATA_DIR": str(tmp_path), "GOOGLE_API_KEY": "test"}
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
    verified = VerifiedStore(tmp_path / "verified.sqlite", embed=lambda t: embed(t))
    agent = AgentPipeline(
        LLM(RecordingModel(responses=["x"])), AgentConfig(use_retrieval=False, use_llm_critic=False)
    )
    service = Service(
        settings, agent, database_names([shop_db]), verified, FeedbackLog(tmp_path / "f.sqlite")
    )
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


def test_failed_sign_in_returns_home_with_a_flag(
    signed_out: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    oauth_client = signed_out.app.state.oauth.create_client("google")

    async def refused(request: Any) -> dict[str, str]:
        raise OAuthError(error="access_denied")

    monkeypatch.setattr(oauth_client, "authorize_access_token", refused)
    response = signed_out.get("/auth/google/callback?error=access_denied", follow_redirects=False)
    assert response.headers["location"] == "/?signin=failed"
    assert signed_out.get("/api/me").json()["user"] is None


def test_without_sign_in_everything_belongs_to_the_local_user(
    tmp_path: Path, shop_db: Path
) -> None:
    client = make_app(tmp_path, shop_db, auth_on=False)
    me = client.get("/api/me").json()
    assert me == {
        "auth_enabled": False,
        "user": {"id": "local", "email": None, "name": "Local user", "avatar_url": None},
        "providers": [],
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
