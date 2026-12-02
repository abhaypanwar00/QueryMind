"""Saved chats: list, save, rename, pin, delete, export, and read-only share links."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from querymind.api.deps import User
from querymind.api.schemas import ChatIn, ChatPatch
from querymind.api.service import Service
from querymind.connections import is_connection_id
from querymind.databases import is_upload_id


def router(service: Service) -> APIRouter:
    routes = APIRouter()
    store = service.store

    @routes.get("/api/chats")
    def list_chats(user: User) -> list[dict[str, Any]]:
        return store.list_chats(user["id"])

    @routes.get("/api/chats/export")
    def export_chats(user: User) -> list[dict[str, Any]]:
        """Every chat with its turns, for downloading all of them at once."""
        return store.export_chats(user["id"])

    @routes.delete("/api/chats")
    def delete_all_chats(user: User) -> dict[str, int]:
        """Delete every chat (their share links stop working); databases and account stay."""
        return {"deleted": store.delete_all_chats(user["id"])}

    @routes.get("/api/chats/{chat_id}")
    def get_chat(chat_id: str, user: User) -> dict[str, Any]:
        chat = store.get_chat(user["id"], chat_id)
        if chat is None:
            raise HTTPException(404, "No such chat.")
        return chat

    @routes.put("/api/chats/{chat_id}", status_code=204)
    def save_chat(chat_id: str, chat: ChatIn, user: User) -> None:
        try:
            store.save_chat(user["id"], {"id": chat_id, **chat.model_dump()})
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(413, str(exc)) from exc

    @routes.patch("/api/chats/{chat_id}", status_code=204)
    def update_chat(chat_id: str, change: ChatPatch, user: User) -> None:
        """Rename or pin a chat; it keeps its place in the list."""
        if not store.update_chat(user["id"], chat_id, title=change.title, pinned=change.pinned):
            raise HTTPException(404, "No such chat.")

    @routes.delete("/api/chats/{chat_id}", status_code=204)
    def delete_chat(chat_id: str, user: User) -> None:
        if not store.delete_chat(user["id"], chat_id):
            raise HTTPException(404, "No such chat.")

    @routes.post("/api/chats/{chat_id}/share")
    def share_chat(chat_id: str, user: User) -> dict[str, str]:
        """A read-only link to the chat for anyone signed in (the same link while it is shared)."""
        token = store.share_chat(user["id"], chat_id)
        if token is None:
            raise HTTPException(404, "No such chat.")
        return {"token": token, "url": f"/shared/{token}"}

    @routes.delete("/api/chats/{chat_id}/share", status_code=204)
    def unshare_chat(chat_id: str, user: User) -> None:
        """Stop sharing: the link stops working."""
        if not store.unshare_chat(user["id"], chat_id):
            raise HTTPException(404, "No such chat.")

    @routes.get("/api/shared/{token}")
    def shared_chat(token: str, user: User) -> dict[str, Any]:
        """A chat someone shared: its title, database name, date and turns, read-only. Nothing
        about its owner is included."""
        chat = store.shared_chat(token)
        if chat is None:
            raise HTTPException(
                404, "This link does not work any more: it was never shared, or sharing stopped."
            )
        owner, database = chat["owner_id"], chat["database"]
        added = is_connection_id(database) or is_upload_id(database)
        record = service.added(database).get(owner, database) if added else None
        return {
            "title": chat["title"],
            "database": record["name"] if record else database,
            "turns": chat["turns"],
            "updated_at": chat["updated_at"],
        }

    return routes
