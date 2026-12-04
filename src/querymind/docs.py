"""Schema documentation and a business glossary, read from a TOML file beside the database.

For `data/retail.sqlite` the file is `data/retail.docs.toml`:

    [database]
    description = "..."
    today = "2026-10-01"          # the date relative questions ("last quarter") are answered for
    currency = "INR"              # the money amounts' currency (ISO 4217), for answers
    examples = ["..."]            # example questions to suggest

    [tables.orders]
    description = "..."
    columns = { status = "...", order_date = "..." }

    [[glossary]]
    term = "net revenue"
    definition = "..."
    sql = "..."                   # optional: how to compute it

    [[glossary]]
    term = "revenue"
    definition = "Can mean gross or net revenue."
    options = ["gross revenue", "net revenue"]   # an ambiguous term: QueryMind asks which one

Column notes are shown to the model next to the schema; glossary terms mentioned in a question
are added to the prompt, and an ambiguous term that the question does not resolve makes
QueryMind ask a clarifying question.
"""

from __future__ import annotations

import json
import re
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from querymind.config import ConfigError


@dataclass(frozen=True)
class GlossaryTerm:
    term: str
    definition: str
    aliases: tuple[str, ...] = ()
    sql: str = ""
    options: tuple[str, ...] = ()  # other glossary terms this one can mean

    @property
    def ambiguous(self) -> bool:
        return bool(self.options)

    @property
    def names(self) -> tuple[str, ...]:
        return (self.term, *self.aliases)


@dataclass(frozen=True)
class SchemaDocs:
    description: str = ""
    today: date | None = None
    tables: dict[str, str] = field(default_factory=dict)  # lower-case table -> description
    columns: dict[tuple[str, str], str] = field(default_factory=dict)  # (table, column) lower
    glossary: tuple[GlossaryTerm, ...] = ()
    examples: tuple[str, ...] = ()  # example questions to suggest to users
    currency: str = ""  # ISO 4217 code of the money amounts ("INR"), or "" when not known

    def term(self, name: str) -> GlossaryTerm | None:
        wanted = name.lower()
        return next((t for t in self.glossary if wanted in (n.lower() for n in t.names)), None)


EMPTY_DOCS = SchemaDocs()
CURRENCY_CODE = re.compile(r"[A-Z]{3}")  # ISO 4217: USD, EUR, INR...


def docs_path_for(db_path: Path) -> Path:
    return db_path.with_suffix(".docs.toml")


def _strings(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigError(f"{where} must be a list of strings")
    return tuple(value)


def parse_docs(data: dict[str, Any], source: str = "docs") -> SchemaDocs:
    database = data.get("database", {})
    today = database.get("today")
    if isinstance(today, str):
        today = date.fromisoformat(today)
    tables: dict[str, str] = {}
    columns: dict[tuple[str, str], str] = {}
    for table, info in data.get("tables", {}).items():
        tables[table.lower()] = str(info.get("description", ""))
        for column, note in info.get("columns", {}).items():
            columns[(table.lower(), column.lower())] = str(note)
    glossary = []
    for i, entry in enumerate(data.get("glossary", [])):
        where = f"{source}: glossary entry {i + 1}"
        if "term" not in entry or "definition" not in entry:
            raise ConfigError(f"{where} needs a term and a definition")
        glossary.append(
            GlossaryTerm(
                term=entry["term"],
                definition=entry["definition"],
                aliases=_strings(entry.get("aliases", []), f"{where} aliases"),
                sql=entry.get("sql", ""),
                options=_strings(entry.get("options", []), f"{where} options"),
            )
        )
    examples = _strings(database.get("examples", []), f"{source}: database examples")
    currency = str(database.get("currency", "")).strip().upper()
    if currency and not CURRENCY_CODE.fullmatch(currency):
        raise ConfigError(
            f"{source}: currency must be a three-letter code such as USD or INR, "
            f"not {database['currency']!r}"
        )
    docs = SchemaDocs(
        database.get("description", ""), today, tables, columns, tuple(glossary), examples, currency
    )
    for term in docs.glossary:
        for option in term.options:
            if docs.term(option) is None:
                raise ConfigError(f"{source}: option {option!r} of {term.term!r} is not a term")
    return docs


def load_docs(db_path: Path) -> SchemaDocs:
    """The docs beside `db_path`, or empty docs when there is no file."""
    return load_docs_file(docs_path_for(db_path))


def load_docs_file(path: Path) -> SchemaDocs:
    """The docs in `path`, or empty docs when there is no file."""
    if not path.is_file():
        return EMPTY_DOCS
    try:
        data = tomllib.loads(path.read_text())
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path} is not valid TOML: {exc}") from exc
    return parse_docs(data, str(path))


def _toml_value(value: Any) -> str:
    if isinstance(value, str):
        # A JSON string is a valid TOML basic string (same quotes and escapes).
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    raise TypeError(f"cannot write {type(value).__name__} to a docs file")


def _toml_key(key: str) -> str:
    return key if re.fullmatch(r"[A-Za-z0-9_-]+", key) else _toml_value(key)


def dump_docs(data: dict[str, Any]) -> str:
    """Write docs (the structure `parse_docs` reads: database, tables, glossary) as TOML."""
    blocks = []
    database = data.get("database", {})
    if database:
        lines = ["[database]"]
        lines += [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in database.items()]
        blocks.append("\n".join(lines))
    for table, info in data.get("tables", {}).items():
        name = f"tables.{_toml_key(table)}"
        lines = [f"[{name}]"]
        if "description" in info:
            lines.append(f"description = {_toml_value(info['description'])}")
        columns = info.get("columns", {})
        if columns:
            lines.append(f"\n[{name}.columns]")
            lines += [f"{_toml_key(c)} = {_toml_value(note)}" for c, note in columns.items()]
        blocks.append("\n".join(lines))
    for entry in data.get("glossary", []):
        lines = ["[[glossary]]"]
        lines += [f"{_toml_key(k)} = {_toml_value(v)}" for k, v in entry.items()]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + "\n" if blocks else ""


_WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> list[str]:
    return _WORD.findall(text.lower())


def mentioned_terms(docs: SchemaDocs, text: str) -> list[GlossaryTerm]:
    """Glossary terms named in `text`. A longer match wins: "net revenue" hides "revenue"."""
    words = _words(text)
    candidates = []
    for term in docs.glossary:
        for name in term.names:
            target = _words(name)
            for i in range(len(words) - len(target) + 1):
                if target and words[i : i + len(target)] == target:
                    candidates.append((i, i + len(target), term))
    candidates.sort(key=lambda c: (-(c[1] - c[0]), c[0]))
    taken: set[int] = set()
    found: dict[str, GlossaryTerm] = {}
    for start, end, term in candidates:
        span = set(range(start, end))
        if span & taken:
            continue
        taken |= span
        found.setdefault(term.term, term)
    return list(found.values())


def unresolved_ambiguities(docs: SchemaDocs, text: str) -> list[GlossaryTerm]:
    """Ambiguous terms in `text` that no mention of one of their options resolves."""
    terms = mentioned_terms(docs, text)
    named = {t.term for t in terms}

    def resolved(term: GlossaryTerm) -> bool:
        return any(
            (meant := docs.term(o)) is not None and meant.term in named for o in term.options
        )

    return [t for t in terms if t.ambiguous and not resolved(t)]


def render_glossary(terms: list[GlossaryTerm]) -> str:
    lines = []
    for term in terms:
        if term.ambiguous:
            continue
        line = f"- {term.term}: {term.definition}"
        if term.sql:
            line += f" Compute as: {term.sql}"
        lines.append(line)
    return "\n".join(lines)
