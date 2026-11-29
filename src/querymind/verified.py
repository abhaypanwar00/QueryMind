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
import sqlite3
from array import array
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

Embedder = Callable[[list[str]], Sequence[Sequence[float]]]

REUSE_SIMILARITY = 0.92
EXAMPLE_SIMILARITY = 0.55
MAX_EXAMPLES = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS verified_queries (
    id                 INTEGER PRIMARY KEY,
    db                 TEXT NOT NULL,
    question           TEXT NOT NULL,
    sql                TEXT NOT NULL,
    schema_fingerprint TEXT NOT NULL,
    embedding          BLOB NOT NULL,
    created_at         TEXT NOT NULL
)
"""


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


def db_key(db_path: Path) -> str:
    return str(db_path.resolve())


class VerifiedStore:
    def __init__(self, path: Path, embed: Embedder | None = None) -> None:
        self.path = path
        self._embed = embed
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(path)) as conn, conn:
            conn.execute(_SCHEMA)

    def embed(self, text: str) -> list[float]:
        if self._embed is None:
            from chromadb.utils.embedding_functions import DefaultEmbeddingFunction

            self._embed = DefaultEmbeddingFunction()
        return [float(x) for x in self._embed([text])[0]]

    def add(self, db_path: Path, question: str, sql: str, schema_fingerprint: str) -> int:
        vector = array("f", self.embed(question)).tobytes()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        with closing(sqlite3.connect(self.path)) as conn, conn:
            cursor = conn.execute(
                "INSERT INTO verified_queries "
                "(db, question, sql, schema_fingerprint, embedding, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (db_key(db_path), question.strip(), sql.strip(), schema_fingerprint, vector, now),
            )
            return int(cursor.lastrowid or 0)

    def remove(self, query_id: int) -> bool:
        with closing(sqlite3.connect(self.path)) as conn, conn:
            return (
                conn.execute("DELETE FROM verified_queries WHERE id = ?", (query_id,)).rowcount > 0
            )

    def list(self, db_path: Path | None = None) -> list[VerifiedQuery]:
        sql = "SELECT id, db, question, sql, schema_fingerprint, created_at FROM verified_queries"
        params: tuple[str, ...] = ()
        if db_path is not None:
            sql += " WHERE db = ?"
            params = (db_key(db_path),)
        with closing(sqlite3.connect(self.path)) as conn:
            return [VerifiedQuery(*row) for row in conn.execute(sql + " ORDER BY id", params)]

    def find(self, db_path: Path, question: str) -> list[VerifiedMatch]:
        """Approved pairs for this database, most similar first, down to EXAMPLE_SIMILARITY."""
        with closing(sqlite3.connect(self.path)) as conn:
            rows = conn.execute(
                "SELECT id, db, question, sql, schema_fingerprint, created_at, embedding "
                "FROM verified_queries WHERE db = ?",
                (db_key(db_path),),
            ).fetchall()
        if not rows:
            return []
        target = self.embed(question)
        wanted_text, wanted_anchors = _normalise(question), anchors(question)
        matches = []
        for *fields, blob in rows:
            query = VerifiedQuery(*fields)
            similarity = _cosine(target, array("f", blob).tolist())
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
