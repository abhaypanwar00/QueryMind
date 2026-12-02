"""The signed-in account: its details and use of the limits, and deleting it."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request

from querymind.api.deps import User
from querymind.api.service import Service
from querymind.auth import PROVIDER_LABELS
from querymind.store import LOCAL_USER_ID


def router(service: Service) -> APIRouter:
    routes = APIRouter()
    store = service.store

    @routes.get("/api/account")
    def account(user: User) -> dict[str, Any]:
        """The signed-in account: how it signs in, since when, and its use of the limits."""
        if user["id"] == LOCAL_USER_ID:
            raise HTTPException(400, "Without sign-in there is no account.")
        settings = service.settings
        details = store.account_details(user["id"])
        uploaded, used_bytes = store.database_usage(user["id"])
        created = details["created_at"]
        return {
            "created_at": created.isoformat() if created else None,
            "sign_in_with": [PROVIDER_LABELS.get(p, p) for p in details["sign_in_with"]],
            "databases": {
                "used": uploaded + store.count_connections(user["id"]),
                "max": settings.max_databases,
            },
            "storage": {
                "used_mb": round(used_bytes / (1024 * 1024), 1),
                "max_mb": settings.max_storage_mb,
            },
            "demo": service.demo_allowance(user),
        }

    @routes.delete("/api/account", status_code=204)
    def delete_account(request: Request, user: User) -> None:
        """Delete the signed-in account and everything it owns, then sign out."""
        if user["id"] == LOCAL_USER_ID:
            raise HTTPException(400, "Without sign-in there is no account to delete.")
        assert service.uploads is not None and service.connections is not None
        removed = [
            *service.uploads.delete_all(user["id"]),
            *service.connections.delete_all(user["id"]),
        ]
        for gone in removed:
            service.agent.forget(gone)
        store.delete_user(user["id"])
        request.session.clear()

    return routes
