"""The app database: accounts, chats, uploaded and connected databases, verified queries,
feedback and demo usage.

It is SQLite (`data/app.sqlite`) when self-hosting and Postgres (for example Neon) when hosted; the
SQLAlchemy URL in QUERYMIND_APP_DB decides. Without sign-in every row belongs to one built-in
"local" user, so the same code serves one person or many.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import uuid
from contextlib import closing
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    event,
    false,
    func,
    insert,
    inspect,
    select,
    text,
    update,
)
from sqlalchemy.engine import Engine

LOCAL_USER_ID = "local"
MAX_CHAT_BYTES = 2_000_000  # one saved chat, including its stored result rows
MAX_CHATS = 1000  # saved chats per account

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("email", String(320)),
    Column("name", String(200)),
    Column("avatar_url", String(1000)),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
)

identities = Table(
    "identities",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("provider", String(20), nullable=False),
    Column("subject", String(200), nullable=False),
    Column("email", String(320)),
    Column("email_verified", Boolean, nullable=False, default=False),
    UniqueConstraint("provider", "subject"),
)

chats = Table(
    "chats",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("database", String(200), nullable=False),
    Column("title", String(300), nullable=False),
    Column("turns", Text, nullable=False),
    Column("pinned", Boolean, nullable=False, default=False, server_default=false()),
    Column("share_token", String(64)),  # set while the chat is shared as a read-only link
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("chats_by_user", "user_id", "updated_at"),
    Index("ix_chats_share_token", "share_token", unique=True),
)

verified_queries = Table(
    "verified_queries",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("db", String(1000), nullable=False),
    Column("question", Text, nullable=False),
    Column("sql", Text, nullable=False),
    Column("schema_fingerprint", String(64), nullable=False),
    Column("embedding", LargeBinary, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("verified_by_user_db", "user_id", "db"),
)

feedback = Table(
    "feedback",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("database", String(200), nullable=False),
    Column("question", Text, nullable=False),
    Column("clarifications", Text, nullable=False),
    Column("sql", Text, nullable=False),
    Column("rating", String(10), nullable=False),
    Column("comment", Text),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

demo_usage = Table(
    "demo_usage",
    metadata,
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("day", Date, primary_key=True),
    Column("count", Integer, nullable=False),
)

user_databases = Table(
    "user_databases",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(200), nullable=False),
    Column("storage_key", String(300), nullable=False),  # where the file store keeps it
    Column("size_bytes", BigInteger, nullable=False),
    Column("source", String(20), nullable=False),  # sqlite, csv or excel
    Column("tables", Text, nullable=False),  # JSON: [{table, rows, columns}] at upload time
    Column("docs", Text),  # notes and glossary as TOML (see querymind.docs)
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("user_databases_by_user", "user_id", "created_at"),
)

connections = Table(
    "connections",
    metadata,
    Column("id", String(64), primary_key=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("name", String(200), nullable=False),
    Column("dialect", String(20), nullable=False),  # mysql or postgres
    Column("host", String(255), nullable=False),
    Column("port", Integer, nullable=False),
    Column("database", String(200), nullable=False),
    Column("username", String(200), nullable=False),
    Column("password", Text, nullable=False),  # encrypted (see querymind.credentials)
    Column("options", Text, nullable=False),  # JSON: schema, ssl, tables found by the last check
    Column("docs", Text),  # notes and glossary as TOML (see querymind.docs)
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("connections_by_user", "user_id", "created_at"),
)

saved_choices = Table(
    # What a person said an ambiguous glossary term means, per database (see querymind.choices).
    "saved_choices",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(36), ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
    Column("database", String(200), nullable=False),
    Column("term", String(200), nullable=False),
    Column("choice", String(200), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("user_id", "database", "term", name="one_saved_choice_per_term"),
)

USER_DATA = (
    identities,
    chats,
    user_databases,
    connections,
    verified_queries,
    feedback,
    demo_usage,
    saved_choices,
)


class DemoLimitReached(RuntimeError):
    """The free demo allowance is used up for today."""


def _now() -> datetime:
    return datetime.now(UTC)


def _user_row(row: Any) -> dict[str, Any]:
    return {"id": row.id, "email": row.email, "name": row.name, "avatar_url": row.avatar_url}


class AppStore:
    def __init__(self, url: str) -> None:
        if url.startswith("sqlite:///"):
            Path(url.removeprefix("sqlite:///")).parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(url, pool_pre_ping=True)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine, "connect", _sqlite_foreign_keys)
        metadata.create_all(self.engine)
        self._add_missing_columns()
        self._ensure_local_user()

    def _add_missing_columns(self) -> None:
        """Add columns introduced after a table was first created (create_all skips them)."""
        found = {
            table.name: {c["name"] for c in inspect(self.engine).get_columns(table.name)}
            for table in (chats,)
        }
        with self.engine.begin() as conn:
            if "pinned" not in found["chats"]:
                conn.execute(
                    text("ALTER TABLE chats ADD COLUMN pinned BOOLEAN NOT NULL DEFAULT FALSE")
                )
            if "share_token" not in found["chats"]:
                conn.execute(text("ALTER TABLE chats ADD COLUMN share_token VARCHAR(64)"))
                conn.execute(
                    text(
                        "CREATE UNIQUE INDEX IF NOT EXISTS ix_chats_share_token "
                        "ON chats (share_token)"
                    )
                )

    def close(self) -> None:
        """Close pooled connections (the server calls this on shutdown, tests after each run)."""
        self.engine.dispose()

    def reset_for_tests(self) -> None:
        """Empty every table (used by the test suite against a shared Postgres)."""
        with self.engine.begin() as conn:
            for table in (*USER_DATA, users):
                conn.execute(delete(table))
        self._ensure_local_user()

    def _ensure_local_user(self) -> None:
        with self.engine.begin() as conn:
            exists = conn.execute(select(users.c.id).where(users.c.id == LOCAL_USER_ID)).first()
            if not exists:
                now = _now()
                conn.execute(
                    insert(users).values(
                        id=LOCAL_USER_ID,
                        name="Local user",
                        created_at=now,
                        last_seen_at=now,
                    )
                )

    # --- accounts -------------------------------------------------------------------------

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(users).where(users.c.id == user_id)).first()
        return _user_row(row) if row else None

    def account_details(self, user_id: str) -> dict[str, Any]:
        """When the account was created (in UTC) and the providers it signs in with."""
        with self.engine.connect() as conn:
            created = conn.execute(select(users.c.created_at).where(users.c.id == user_id)).scalar()
            providers = conn.execute(
                select(identities.c.provider)
                .where(identities.c.user_id == user_id)
                .order_by(identities.c.provider)
            ).scalars()
            signs_in_with = list(dict.fromkeys(providers))
        if created is not None and created.tzinfo is None:  # SQLite keeps no time zone
            created = created.replace(tzinfo=UTC)
        return {"created_at": created, "sign_in_with": signs_in_with}

    def sign_in(
        self,
        provider: str,
        subject: str,
        *,
        email: str | None,
        email_verified: bool,
        name: str | None = None,
        avatar_url: str | None = None,
    ) -> dict[str, Any]:
        """The account for this provider identity, created or linked as needed.

        A new identity joins an existing account only when its email is verified and matches a
        verified email of that account, so nobody can claim an account with an unverified address.
        """
        email = email.strip().lower() if email else None
        now = _now()
        with self.engine.begin() as conn:
            known = conn.execute(
                select(identities.c.user_id).where(
                    identities.c.provider == provider, identities.c.subject == subject
                )
            ).first()
            user_id = known.user_id if known else None
            if user_id is None and email and email_verified:
                linked = conn.execute(
                    select(identities.c.user_id).where(
                        identities.c.email == email, identities.c.email_verified.is_(True)
                    )
                ).first()
                user_id = linked.user_id if linked else None
            if user_id is None:
                user_id = str(uuid.uuid4())
                conn.execute(
                    insert(users).values(
                        id=user_id,
                        email=email,
                        name=name,
                        avatar_url=avatar_url,
                        created_at=now,
                        last_seen_at=now,
                    )
                )
            if known is None:
                conn.execute(
                    insert(identities).values(
                        user_id=user_id,
                        provider=provider,
                        subject=subject,
                        email=email,
                        email_verified=email_verified,
                    )
                )
            details: dict[str, Any] = {"last_seen_at": now}
            if name:
                details["name"] = name
            if avatar_url:
                details["avatar_url"] = avatar_url
            if email and email_verified:
                details["email"] = email
            conn.execute(update(users).where(users.c.id == user_id).values(**details))
        user = self.get_user(user_id)
        assert user is not None
        return user

    def delete_user(self, user_id: str) -> None:
        """Delete an account and everything it owns."""
        if user_id == LOCAL_USER_ID:
            raise ValueError("The local user cannot be deleted.")
        with self.engine.begin() as conn:
            for table in USER_DATA:
                conn.execute(delete(table).where(table.c.user_id == user_id))
            conn.execute(delete(users).where(users.c.id == user_id))

    # --- chats ----------------------------------------------------------------------------

    def list_chats(self, user_id: str) -> list[dict[str, Any]]:
        query = (
            select(
                chats.c.id,
                chats.c.database,
                chats.c.title,
                chats.c.pinned,
                chats.c.share_token,
                chats.c.updated_at,
            )
            .where(chats.c.user_id == user_id)
            .order_by(chats.c.updated_at.desc())
        )
        with self.engine.connect() as conn:
            return [
                {
                    "id": row.id,
                    "database": row.database,
                    "title": row.title,
                    "pinned": bool(row.pinned),
                    "shared": row.share_token is not None,
                    "updated_at": row.updated_at.isoformat(),
                }
                for row in conn.execute(query)
            ]

    def get_chat(self, user_id: str, chat_id: str) -> dict[str, Any] | None:
        query = select(chats).where(chats.c.id == chat_id, chats.c.user_id == user_id)
        with self.engine.connect() as conn:
            row = conn.execute(query).first()
        if row is None:
            return None
        return {
            "id": row.id,
            "database": row.database,
            "title": row.title,
            "turns": json.loads(row.turns),
            "updated_at": row.updated_at.isoformat(),
        }

    def export_chats(self, user_id: str) -> list[dict[str, Any]]:
        """Every chat of this user with its turns, most recently updated first."""
        query = select(chats.c.id).where(chats.c.user_id == user_id)
        with self.engine.connect() as conn:
            ids = conn.execute(query.order_by(chats.c.updated_at.desc())).scalars().all()
        return [chat for chat in (self.get_chat(user_id, i) for i in ids) if chat is not None]

    def delete_all_chats(self, user_id: str) -> int:
        """Delete every chat of this user (their share links stop working); returns how many."""
        with self.engine.begin() as conn:
            return conn.execute(delete(chats).where(chats.c.user_id == user_id)).rowcount

    def save_chat(self, user_id: str, chat: dict[str, Any]) -> None:
        """Create or replace a chat. Raises PermissionError for another user's chat id."""
        turns = json.dumps(chat.get("turns", []), default=str)
        if len(turns.encode()) > MAX_CHAT_BYTES:
            raise ValueError("This chat is too large to save; start a new chat.")
        values = {
            "database": chat["database"],
            "title": str(chat.get("title") or "New chat")[:300],
            "turns": turns,
            "updated_at": _now(),
        }
        with self.engine.begin() as conn:
            owner = conn.execute(select(chats.c.user_id).where(chats.c.id == chat["id"])).first()
            if owner is None:
                count = conn.execute(
                    select(func.count()).select_from(chats).where(chats.c.user_id == user_id)
                ).scalar_one()
                if count >= MAX_CHATS:
                    raise ValueError(
                        f"You can keep at most {MAX_CHATS} chats. Delete some to start new ones."
                    )
                conn.execute(
                    insert(chats).values(
                        id=chat["id"], user_id=user_id, created_at=values["updated_at"], **values
                    )
                )
            elif owner.user_id != user_id:
                raise PermissionError("This chat belongs to someone else.")
            else:
                conn.execute(update(chats).where(chats.c.id == chat["id"]).values(**values))

    def update_chat(
        self, user_id: str, chat_id: str, *, title: str | None = None, pinned: bool | None = None
    ) -> bool:
        """Rename or pin a chat without moving it in the list (updated_at is kept)."""
        values: dict[str, Any] = {}
        if title is not None:
            values["title"] = title.strip()[:300] or "New chat"
        if pinned is not None:
            values["pinned"] = pinned
        if not values:
            return self.get_chat(user_id, chat_id) is not None
        with self.engine.begin() as conn:
            result = conn.execute(
                update(chats)
                .where(chats.c.id == chat_id, chats.c.user_id == user_id)
                .values(values)
            )
        return result.rowcount > 0

    def share_chat(self, user_id: str, chat_id: str) -> str | None:
        """The token of the chat's read-only link, made now if it has none; None if not theirs."""
        mine = (chats.c.id == chat_id) & (chats.c.user_id == user_id)
        with self.engine.begin() as conn:
            row = conn.execute(select(chats.c.share_token).where(mine)).first()
            if row is None:
                return None
            if row.share_token:
                return str(row.share_token)
            token = secrets.token_urlsafe(24)
            conn.execute(update(chats).where(mine).values(share_token=token))
            return token

    def unshare_chat(self, user_id: str, chat_id: str) -> bool:
        """Stop sharing: the chat's link stops working (sharing again makes a new one)."""
        with self.engine.begin() as conn:
            result = conn.execute(
                update(chats)
                .where(chats.c.id == chat_id, chats.c.user_id == user_id)
                .values(share_token=None)
            )
        return result.rowcount > 0

    def shared_chat(self, token: str) -> dict[str, Any] | None:
        """The chat shared with `token`, with its owner's id (for the server's use only)."""
        if not token:
            return None
        with self.engine.connect() as conn:
            row = conn.execute(select(chats).where(chats.c.share_token == token)).first()
        if row is None:
            return None
        return {
            "owner_id": row.user_id,
            "database": row.database,
            "title": row.title,
            "turns": json.loads(row.turns),
            "updated_at": row.updated_at.isoformat(),
        }

    def delete_chat(self, user_id: str, chat_id: str) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                delete(chats).where(chats.c.id == chat_id, chats.c.user_id == user_id)
            )
        return result.rowcount > 0

    # --- uploaded databases ----------------------------------------------------------------

    def add_database(
        self,
        user_id: str,
        *,
        id: str,
        name: str,
        storage_key: str,
        size_bytes: int,
        source: str,
        tables: list[dict[str, Any]],
        docs: str | None = None,
    ) -> dict[str, Any]:
        now = _now()
        with self.engine.begin() as conn:
            conn.execute(
                insert(user_databases).values(
                    id=id,
                    user_id=user_id,
                    name=name[:200],
                    storage_key=storage_key,
                    size_bytes=size_bytes,
                    source=source,
                    tables=json.dumps(tables),
                    docs=docs,
                    created_at=now,
                    updated_at=now,
                )
            )
        record = self.get_database(user_id, id)
        assert record is not None
        return record

    @staticmethod
    def _database_row(row: Any) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "storage_key": row.storage_key,
            "size_bytes": row.size_bytes,
            "source": row.source,
            "tables": json.loads(row.tables),
            "docs": row.docs,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }

    def list_databases(self, user_id: str) -> list[dict[str, Any]]:
        query = (
            select(user_databases)
            .where(user_databases.c.user_id == user_id)
            .order_by(user_databases.c.created_at.desc(), user_databases.c.id.desc())
        )
        with self.engine.connect() as conn:
            return [self._database_row(row) for row in conn.execute(query)]

    def get_database(self, user_id: str, database_id: str) -> dict[str, Any] | None:
        query = select(user_databases).where(
            user_databases.c.id == database_id, user_databases.c.user_id == user_id
        )
        with self.engine.connect() as conn:
            row = conn.execute(query).first()
        return None if row is None else self._database_row(row)

    def update_database(self, user_id: str, database_id: str, **values: Any) -> bool:
        """Change `name` and/or `docs`; False when this user has no such database."""
        allowed = {k: v for k, v in values.items() if k in ("name", "docs")}
        with self.engine.begin() as conn:
            result = conn.execute(
                update(user_databases)
                .where(user_databases.c.id == database_id, user_databases.c.user_id == user_id)
                .values(**allowed, updated_at=_now())
            )
        return result.rowcount > 0

    def delete_database(self, user_id: str, database_id: str) -> dict[str, Any] | None:
        """Remove the record and return it (so its file can be deleted), or None."""
        record = self.get_database(user_id, database_id)
        if record is not None:
            with self.engine.begin() as conn:
                conn.execute(
                    delete(user_databases).where(
                        user_databases.c.id == database_id, user_databases.c.user_id == user_id
                    )
                )
        return record

    def database_usage(self, user_id: str) -> tuple[int, int]:
        """How many databases this user has uploaded, and their total size in bytes."""
        query = select(func.count(), func.coalesce(func.sum(user_databases.c.size_bytes), 0)).where(
            user_databases.c.user_id == user_id
        )
        with self.engine.connect() as conn:
            count, size = conn.execute(query).one()
        return int(count), int(size)

    # --- connected databases ------------------------------------------------------------------

    _CONNECTION_FIELDS = ("name", "dialect", "host", "port", "database", "username", "password")

    def add_connection(self, user_id: str, *, id: str, **values: Any) -> dict[str, Any]:
        now = _now()
        row = {k: values[k] for k in self._CONNECTION_FIELDS}
        row["name"] = str(row["name"])[:200]
        with self.engine.begin() as conn:
            conn.execute(
                insert(connections).values(
                    id=id,
                    user_id=user_id,
                    options=json.dumps(values.get("options", {})),
                    docs=values.get("docs"),
                    created_at=now,
                    updated_at=now,
                    **row,
                )
            )
        record = self.get_connection(user_id, id)
        assert record is not None
        return record

    @staticmethod
    def _connection_row(row: Any) -> dict[str, Any]:
        return {
            "id": row.id,
            "name": row.name,
            "dialect": row.dialect,
            "host": row.host,
            "port": row.port,
            "database": row.database,
            "username": row.username,
            "password": row.password,
            "options": json.loads(row.options),
            "docs": row.docs,
            "created_at": row.created_at.isoformat(),
            "updated_at": row.updated_at.isoformat(),
        }

    def list_connections(self, user_id: str) -> list[dict[str, Any]]:
        query = (
            select(connections)
            .where(connections.c.user_id == user_id)
            .order_by(connections.c.created_at.desc(), connections.c.id.desc())
        )
        with self.engine.connect() as conn:
            return [self._connection_row(row) for row in conn.execute(query)]

    def get_connection(self, user_id: str, connection_id: str) -> dict[str, Any] | None:
        query = select(connections).where(
            connections.c.id == connection_id, connections.c.user_id == user_id
        )
        with self.engine.connect() as conn:
            row = conn.execute(query).first()
        return None if row is None else self._connection_row(row)

    def count_connections(self, user_id: str) -> int:
        query = (
            select(func.count()).select_from(connections).where(connections.c.user_id == user_id)
        )
        with self.engine.connect() as conn:
            return int(conn.execute(query).scalar() or 0)

    def update_connection(self, user_id: str, connection_id: str, **values: Any) -> bool:
        """Change any of the details, `options` or `docs`; False when there is no such one."""
        allowed = {k: v for k, v in values.items() if k in (*self._CONNECTION_FIELDS, "docs")}
        if "options" in values:
            allowed["options"] = json.dumps(values["options"])
        with self.engine.begin() as conn:
            result = conn.execute(
                update(connections)
                .where(connections.c.id == connection_id, connections.c.user_id == user_id)
                .values(**allowed, updated_at=_now())
            )
        return result.rowcount > 0

    def delete_connection(self, user_id: str, connection_id: str) -> dict[str, Any] | None:
        record = self.get_connection(user_id, connection_id)
        if record is not None:
            with self.engine.begin() as conn:
                conn.execute(
                    delete(connections).where(
                        connections.c.id == connection_id, connections.c.user_id == user_id
                    )
                )
        return record

    def delete_chats_about(self, user_id: str, database: str) -> int:
        """Delete this user's chats about one database (when the database is deleted)."""
        with self.engine.begin() as conn:
            result = conn.execute(
                delete(chats).where(chats.c.user_id == user_id, chats.c.database == database)
            )
        return result.rowcount

    # --- saved choices --------------------------------------------------------------------

    def list_choices(self, user_id: str, database: str | None = None) -> list[dict[str, Any]]:
        """This user's saved choices, for one database or all of them, oldest first."""
        query = select(saved_choices).where(saved_choices.c.user_id == user_id)
        if database is not None:
            query = query.where(saved_choices.c.database == database)
        with self.engine.connect() as conn:
            rows = conn.execute(query.order_by(saved_choices.c.id)).mappings().all()
        return [
            {k: row[k] for k in ("id", "database", "term", "choice", "created_at")} for row in rows
        ]

    def save_choice(
        self, user_id: str, database: str, term: str, choice: str, limit: int
    ) -> int | None:
        """Save (or replace) what `term` means for this user and database.

        Returns its id, or None when the user already has `limit` choices saved.
        """
        with self.engine.begin() as conn:
            found = conn.execute(
                select(saved_choices.c.id).where(
                    saved_choices.c.user_id == user_id,
                    saved_choices.c.database == database,
                    func.lower(saved_choices.c.term) == term.lower(),
                )
            ).first()
            if found is not None:
                conn.execute(
                    update(saved_choices)
                    .where(saved_choices.c.id == found.id)
                    .values(term=term, choice=choice, created_at=_now())
                )
                return int(found.id)
            count = conn.execute(
                select(func.count())
                .select_from(saved_choices)
                .where(saved_choices.c.user_id == user_id)
            ).scalar_one()
            if count >= limit:
                return None
            result = conn.execute(
                insert(saved_choices).values(
                    user_id=user_id,
                    database=database,
                    term=term,
                    choice=choice,
                    created_at=_now(),
                )
            )
            return int(result.inserted_primary_key[0])

    def forget_choice(self, user_id: str, choice_id: int) -> bool:
        with self.engine.begin() as conn:
            result = conn.execute(
                delete(saved_choices).where(
                    saved_choices.c.user_id == user_id, saved_choices.c.id == choice_id
                )
            )
        return result.rowcount > 0

    def forget_choices_about(self, user_id: str, database: str) -> int:
        """Delete this user's saved choices for one database (when the database is deleted)."""
        with self.engine.begin() as conn:
            result = conn.execute(
                delete(saved_choices).where(
                    saved_choices.c.user_id == user_id, saved_choices.c.database == database
                )
            )
        return result.rowcount

    # --- feedback -------------------------------------------------------------------------

    def add_feedback(
        self,
        user_id: str,
        *,
        database: str,
        question: str,
        clarifications: list[str],
        sql: str,
        rating: str,
        comment: str | None = None,
    ) -> int:
        with self.engine.begin() as conn:
            result = conn.execute(
                insert(feedback).values(
                    user_id=user_id,
                    database=database,
                    question=question,
                    clarifications=json.dumps(clarifications),
                    sql=sql,
                    rating=rating,
                    comment=comment,
                    created_at=_now(),
                )
            )
            return int(result.inserted_primary_key[0])

    def count_feedback(self, user_id: str) -> int:
        with self.engine.connect() as conn:
            query = select(func.count()).select_from(feedback).where(feedback.c.user_id == user_id)
            return int(conn.execute(query).scalar() or 0)

    # --- earlier storage --------------------------------------------------------------------

    def import_legacy(self, data_dir: Path) -> int:
        """Move verified queries and feedback from the separate files used before the app
        database into it (as the local user's), then rename the old files. Returns rows moved."""
        moved = 0
        sources = (
            ("verified_queries.sqlite", verified_queries, self._legacy_verified),
            ("feedback.sqlite", feedback, self._legacy_feedback),
        )
        for name, table, read in sources:
            path = data_dir / name
            if not path.is_file():
                continue
            rows = read(path)
            with self.engine.begin() as conn:
                for row in rows:
                    conn.execute(insert(table).values(user_id=LOCAL_USER_ID, **row))
            path.rename(path.with_suffix(".sqlite.imported"))
            moved += len(rows)
        return moved

    @staticmethod
    def _legacy_verified(path: Path) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(path)) as conn:
            rows = conn.execute(
                "SELECT db, question, sql, schema_fingerprint, embedding, created_at "
                "FROM verified_queries"
            ).fetchall()
        return [
            {
                "db": db,
                "question": question,
                "sql": sql,
                "schema_fingerprint": fingerprint,
                "embedding": embedding,
                "created_at": datetime.fromisoformat(created),
            }
            for db, question, sql, fingerprint, embedding, created in rows
        ]

    @staticmethod
    def _legacy_feedback(path: Path) -> list[dict[str, Any]]:
        with closing(sqlite3.connect(path)) as conn:
            rows = conn.execute(
                "SELECT created_at, database, question, clarifications, sql, rating, comment "
                "FROM feedback"
            ).fetchall()
        return [
            {
                "created_at": datetime.fromisoformat(created),
                "database": database,
                "question": question,
                "clarifications": clarifications or "[]",
                "sql": sql,
                "rating": rating,
                "comment": comment,
            }
            for created, database, question, clarifications, sql, rating, comment in rows
        ]

    # --- free demo allowance --------------------------------------------------------------

    def demo_remaining(self, user_id: str, day: date, user_limit: int) -> int:
        with self.engine.connect() as conn:
            used = conn.execute(
                select(demo_usage.c.count).where(
                    demo_usage.c.user_id == user_id, demo_usage.c.day == day
                )
            ).scalar()
        return max(0, user_limit - (used or 0))

    def use_demo(self, user_id: str, day: date, *, user_limit: int, global_limit: int) -> int:
        """Count one demo question and return how many this user has left today."""
        with self.engine.begin() as conn:
            used = conn.execute(
                select(demo_usage.c.count).where(
                    demo_usage.c.user_id == user_id, demo_usage.c.day == day
                )
            ).scalar()
            if (used or 0) >= user_limit:
                raise DemoLimitReached(
                    f"You have used your {user_limit} free questions for today. Add your own API "
                    "key in Settings to keep going."
                )
            total = conn.execute(
                select(func.coalesce(func.sum(demo_usage.c.count), 0)).where(
                    demo_usage.c.day == day
                )
            ).scalar()
            if (total or 0) >= global_limit:
                raise DemoLimitReached(
                    "The free demo has reached its limit for everyone today. Add your own API "
                    "key in Settings, or try again tomorrow."
                )
            if used is None:
                conn.execute(insert(demo_usage).values(user_id=user_id, day=day, count=1))
            else:
                conn.execute(
                    update(demo_usage)
                    .where(demo_usage.c.user_id == user_id, demo_usage.c.day == day)
                    .values(count=used + 1)
                )
        return user_limit - (used or 0) - 1


def _sqlite_foreign_keys(connection: Any, _: Any) -> None:
    cursor = connection.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()
