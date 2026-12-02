"""Saved choices: what a person said an ambiguous glossary term means, per database."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from querymind.api.deps import User
from querymind.api.schemas import SavedChoiceIn, SavedChoiceOut
from querymind.api.service import Service
from querymind.choices import MAX_SAVED_CHOICES, check_choice
from querymind.docs import SchemaDocs, load_docs_file


def router(service: Service) -> APIRouter:
    routes = APIRouter()
    store = service.store

    def names(user_id: str) -> dict[str, str]:
        """Every database the person can ask about, by id, with the name they see."""
        found = {name: name for name in service.databases}
        for added in (service.uploads, service.connections):
            if added is not None:
                found |= {r["id"]: r["name"] for r in added.list(user_id)}
        return found

    def docs_of(database: str, user_id: str) -> SchemaDocs | None:
        try:
            return load_docs_file(service.database(database, user_id).database.docs_path)
        except HTTPException:
            return None

    @routes.get("/api/choices")
    def list_choices(
        user: User, database: str | None = Query(default=None)
    ) -> list[SavedChoiceOut]:
        """Saved choices for one database or all, and whether the definitions still offer them."""
        known = names(user["id"])
        docs: dict[str, SchemaDocs | None] = {}
        out = []
        for row in store.list_choices(user["id"], database):
            name = row["database"]
            if name not in docs:
                docs[name] = docs_of(name, user["id"]) if name in known else None
            found = docs[name]
            applies = found is not None and check_choice(found, row["term"], row["choice"])
            out.append(
                SavedChoiceOut(**row, database_name=known.get(name, name), applies=bool(applies))
            )
        return out

    @routes.post("/api/choices", status_code=201)
    def save_choice(body: SavedChoiceIn, user: User) -> SavedChoiceOut:
        """Remember what an ambiguous term means in this database, for this person only."""
        target = service.database(body.database, user["id"])
        docs = load_docs_file(target.database.docs_path)
        checked = check_choice(docs, body.term, body.choice)
        if checked is None:
            raise HTTPException(
                400,
                f"“{body.choice}” is not one of the meanings this database's definitions give "
                f"for “{body.term}”.",
            )
        saved = store.save_choice(
            user["id"], target.key, checked.term, checked.choice, MAX_SAVED_CHOICES
        )
        if saved is None:
            raise HTTPException(
                409, f"You have {MAX_SAVED_CHOICES} saved choices. Forget some to save more."
            )
        row = next(r for r in store.list_choices(user["id"], target.key) if r["id"] == saved)
        name = names(user["id"]).get(target.key, target.key)
        return SavedChoiceOut(**row, database_name=name, applies=True)

    @routes.delete("/api/choices/{choice_id}", status_code=204)
    def forget_choice(choice_id: int, user: User) -> None:
        if not store.forget_choice(user["id"], choice_id):
            raise HTTPException(404, "No such saved choice.")

    return routes
