"""Sign-in with Google and GitHub, and who is asking.

Sign-in uses OAuth 2.0: QueryMind sends the browser to Google or GitHub, the person signs in there,
and QueryMind receives a one-time code it exchanges for their verified email and name. QueryMind
never sees a password. The signed-in user's id is kept in a signed session cookie that page scripts
cannot read.

With QUERYMIND_AUTH off (the default when self-hosting) every request belongs to the built-in local
user and nobody signs in.
"""

from __future__ import annotations

import logging
import re
import secrets
from dataclasses import dataclass
from typing import Any

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from starlette.middleware.sessions import SessionMiddleware

from querymind.config import Settings
from querymind.ratelimit import check, visitor
from querymind.store import LOCAL_USER_ID, AppStore

SESSION_COOKIE = "querymind_session"
SESSION_MAX_AGE = 30 * 24 * 3600

# Fixed endpoints, so nothing is fetched from the providers at start-up.
PROVIDER_CONFIG: dict[str, dict[str, Any]] = {
    "google": {
        "authorize_url": "https://accounts.google.com/o/oauth2/v2/auth",
        "access_token_url": "https://oauth2.googleapis.com/token",
        "api_base_url": "https://www.googleapis.com/",
        "client_kwargs": {"scope": "email profile"},
    },
    "github": {
        "authorize_url": "https://github.com/login/oauth/authorize",
        "access_token_url": "https://github.com/login/oauth/access_token",
        "api_base_url": "https://api.github.com/",
        "client_kwargs": {"scope": "read:user user:email"},
    },
}
logger = logging.getLogger(__name__)

PROVIDER_LABELS = {"google": "Google", "github": "GitHub"}
# Where sign-in may return to: a shared chat's page (so a link opened while signed out still works).
SHARED_PATH = re.compile(r"/shared/[A-Za-z0-9_-]{16,64}")


@dataclass(frozen=True)
class Profile:
    subject: str  # the provider's stable id for the person
    email: str | None
    email_verified: bool
    name: str | None
    avatar_url: str | None


async def fetch_profile(provider: str, client: Any, token: dict[str, Any]) -> Profile:
    """Who signed in, from the provider's user-info API."""
    if provider == "google":
        data = (await client.get("oauth2/v3/userinfo", token=token)).json()
        return Profile(
            subject=str(data["sub"]),
            email=data.get("email"),
            email_verified=bool(data.get("email_verified")),
            name=data.get("name"),
            avatar_url=data.get("picture"),
        )
    user = (await client.get("user", token=token)).json()
    emails = (await client.get("user/emails", token=token)).json()
    # A GitHub profile's public email is optional and unverified; use the primary verified one.
    primary = (
        next((e for e in emails if e.get("primary")), None) if isinstance(emails, list) else None
    )
    return Profile(
        subject=str(user["id"]),
        email=primary.get("email") if primary else None,
        email_verified=bool(primary and primary.get("verified")),
        name=user.get("name") or user.get("login"),
        avatar_url=user.get("avatar_url"),
    )


def current_user(request: Request) -> dict[str, Any]:
    """The signed-in user (or the local user when sign-in is off). 401 when nobody is signed in."""
    service = request.app.state.service
    store: AppStore = service.store
    if not service.settings.auth:
        user = store.get_user(LOCAL_USER_ID)
    else:
        user_id = request.session.get("user_id")
        user = store.get_user(user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "Please sign in.")
    return user


def optional_user(request: Request) -> dict[str, Any] | None:
    try:
        return current_user(request)
    except HTTPException:
        return None


def _base_url(settings: Settings, request: Request) -> str:
    return settings.public_url or str(request.base_url).rstrip("/")


def install_auth(app: FastAPI, settings: Settings) -> None:
    """Add the session cookie and, when sign-in is on, the sign-in routes."""
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret or secrets.token_urlsafe(48),
        session_cookie=SESSION_COOKIE,
        max_age=SESSION_MAX_AGE,
        same_site="lax",
        https_only=bool(settings.public_url and settings.public_url.startswith("https://")),
    )
    oauth = OAuth()
    for provider, (client_id, client_secret) in settings.oauth.items():
        oauth.register(
            name=provider,
            client_id=client_id,
            client_secret=client_secret,
            **PROVIDER_CONFIG[provider],
        )
    app.state.oauth = oauth

    def client_for(provider: str) -> Any:
        client = oauth.create_client(provider) if settings.auth else None
        if client is None:
            raise HTTPException(404, f"Sign-in with {provider!r} is not available.")
        return client

    @app.get("/auth/{provider}/login", include_in_schema=False)
    async def login(provider: str, request: Request) -> Any:
        client = client_for(provider)
        back = request.query_params.get("next", "")
        if SHARED_PATH.fullmatch(back):  # only back to a shared chat, never to another site
            request.session["next"] = back
        check(
            app.state.limits.sign_in if app.state.limits else None,
            visitor(request),
            "sign-in attempts",
        )
        callback = f"{_base_url(settings, request)}/auth/{provider}/callback"
        return await client.authorize_redirect(request, callback)

    @app.get("/auth/{provider}/callback", include_in_schema=False)
    async def callback(provider: str, request: Request) -> RedirectResponse:
        client = client_for(provider)
        try:
            token = await client.authorize_access_token(request)
            profile = await fetch_profile(provider, client, token)
        except (OAuthError, KeyError, ValueError) as exc:
            # Why, for whoever runs the site (the provider's error code, never a code or a secret).
            logger.warning("Sign-in with %s failed: %s: %s", provider, type(exc).__name__, exc)
            return RedirectResponse("/?signin=failed", status_code=303)
        store: AppStore = request.app.state.service.store
        user = await run_in_threadpool(
            store.sign_in,
            provider,
            profile.subject,
            email=profile.email,
            email_verified=profile.email_verified,
            name=profile.name,
            avatar_url=profile.avatar_url,
        )
        back = request.session.get("next", "")
        request.session.clear()  # a fresh session for the new sign-in
        request.session["user_id"] = user["id"]
        return RedirectResponse(back if SHARED_PATH.fullmatch(back) else "/", status_code=303)

    @app.post("/auth/logout", status_code=204, include_in_schema=False)
    def logout(request: Request) -> None:
        request.session.clear()
