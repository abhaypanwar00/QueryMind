"""Verified queries: question-to-SQL pairs a person has approved.

When a new question matches an approved one, the approved SQL is reused (and the answer is marked
verified); a merely similar approved pair is shown to the generator as a worked example.

Reuse needs more than a similar embedding: "revenue in 2025" and "revenue in 2024" embed almost
identically but must not share SQL. A pair is reused only when the questions are the same after
normalisation, or when they are very similar *and* mention exactly the same numbers, names and
quoted values.
"""

from __future__ import annotations

import math
import re
from array import array
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, insert, select

from querymind.engines import Database, as_database
from querymind.store import LOCAL_USER_ID, AppStore, verified_queries

Embedder = Callable[[list[str]], Sequence[Sequence[float]]]

REUSE_SIMILARITY = 0.92
EXAMPLE_SIMILARITY = 0.55
MAX_EXAMPLES = 2


@dataclass(frozen=True)
class VerifiedQuery:
    id: int
    db: str
    question: str
    sql: str
    schema_fingerprint: str
    created_at: str


@dataclass(frozen=True)
class VerifiedMatch:
    query: VerifiedQuery
    similarity: float
    reusable: bool  # same question: reuse the SQL as is


def _normalise(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def anchors(text: str) -> set[str]:
    """Numbers, quoted values and capitalised names: the parts that change the answer."""
    quoted = re.findall(r"'([^']+)'|\"([^\"]+)\"", text)
    found = {part.lower() for pair in quoted for part in pair if part}
    found |= set(re.findall(r"\d+(?:\.\d+)?", text))
    words = re.findall(r"[A-Za-z][A-Za-z0-9&-]*", text)
    found |= {w.lower() for w in words[1:] if w[0].isupper()}  # skip the sentence's first word
    return found


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def db_key(database: Database | Path) -> str:
    return as_database(database).key


class VerifiedStore:
    """Approved pairs in the app database; each belongs to one user (the local user by default)."""

    def __init__(self, store: AppStore | Path, embed: Embedder | None = None) -> None:
        self._owns_store = not isinstance(store, AppStore)
        self.store = store if isinstance(store, AppStore) else AppStore(f"sqlite:///{store}")
        self._embed = embed

    def close(self) -> None:
        if self._owns_store:
            self.store.close()

    def embed(self, text: str) -> list[float]:
        if self._embed is None:
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

            self._embed = DefaultEmbeddingFunction()
        return [float(x) for x in self._embed([text])[0]]

    def add(
        self,
        db_path: Database | Path,
        question: str,
        sql: str,
        schema_fingerprint: str,
        *,
        user_id: str = LOCAL_USER_ID,
    ) -> int:
        vector = array("f", self.embed(question)).tobytes()
        with self.store.engine.begin() as conn:
            result = conn.execute(
                insert(verified_queries).values(
                    user_id=user_id,
                    db=db_key(db_path),
                    question=question.strip(),
                    sql=sql.strip(),
                    schema_fingerprint=schema_fingerprint,
                    embedding=vector,
                    created_at=datetime.now(UTC),
                )
            )
            return int(result.inserted_primary_key[0])

    def remove(self, query_id: int, *, user_id: str = LOCAL_USER_ID) -> bool:
        with self.store.engine.begin() as conn:
            result = conn.execute(
                delete(verified_queries).where(
                    verified_queries.c.id == query_id, verified_queries.c.user_id == user_id
                )
            )
        return result.rowcount > 0

    def remove_database(self, db_path: Database | Path, *, user_id: str = LOCAL_USER_ID) -> int:
        """Remove this user's approved pairs for a database (when it is deleted)."""
        with self.store.engine.begin() as conn:
            result = conn.execute(
                delete(verified_queries).where(
                    verified_queries.c.user_id == user_id,
                    verified_queries.c.db == db_key(db_path),
                )
            )
        return result.rowcount

    def _rows(
        self, user_id: str, db_path: Database | Path | None, with_embedding: bool
    ) -> list[Any]:
        columns = [
            verified_queries.c.id,
            verified_queries.c.db,
            verified_queries.c.question,
            verified_queries.c.sql,
            verified_queries.c.schema_fingerprint,
            verified_queries.c.created_at,
        ]
        if with_embedding:
            columns.append(verified_queries.c.embedding)
        query = select(*columns).where(verified_queries.c.user_id == user_id)
        if db_path is not None:
            query = query.where(verified_queries.c.db == db_key(db_path))
        with self.store.engine.connect() as conn:
            return list(conn.execute(query.order_by(verified_queries.c.id)))

    @staticmethod
    def _query(row: Any) -> VerifiedQuery:
        created = row.created_at
        stamp = created.isoformat(timespec="seconds") if hasattr(created, "isoformat") else created
        return VerifiedQuery(row.id, row.db, row.question, row.sql, row.schema_fingerprint, stamp)

    def list(
        self, db_path: Database | Path | None = None, *, user_id: str = LOCAL_USER_ID
    ) -> list[VerifiedQuery]:
        return [self._query(row) for row in self._rows(user_id, db_path, with_embedding=False)]

    def find(
        self, db_path: Database | Path, question: str, *, user_id: str = LOCAL_USER_ID
    ) -> list[VerifiedMatch]:
        """Approved pairs for this database, most similar first, down to EXAMPLE_SIMILARITY."""
        rows = self._rows(user_id, db_path, with_embedding=True)
        if not rows:
            return []
        target = self.embed(question)
        wanted_text, wanted_anchors = _normalise(question), anchors(question)
        matches = []
        for row in rows:
            query = self._query(row)
            similarity = _cosine(target, array("f", row.embedding).tolist())
            same = _normalise(query.question) == wanted_text or (
                similarity >= REUSE_SIMILARITY and anchors(query.question) == wanted_anchors
            )
            if same or similarity >= EXAMPLE_SIMILARITY:
                matches.append(VerifiedMatch(query, 1.0 if same else similarity, same))
        matches.sort(key=lambda m: -m.similarity)
        return matches


def render_examples(matches: Sequence[VerifiedMatch]) -> str:
    return "\n\n".join(
        f"Question: {m.query.question}\n```sql\n{m.query.sql}\n```" for m in matches[:MAX_EXAMPLES]
    )
