"""Live databases people connect: saved with an encrypted password, reached through the guard.

Each connection is recorded in the app database (owner, engine, host, user, encrypted password,
notes). One `LiveDatabase` per connection is kept while the server runs and closed when the
connection changes or is deleted. Every new network connection first passes the network guard
(`querymind.netguard`), and is then made to the address that was checked.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from querymind.config import Settings
from querymind.credentials import Credentials, load_credentials
from querymind.databases import MAX_NAME, DatabaseLimitError, write_notes
from querymind.live import DEFAULT_PORTS, ConnectionInfo, LiveDatabase
from querymind.netguard import Resolver, _resolve, check_host
from querymind.store import AppStore

Factory = Callable[..., Any]  # builds a LiveDatabase (tests pass a fake)

ID_PREFIX = "cn-"  # every connected database's id starts with this


def is_connection_id(database_id: str) -> bool:
    """Whether `database_id` names a connected database (not an upload or a shared one)."""
    return database_id.startswith(ID_PREFIX)


@dataclass(frozen=True)
class Removed:
    """What is left of a deleted connection: its key, for forgetting cached state."""

    key: str


def connection_key(connection_id: str) -> str:
    return f"connection:{connection_id}"


class ConnectedDatabases:
    def __init__(
        self,
        store: AppStore,
        settings: Settings,
        work_dir: Path,
        *,
        factory: Factory = LiveDatabase,
        resolve: Resolver = _resolve,
        credentials: Credentials | None = None,
    ) -> None:
        self.store = store
        self.settings = settings
        self.work_dir = work_dir
        self.factory = factory
        self.resolve = resolve
        self._credentials = credentials
        self._live: dict[str, Any] = {}
        self._lock = threading.Lock()

    @property
    def credentials(self) -> Credentials:
        if self._credentials is None:  # created on first use: most servers never connect
            self._credentials = load_credentials(self.settings)
        return self._credentials

    # --- building live databases --------------------------------------------------------------

    def _guard(self, info: ConnectionInfo) -> Callable[[], dict[str, Any]]:
        def before_connect() -> dict[str, Any]:
            address = check_host(
                info.host,
                info.port,
                allow_private=self.settings.allow_private_databases,
                resolve=self.resolve,
            )
            # Always the checked address: a driver given the name would look it up again, and a
            # rebinding DNS server could then answer with an address that was never checked.
            # TLS still checks the certificate against the host name (`live.connect_args`).
            if info.dialect == "postgres":
                return {"hostaddr": address}
            return {"host": address}

        return before_connect

    def _build(self, info: ConnectionInfo, key: str, label: str, docs_path: Path) -> Any:
        return self.factory(
            info, key=key, label=label, docs_path=docs_path, before_connect=self._guard(info)
        )

    def _docs_path(self, user_id: str, connection_id: str) -> Path:
        return self.work_dir / user_id / f"{connection_id}.docs.toml"

    def _info(self, record: dict[str, Any], password: str | None = None) -> ConnectionInfo:
        options = record["options"]
        if password is None:
            password = self.credentials.decrypt(record["password"]) if record["password"] else ""
        return ConnectionInfo(
            dialect=record["dialect"],
            host=record["host"],
            port=record["port"],
            database=record["database"],
            username=record["username"],
            password=password,
            schema=options.get("schema", ""),
            ssl=options.get("ssl", "require"),
        )

    # --- reading --------------------------------------------------------------------------------

    def list(self, user_id: str) -> list[dict[str, Any]]:
        return self.store.list_connections(user_id)

    def get(self, user_id: str, connection_id: str) -> dict[str, Any] | None:
        return self.store.get_connection(user_id, connection_id)

    def database(self, user_id: str, connection_id: str) -> Any | None:
        """The live database for a saved connection, with its notes written beside it."""
        record = self.get(user_id, connection_id)
        if record is None:
            return None
        docs_path = self._docs_path(user_id, connection_id)
        docs_path.parent.mkdir(parents=True, exist_ok=True)
        write_notes(docs_path, record["docs"])
        with self._lock:
            live = self._live.get(connection_id)
            if live is None:
                live = self._build(
                    self._info(record), connection_key(connection_id), record["name"], docs_path
                )
                self._live[connection_id] = live
        return live

    # --- checking and saving ----------------------------------------------------------------

    def check(self, info: ConnectionInfo) -> dict[str, Any]:
        """Connect with `info` and report what was found. Raises SQLExecutionError."""
        check_host(
            info.host,
            info.port,
            allow_private=self.settings.allow_private_databases,
            resolve=self.resolve,
        )
        probe = self._build(info, "check", "check", self.work_dir / "check.docs.toml")
        try:
            return probe.check()
        finally:
            probe.dispose()

    def check_saved(
        self, user_id: str, connection_id: str, info: ConnectionInfo
    ) -> dict[str, Any] | None:
        """Check changed details of a saved connection; an empty password means the saved one."""
        record = self.get(user_id, connection_id)
        if record is None:
            return None
        if not info.password:
            info = replace(info, password=self._info(record).password)
        return self.check(info)

    def create(self, user_id: str, name: str, info: ConnectionInfo) -> tuple[dict[str, Any], dict]:
        """Check the connection, then save it. Returns the record and the check's report."""
        count, _ = self.store.database_usage(user_id)
        if count + self.store.count_connections(user_id) >= self.settings.max_databases:
            raise DatabaseLimitError(
                f"You can keep at most {self.settings.max_databases} databases. Delete one to "
                "add another."
            )
        report = self.check(info)
        title = " ".join(name.split())[:MAX_NAME] or info.database
        record = self.store.add_connection(
            user_id,
            id=f"{ID_PREFIX}{uuid.uuid4().hex[:20]}",
            name=title,
            dialect=info.dialect,
            host=info.host,
            port=info.port,
            database=info.database,
            username=info.username,
            password=self.credentials.encrypt(info.password) if info.password else "",
            options={"schema": info.schema, "ssl": info.ssl, "tables": report["tables"]},
        )
        return record, report

    def update(
        self, user_id: str, connection_id: str, info: ConnectionInfo, *, keep_password: bool
    ) -> tuple[dict[str, Any], dict] | None:
        """Check new details and save them; with `keep_password` the saved password is reused."""
        record = self.get(user_id, connection_id)
        if record is None:
            return None
        if keep_password:
            info = replace(info, password=self._info(record).password)
        report = self.check(info)
        self.store.update_connection(
            user_id,
            connection_id,
            dialect=info.dialect,
            host=info.host,
            port=info.port,
            database=info.database,
            username=info.username,
            password=self.credentials.encrypt(info.password) if info.password else "",
            options={"schema": info.schema, "ssl": info.ssl, "tables": report["tables"]},
        )
        self._close(connection_id)
        updated = self.get(user_id, connection_id)
        assert updated is not None
        return updated, report

    def rename(self, user_id: str, connection_id: str, name: str) -> bool:
        title = " ".join(name.split())[:MAX_NAME]
        if not title:
            raise ValueError("A database needs a name.")
        return self.store.update_connection(user_id, connection_id, name=title)

    def set_docs(self, user_id: str, connection_id: str, docs: str | None) -> bool:
        if not self.store.update_connection(user_id, connection_id, docs=docs):
            return False
        path = self._docs_path(user_id, connection_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        write_notes(path, docs)
        return True

    def refresh(self, user_id: str, connection_id: str) -> bool:
        live = self.database(user_id, connection_id)
        if live is None:
            return False
        live.refresh()
        return True

    @staticmethod
    def removed(connection_id: str) -> Removed:
        """A stand-in with the connection's key, for dropping cached state about it."""
        return Removed(connection_key(connection_id))

    def delete(self, user_id: str, connection_id: str) -> Removed | None:
        if self.store.delete_connection(user_id, connection_id) is None:
            return None
        self._close(connection_id)
        self._docs_path(user_id, connection_id).unlink(missing_ok=True)
        return Removed(connection_key(connection_id))

    def delete_all(self, user_id: str) -> list[Removed]:
        removed = [self.delete(user_id, record["id"]) for record in self.list(user_id)]
        return [r for r in removed if r is not None]

    def _close(self, connection_id: str) -> None:
        with self._lock:
            live = self._live.pop(connection_id, None)
        if live is not None:
            live.dispose()

    def close(self) -> None:
        """Close every pooled connection (on server shutdown)."""
        with self._lock:
            live, self._live = list(self._live.values()), {}
        for database in live:
            database.dispose()


def info_from(
    engine: str,
    host: str,
    port: int | None,
    database: str,
    username: str,
    password: str,
    schema: str = "",
    ssl: str = "require",
) -> ConnectionInfo:
    """Connection details from a form; raises ValueError for impossible values."""
    return ConnectionInfo(
        dialect=engine,
        host=host.strip(),
        port=port or DEFAULT_PORTS.get(engine, 0),
        database=database.strip(),
        username=username.strip(),
        password=password,
        schema=(schema.strip() or "public") if engine == "postgres" else "",
        ssl=ssl,
    )
