"""The server itself: health, who is signed in, model providers, and the privacy page."""

from __future__ import annotations

from importlib.metadata import version
from typing import Annotated, Any

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import HTMLResponse

from querymind.api.deps import limited, signed_in
from querymind.api.schemas import ModelsRequest
from querymind.api.service import Service
from querymind.auth import PROVIDER_LABELS, optional_user
from querymind.models import DEFAULT_MEMORY, MAX_MEMORY, recommend_for_provider, recommend_memory
from querymind.privacy import render_privacy_page
from querymind.providers import PROVIDERS, KeyCheckError, list_models


def router(service: Service) -> APIRouter:
    routes = APIRouter()

    @routes.get("/api/health")
    def health() -> dict[str, Any]:
        settings = service.settings
        fallback = settings.fallback_model
        memory = recommend_memory(settings.primary_model, settings.plan)
        return {
            "status": "ok",
            "version": version("querymind"),
            "primary_model": str(settings.primary_model),
            "fallback_model": str(fallback) if fallback else None,
            "databases": list(service.databases),
            "connections": {"private_networks": settings.allow_private_databases},
            "uploads": {
                "max_upload_mb": settings.max_upload_mb,
                "max_databases": settings.max_databases,
                "max_storage_mb": settings.max_storage_mb,
            },
            "memory": {
                "recommended": memory.turns,
                "reason": memory.reason,
                "default": DEFAULT_MEMORY,
                "max": MAX_MEMORY,
                "plan": settings.plan,
            },
        }

    @routes.get("/api/me")
    def me(request: Request) -> dict[str, Any]:
        """Whether sign-in is on, who is signed in, and how to sign in."""
        user = optional_user(request)
        settings = service.settings
        providers = [
            {"id": p, "label": PROVIDER_LABELS[p], "login_url": f"/auth/{p}/login"}
            for p in settings.oauth
        ]
        return {
            "auth_enabled": settings.auth,
            "user": user,
            "providers": providers if settings.auth else [],
            "demo": service.demo_allowance(user) if settings.auth and user is not None else None,
        }

    @routes.get("/api/providers", dependencies=[signed_in])
    def providers() -> list[dict[str, Any]]:
        """Providers people can bring a key for, with memory advice for free and paid plans."""

        def advice(provider: str, plan: str) -> dict[str, Any]:
            recommendation = recommend_for_provider(provider, plan)
            return {"turns": recommendation.turns, "reason": recommendation.reason}

        return [
            {
                "id": info.id,
                "label": info.label,
                "key_url": info.key_url,
                "free_tier": info.free_tier,
                "memory": {"free": advice(info.id, "free"), "paid": advice(info.id, "paid")},
            }
            for info in PROVIDERS.values()
        ]

    @routes.post("/api/models", dependencies=[limited("keys", "key checks")])  # needs sign-in
    def models(
        request: ModelsRequest,
        key: Annotated[str | None, Header(alias="X-QueryMind-Key")] = None,
    ) -> dict[str, Any]:
        """Check a key by listing the models it can use (the key is not stored)."""
        if not key:
            raise HTTPException(400, "Send the key in the X-QueryMind-Key header.")
        try:
            found = list_models(request.provider, key)
        except KeyCheckError as exc:
            raise HTTPException(400, str(exc).replace(key, "[your key]")) from exc
        return {"models": found.models, "suggested": found.suggested}

    @routes.get("/privacy", response_class=HTMLResponse, include_in_schema=False)
    def privacy() -> str:
        """What this site stores, sends and deletes (linked from the sign-in screen)."""
        return render_privacy_page(service.settings)

    return routes
