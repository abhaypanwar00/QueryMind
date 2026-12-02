"""What the routes work with: the agent, the databases and the app database, in one object.

Shared databases are fixed when the server starts and are addressed by name; uploaded and
connected ones by their id, and only for the person who added them. A request can never make the
server open an arbitrary file.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NamedTuple

from fastapi import HTTPException

from querymind.agent import AgentPipeline
from querymind.api.deps import OwnKey
from querymind.config import ConfigError, Settings
from querymind.connections import ConnectedDatabases, is_connection_id
from querymind.databases import UploadedDatabases
from querymind.engines import Database, SQLiteDatabase
from querymind.filestore import build_file_store
from querymind.llm import UserModels
from querymind.store import LOCAL_USER_ID, AppStore
from querymind.verified import VerifiedStore


class Target(NamedTuple):
    key: str  # what requests call it: a shared database's name, or an added one's id
    database: Database  # where queries run
    private: bool  # added by this person (uploaded or connected), not shared


@dataclass
class Service:
    settings: Settings
    agent: AgentPipeline
    databases: dict[str, Path]  # shared databases: name -> SQLite file
    verified: VerifiedStore  # stored in the app database
    store: AppStore  # accounts, chats, uploaded and connected databases, feedback, demo usage
    user_models: UserModels | None = None  # models on people's own keys; created when missing
    uploads: UploadedDatabases | None = None  # created from the settings when missing
    connections: ConnectedDatabases | None = None  # likewise

    def start(self) -> None:
        """Create the parts that were not passed in (the server calls this once, when it starts):
        models for people's own keys, and the stores for uploaded and connected databases."""
        settings = self.settings
        if self.user_models is None:
            self.user_models = UserModels(settings)
        if self.uploads is None:
            self.uploads = UploadedDatabases(
                self.store,
                build_file_store(settings),
                settings.data_dir / "uploads",
                max_databases=settings.max_databases,
                max_storage_bytes=settings.max_storage_mb * 1024 * 1024,
            )
        if self.connections is None:
            self.connections = ConnectedDatabases(
                self.store, settings, settings.data_dir / "connections"
            )

    def close(self) -> None:
        if self.connections is not None:
            self.connections.close()
        self.store.close()

    def database(self, name: str | None, user_id: str = LOCAL_USER_ID) -> Target:
        """A shared database by name, or one of `user_id`'s uploads by id (404 otherwise)."""
        if name is None:
            if not self.databases:
                raise HTTPException(503, "No databases are configured.")
            name = next(iter(self.databases))
        if name in self.databases:
            return Target(name, SQLiteDatabase(self.databases[name]), private=False)
        if is_connection_id(name) and self.connections is not None:
            live = self.connections.database(user_id, name)
            if live is not None:
                return Target(name, live, private=True)
        elif self.uploads is not None:
            path = self.uploads.path(user_id, name)
            if path is not None:
                return Target(name, SQLiteDatabase(path), private=True)
        raise HTTPException(404, f"Unknown database {name!r}.")

    def added(self, database_id: str) -> Any:
        """Where a database someone added is kept: their connections or their uploads (both have
        `get`, `rename`, `set_docs` and `delete`)."""
        return self.connections if is_connection_id(database_id) else self.uploads

    def own_llm(self, own: OwnKey | None) -> Any | None:
        """The person's own model, or None when they sent no key. The agent takes None to mean
        its own configured steps on the site's model."""
        if own is None:
            return None
        assert self.user_models is not None
        return self.user_models.get(own.spec, own.key)

    def llm_for(self, own: OwnKey | None) -> Any:
        """The model to call directly: the person's own when they sent a key, else the site's."""
        return self.own_llm(own) or self.agent.llm

    def require_key(self, private: bool, own: OwnKey | None) -> None:
        """The free demo covers the shared databases; databases you add need your own key."""
        if private and own is None and self.settings.auth:
            raise HTTPException(
                403, "Add your own API key in Settings to ask about databases you added."
            )

    def demo_allowance(self, user: dict[str, Any]) -> dict[str, int]:
        """Free questions on the site's key: today's limit and how many are left."""
        limit = self.settings.demo_daily_limit
        remaining = self.store.demo_remaining(user["id"], datetime.now(UTC).date(), limit)
        return {"limit": limit, "remaining": remaining}


def database_names(paths: Sequence[Path]) -> dict[str, Path]:
    """Name each database after its file (retail.sqlite -> retail)."""
    names: dict[str, Path] = {}
    for path in paths:
        if not path.is_file():
            raise ConfigError(f"Database not found: {path}")
        if path.stem in names:
            raise ConfigError(f"Two databases are named {path.stem!r}; rename one file.")
        names[path.stem] = path
    return names


def build_service(settings: Settings, db_paths: Sequence[Path]) -> Service:
    """The full agent (clarify, explain, verified queries, drift detection) with fallback."""
    from querymind.agent import build_system
    from querymind.drift import SchemaRegistry
    from querymind.llm import get_llm

    index_dir = settings.cache_dir / "index" if settings.cache_dir else None
    state = settings.cache_dir / "schema_state.json" if settings.cache_dir else None
    store = AppStore(settings.app_db_url)
    store.import_legacy(settings.data_dir)
    verified = VerifiedStore(store)
    agent = build_system(
        "agent",
        # A hosted server keeps no model replies: they quote people's data, and the cache would
        # outlive deleting it. Self-hosting keeps them, to save the owner's quota.
        get_llm(settings, cache=not settings.auth),
        index_dir,
        clarify=True,
        explain=True,
        verified=verified,
        registry=SchemaRegistry(state) if state else None,
    )
    return Service(settings, agent, database_names(db_paths), verified, store)
