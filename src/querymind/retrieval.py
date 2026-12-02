"""Schema retrieval: pick the tables relevant to a question so the model sees only those.

Each table and each column becomes a short document ("orders.order_date (TEXT). Example values:
...") embedded with a local model and stored in Chroma. A question retrieves the closest columns
and tables; any table whose name or column names appear in the question or hints is added too
(exact mentions are the strongest signal), and finally tables needed to join the selected ones
are added by following foreign keys.

Each database has its own index, named by a hash of the database's key and its documents, so a
schema change produces a new index automatically, an unchanged schema is never re-embedded, and two
databases never share an index (even with identical contents, such as two people's copies of one
file).

Values the question mentions (see `querymind.values`) are returned alongside the tables, and a
strong value match also adds its table to the selection.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from querymind.engines import Database, Reader, as_database
from querymind.schema import Schema, Table
from querymind.values import STRONG_TIER, ValueIndex, ValueMatch, tier

EXAMPLE_VALUES = 3
EXAMPLE_VALUE_WIDTH = 40
DEFAULT_TOP_COLUMNS = 20
DEFAULT_TOP_TABLES = 2


@dataclass(frozen=True)
class RetrievedContext:
    tables: list[str]
    values: list[ValueMatch]  # database values the question mentions, in the selected tables


@dataclass(frozen=True)
class Document:
    id: str
    text: str
    table: str


def _example_values(reader: Reader, table: Table, column: str) -> list[str]:
    values = []
    for value in reader.distinct_values(table.name, column, EXAMPLE_VALUES):
        if isinstance(value, bytes):
            continue
        text = " ".join(str(value).split())
        values.append(text[:EXAMPLE_VALUE_WIDTH])
    return values


def build_documents(schema: Schema, database: Database | Path) -> list[Document]:
    """One document per table and per column, with a few distinct example values per column."""
    docs = []
    with as_database(database).reader() as reader:
        for table in schema.tables:
            names = ", ".join(c.name for c in table.columns)
            docs.append(
                Document(f"t:{table.name}", f"Table {table.name}. Columns: {names}", table.name)
            )
            for col in table.columns:
                text = f"{table.name}.{col.name} ({col.type or 'any type'})"
                if values := _example_values(reader, table, col.name):
                    text += ". Example values: " + ", ".join(values)
                docs.append(Document(f"c:{table.name}.{col.name}", text, table.name))
    return docs


def fingerprint(docs: Iterable[Document]) -> str:
    digest = hashlib.sha256()
    for doc in docs:
        digest.update(doc.id.encode() + b"\0" + doc.text.encode() + b"\0")
    return digest.hexdigest()


_WORD = re.compile(r"[a-z0-9]+")


def _normalise(text: str) -> str:
    return " ".join(_WORD.findall(text.lower().replace("_", " ")))


def mentioned_tables(schema: Schema, text: str) -> set[str]:
    """Tables whose name, or one of whose column names, appears verbatim in `text`."""
    haystack = f" {_normalise(text)} "
    found = set()
    for table in schema.tables:
        names = [table.name, *(c.name for c in table.columns)]
        for name in names:
            needle = _normalise(name)
            if len(needle) >= 4 and f" {needle} " in haystack:
                found.add(table.name)
                break
    return found


def join_tables(schema: Schema, selected: set[str]) -> set[str]:
    """Add tables that sit on a foreign-key path between two selected tables (one hop)."""
    neighbours: dict[str, set[str]] = {t.name: set() for t in schema.tables}
    for table in schema.tables:
        for fk in table.foreign_keys:
            ref = schema.table(fk.ref_table)
            if ref is not None and ref.name != table.name:
                neighbours[table.name].add(ref.name)
                neighbours[ref.name].add(table.name)

    def connected(a: str, b: str) -> bool:
        return b in neighbours.get(a, set())

    result = set(selected)
    chosen = sorted(selected)
    for i, a in enumerate(chosen):
        for b in chosen[i + 1 :]:
            if connected(a, b):
                continue
            bridges = sorted(neighbours.get(a, set()) & neighbours.get(b, set()))
            if bridges:
                result.add(bridges[0])
    return result


class SchemaRetriever:
    """Embeds schema documents into Chroma and retrieves the tables a question needs."""

    def __init__(
        self,
        index_dir: Path | None = None,
        *,
        top_columns: int = DEFAULT_TOP_COLUMNS,
        top_tables: int = DEFAULT_TOP_TABLES,
        embedding_function: Any = None,  # Chroma embedding function; default: local MiniLM
        use_values: bool = True,
    ) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        settings = ChromaSettings(anonymized_telemetry=False)
        self._client = (
            chromadb.PersistentClient(path=str(index_dir), settings=settings)
            if index_dir is not None
            else chromadb.EphemeralClient(settings=settings)
        )
        self.top_columns = top_columns
        self.top_tables = top_tables
        self._embedding_function = embedding_function
        self.use_values = use_values
        self._collections: dict[str, Any] = {}
        self._value_indexes: dict[str, ValueIndex] = {}

    def _collection(self, schema: Schema, database: Database | Path) -> Any:
        key = as_database(database).key
        if key in self._collections:
            return self._collections[key]
        docs = build_documents(schema, database)
        digest = hashlib.sha256((key + "\0" + fingerprint(docs)).encode()).hexdigest()
        name = f"schema-{digest[:32]}"
        options: dict[str, Any] = {"metadata": {"hnsw:space": "cosine", "db": key}}
        if self._embedding_function is not None:
            options["embedding_function"] = self._embedding_function
        collection = self._client.get_or_create_collection(name, **options)
        if collection.count() != len(docs):
            collection.upsert(
                ids=[d.id for d in docs],
                documents=[d.text for d in docs],
                metadatas=[{"table": d.table, "kind": d.id[0]} for d in docs],
            )
        for other in self._client.list_collections():  # indexes of this database's old schemas
            if other.name != name and (other.metadata or {}).get("db") == key:
                self._client.delete_collection(other.name)
        self._collections[key] = collection
        return collection

    def forget(self, database: Database | Path) -> None:
        """Drop cached state for a database whose contents changed; it is rebuilt on next use."""
        key = as_database(database).key
        self._collections.pop(key, None)
        self._value_indexes.pop(key, None)

    def drop(self, database: Database | Path) -> None:
        """Forget a deleted database, including its stored index."""
        key = as_database(database).key
        self.forget(database)
        for other in self._client.list_collections():
            if (other.metadata or {}).get("db") == key:
                self._client.delete_collection(other.name)

    def value_index(self, schema: Schema, database: Database | Path) -> ValueIndex:
        key = as_database(database).key
        if key not in self._value_indexes:
            self._value_indexes[key] = ValueIndex.build(schema, database)
        return self._value_indexes[key]

    def retrieve(
        self, schema: Schema, database: Database | Path, question: str, evidence: str = ""
    ) -> RetrievedContext:
        """The tables to show the model (in schema order) and the values the question mentions."""
        text = f"{question}\n{evidence}".strip()
        collection = self._collection(schema, database)
        values = self.value_index(schema, database).match(text) if self.use_values else []
        selected = mentioned_tables(schema, text)
        selected |= {m.table for m in values if tier(m) <= STRONG_TIER}
        for kind, k in (("c", self.top_columns), ("t", self.top_tables)):
            if k <= 0:
                continue
            hits = collection.query(
                query_texts=[text],
                n_results=min(k, collection.count()),
                where={"kind": kind},
                include=["metadatas"],
            )
            selected |= {m["table"] for m in hits["metadatas"][0]}
        selected = join_tables(schema, selected)
        tables = [t.name for t in schema.tables if t.name in selected]
        return RetrievedContext(tables, [m for m in values if m.table in selected])
