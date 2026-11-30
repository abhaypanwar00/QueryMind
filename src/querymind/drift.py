"""Schema drift detection: notice when a database's structure changed since it was last used.

A snapshot of every table's columns is kept per database. When the structure differs, the
changes are reported ("added table refunds", "removed column orders.coupon") so stale answers,
verified queries and indexes can be handled; the retrieval index rebuilds itself because it is
keyed by the schema's content.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from querymind.engines import Database, as_database
from querymind.schema import Schema


def snapshot(schema: Schema) -> dict[str, list[str]]:
    return {t.name: [f"{c.name} {c.type}".strip() for c in t.columns] for t in schema.tables}


def structure_fingerprint(schema: Schema) -> str:
    """Hash of tables, columns and types only (data changes do not change it)."""
    return hashlib.sha256(json.dumps(snapshot(schema), sort_keys=True).encode()).hexdigest()


def describe_changes(old: dict[str, list[str]], new: dict[str, list[str]]) -> list[str]:
    def names(columns: list[str]) -> dict[str, str]:
        return {c.split(" ", 1)[0]: c for c in columns}

    changes = [f"added table {t}" for t in sorted(new.keys() - old.keys())]
    changes += [f"removed table {t}" for t in sorted(old.keys() - new.keys())]
    for table in sorted(old.keys() & new.keys()):
        before, after = names(old[table]), names(new[table])
        changes += [f"added column {table}.{c}" for c in sorted(after.keys() - before.keys())]
        changes += [f"removed column {table}.{c}" for c in sorted(before.keys() - after.keys())]
        changes += [
            f"changed type of {table}.{c}"
            for c in sorted(before.keys() & after.keys())
            if before[c] != after[c]
        ]
    return changes


class SchemaRegistry:
    """Remembers each database's last seen structure in a small JSON file."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def _load(self) -> dict[str, dict[str, list[str]]]:
        if not self.path.is_file():
            return {}
        try:
            return json.loads(self.path.read_text())
        except json.JSONDecodeError:
            return {}

    def forget(self, database: Database | Path) -> None:
        state = self._load()
        if state.pop(as_database(database).key, None) is not None:
            self.path.write_text(json.dumps(state, indent=1, sort_keys=True))

    def check(self, database: Database | Path, schema: Schema) -> list[str]:
        """Changes since this database was last checked (none the first time)."""
        state = self._load()
        key = as_database(database).key
        current = snapshot(schema)
        previous = state.get(key)
        if previous == current:
            return []
        state[key] = current
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(state, indent=1, sort_keys=True))
        return describe_changes(previous, current) if previous is not None else []
