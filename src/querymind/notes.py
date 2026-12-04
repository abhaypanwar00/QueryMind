"""Notes for a database, in the shape the web app edits, and drafting them with the model.

The web app works with one JSON shape:

    {"description": "...", "today": "2026-10-01" | null, "currency": "INR" | null,
     "examples": ["..."],
     "tables": {"orders": {"description": "...", "columns": {"status": "..."}}},
     "glossary": [{"term": "...", "definition": "...", "aliases": [], "sql": "", "options": []}]}

It maps one-to-one onto a docs file (see `querymind.docs`), which is what is stored and what the
agent reads. A draft from the model is only a suggestion: it is shown for review before saving.
"""

from __future__ import annotations

import tomllib
from collections.abc import Sequence
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.docs import CURRENCY_CODE
from querymind.nonevents import NonEventColumn
from querymind.schema import Schema, render_schema

MAX_SCHEMA_CHARS = 40_000
MAX_EXAMPLES = 5
MAX_TERMS = 15
MAX_NAME_CHARS = 60
MAX_ALIASES = 8
MAX_ALIAS_CHARS = 100
MAX_SQL_CHARS = 2000
STALE_AFTER_DAYS = 30  # data that ends longer ago than this dates relative questions to its end
MAX_COLUMN_NOTE = 500

DRAFT_SYSTEM_PROMPT = """\
You document a database so that an assistant can answer business questions about it in SQL.
You are shown every table's CREATE statement and a few example rows.

- name: a short title for the whole database in 1 to 4 plain words, such as "Hospital records" \
or "Online store sales"; not a table name, and without words like "database" or "dataset".
- description: one or two sentences on what the data is about.
- tables: for each table, a one-sentence description, and short notes only for columns whose \
meaning, unit or coding is not obvious from the name (codes, statuses, units, date formats).
- glossary: up to 12 business terms people are likely to use in questions (for example \
"revenue", "active customer"), each with a one-sentence definition in terms of the data. Always \
include the measures the data supports, such as revenue or sales, units sold, profit, amount \
spent by a customer, money collected and return rate, so every question uses the same formula. \
For each measure:
  - sql: the formula with table-qualified columns, followed in words by which rows it counts, \
for example "SUM(order_items.quantity * order_items.unit_price * (1 - order_items.discount_pct \
/ 100.0)) over orders whose status is not 'Cancelled'". Apply discounts when the data has them.
  - Leave out rows that did not go through (see "Statuses" after the tables, when listed) \
unless the term is about those rows.
  - Revenue, sales and spend are the same money: spend is revenue per customer, with the same \
formula. Shipping, tax and fees are separate amounts, not part of it. It comes from line-item \
prices when the data has them; payments are only for money collected or received.
  - aliases: everyday words people use for the same measure, in every form they write them \
(make, made, makes; sell, sold, selling; spend, spent; buy, bought), such as "sales", \
"top-selling", "earned" or "income". Give each word to one term only.
  Define each term once, with one meaning.
- examples: five questions a business user might ask that this data can answer.
- currency: the ISO 4217 code of the money amounts (such as INR, USD, EUR or GBP), judged from \
the data: place names, addresses, phone numbers, price levels. Leave it empty when the data has no \
money amounts or you cannot tell.

Base everything on the tables and rows shown. Do not invent tables or columns."""


class ColumnDraft(BaseModel):
    column: str
    note: str


class TableDraft(BaseModel):
    table: str
    description: str = ""
    columns: list[ColumnDraft] = Field(default_factory=list)


class TermDraft(BaseModel):
    term: str
    definition: str
    aliases: list[str] = Field(default_factory=list, description="other words for the term")
    sql: str = Field(default="", description="the formula, for measures")


class NotesDraft(BaseModel):
    name: str = Field(default="", description="a short title for the whole database")
    description: str = Field(description="what the data is about")
    tables: list[TableDraft] = Field(default_factory=list)
    glossary: list[TermDraft] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list, description="example questions")
    currency: str = Field(default="", description="ISO 4217 code of the money amounts, or empty")


def empty_notes() -> dict[str, Any]:
    return {
        "description": "",
        "today": None,
        "currency": None,
        "examples": [],
        "tables": {},
        "glossary": [],
    }


def notes_from_docs(text: str | None) -> dict[str, Any]:
    """The editable notes stored in a docs file's text (empty notes for no text)."""
    notes = empty_notes()
    if not text:
        return notes
    data = tomllib.loads(text)
    database = data.get("database", {})
    today = database.get("today")
    notes["description"] = database.get("description", "")
    notes["today"] = today.isoformat() if isinstance(today, date) else today
    notes["currency"] = database.get("currency") or None
    notes["examples"] = list(database.get("examples", []))
    notes["tables"] = {
        table: {
            "description": info.get("description", ""),
            "columns": dict(info.get("columns", {})),
        }
        for table, info in data.get("tables", {}).items()
    }
    notes["glossary"] = [
        {
            "term": entry.get("term", ""),
            "definition": entry.get("definition", ""),
            "aliases": list(entry.get("aliases", [])),
            "sql": entry.get("sql", ""),
            "options": list(entry.get("options", [])),
        }
        for entry in data.get("glossary", [])
    ]
    return notes


def docs_from_notes(notes: dict[str, Any]) -> dict[str, Any]:
    """The docs structure for `notes`, leaving out everything empty."""

    def text(value: Any) -> str:
        return str(value or "").strip()

    def texts(values: Any) -> list[str]:
        return [t for t in (text(v) for v in values or []) if t]

    database: dict[str, Any] = {}
    if description := text(notes.get("description")):
        database["description"] = description
    if today := text(notes.get("today")):
        database["today"] = today
    if currency := text(notes.get("currency")).upper():
        database["currency"] = currency
    if examples := texts(notes.get("examples")):
        database["examples"] = examples

    tables: dict[str, Any] = {}
    for table, info in (notes.get("tables") or {}).items():
        entry: dict[str, Any] = {}
        if description := text(info.get("description")):
            entry["description"] = description
        columns = {c: text(n) for c, n in (info.get("columns") or {}).items() if text(n)}
        if columns:
            entry["columns"] = columns
        if entry:
            tables[table] = entry

    glossary = []
    for term in notes.get("glossary") or []:
        name = text(term.get("term"))
        if not name:
            continue
        entry = {"term": name, "definition": text(term.get("definition"))}
        if aliases := texts(term.get("aliases")):
            entry["aliases"] = aliases
        if sql := text(term.get("sql")):
            entry["sql"] = sql
        if options := texts(term.get("options")):
            entry["options"] = options
        glossary.append(entry)

    data: dict[str, Any] = {}
    if database:
        data["database"] = database
    if tables:
        data["tables"] = tables
    if glossary:
        data["glossary"] = glossary
    return data


def build_draft_messages(
    schema: Schema, non_events: Sequence[NonEventColumn] = ()
) -> list[SystemMessage | HumanMessage]:
    rendered = render_schema(schema)
    if len(rendered) > MAX_SCHEMA_CHARS:
        rendered = rendered[:MAX_SCHEMA_CHARS] + "\n/* (more tables not shown) */"
    text = f"Database:\n\n{rendered}"
    if non_events:
        listed = "\n".join(f"- {c.name}: {c.listed()}" for c in non_events)
        text += f"\n\nStatuses whose rows did not go through:\n{listed}"
    return [SystemMessage(DRAFT_SYSTEM_PROMPT), HumanMessage(text)]


def parse_draft(raw: Any, schema: Schema) -> dict[str, Any] | None:
    """Editable notes from the model's draft, keeping only tables and columns that exist, plus
    its suggested `name` for the database."""
    if isinstance(raw, dict):
        raw = NotesDraft.model_validate(raw)
    if not isinstance(raw, NotesDraft):
        return None

    def tidy(value: str) -> str:
        return " ".join(value.split())

    notes = empty_notes()
    notes["description"] = tidy(raw.description)
    notes["name"] = _short_name(raw.name)
    currency = tidy(raw.currency).upper()
    notes["currency"] = currency if CURRENCY_CODE.fullmatch(currency) else None
    for drafted in raw.tables:
        table = schema.table(drafted.table)
        if table is None:
            continue
        names = {c.name.lower(): c.name for c in table.columns}
        columns = {
            names[c.column.lower()]: tidy(c.note)
            for c in drafted.columns
            if c.column.lower() in names and tidy(c.note)
        }
        notes["tables"][table.name] = {"description": tidy(drafted.description), "columns": columns}
    terms = [t for t in raw.glossary if tidy(t.term) and tidy(t.definition)][:MAX_TERMS]
    taken = {tidy(t.term).lower() for t in terms}  # a word names one term only
    notes["glossary"] = []
    for t in terms:
        aliases = []
        for alias in map(tidy, t.aliases):
            if alias and len(alias) <= MAX_ALIAS_CHARS and alias.lower() not in taken:
                taken.add(alias.lower())
                aliases.append(alias)
        sql = t.sql.strip()
        notes["glossary"].append(
            {
                "term": tidy(t.term),
                "definition": tidy(t.definition),
                "aliases": aliases[:MAX_ALIASES],
                # A cut-off formula would mislead more than none at all.
                "sql": sql if len(sql) <= MAX_SQL_CHARS else "",
                "options": [],
            }
        )
    notes["examples"] = [tidy(q) for q in raw.examples if tidy(q)][:MAX_EXAMPLES]
    return notes


def _short_name(text: str) -> str:
    """The drafted name, tidied: no surrounding quotes or full stop, cut at a word boundary."""
    quotes = "\"'\u201c\u201d\u2018\u2019 "  # straight and curly quotes, and spaces
    name = " ".join(text.split()).strip(quotes).rstrip(".").strip()
    if len(name) > MAX_NAME_CHARS:
        name = name[:MAX_NAME_CHARS].rsplit(" ", 1)[0]
    return name


def draft_notes(
    llm: Any, schema: Schema, non_events: Sequence[NonEventColumn] = ()
) -> dict[str, Any] | None:
    """Ask the model for a first draft of the notes (None when its reply is unusable).
    `non_events` are status columns whose rows did not go through, so measures leave them out."""
    raw = llm.with_structured_output(NotesDraft).invoke(build_draft_messages(schema, non_events))
    return parse_draft(raw, schema)


def default_today(notes: dict[str, Any], last: date | None, now: date) -> dict[str, Any]:
    """Notes whose `today` is the last date in the data (`last`), when nobody chose one and the data
    ended more than `STALE_AFTER_DAYS` before `now`. Data that ends in December 2025 answers "last
    month" for December 2025, not for a month it has nothing about. Current data keeps the real
    date."""
    if notes.get("today") or last is None or (now - last).days <= STALE_AFTER_DAYS:
        return notes
    return {**notes, "today": last.isoformat()}


def add_status_notes(notes: dict[str, Any], non_events: Sequence[NonEventColumn]) -> dict[str, Any]:
    """`notes` with a note on each status column whose rows did not go through: which rows to
    leave out of totals. A column with no note also gets its values listed; an existing note keeps
    its text, with the sentence added once. Returns new notes; `notes` is not changed."""
    tables = {name: dict(info) for name, info in notes.get("tables", {}).items()}
    for column in non_events:
        info = tables.setdefault(column.table, {"description": "", "columns": {}})
        columns = dict(info.get("columns", {}))
        sentence = column.note()
        current = columns.get(column.column, "").strip()
        if sentence in current:
            continue
        if not current:
            values = ", ".join(sorted((*column.non_events, *column.others)))
            current = f"Values: {values}"
        current = current.rstrip(". ")
        room = MAX_COLUMN_NOTE - len(sentence) - 2
        if len(current) > room:
            current = current[: max(room - 1, 0)].rstrip() + "\u2026"
        columns[column.column] = f"{current}. {sentence}" if room > 1 else sentence
        info["columns"] = columns
        tables[column.table] = info
    return {**notes, "tables": tables}


def _readable(name: str) -> str:
    return " ".join(name.replace("_", " ").split())


def basic_notes(schema: Schema) -> dict[str, Any]:
    """Notes without the model: the tables named, and a count question for each of the first few."""
    names = [t.name for t in schema.tables]
    shown = ", ".join(names[:6]) + (f" and {len(names) - 6} more" if len(names) > 6 else "")
    notes = empty_notes()
    notes["description"] = f"{len(names)} {'table' if len(names) == 1 else 'tables'}: {shown}."
    notes["examples"] = [f"How many {_readable(n)} are there?" for n in names[:MAX_EXAMPLES]]
    return notes


def merge_generated(current: dict[str, Any], generated: dict[str, Any]) -> dict[str, Any]:
    """Generated notes over the current ones: the description and examples are replaced, while
    table notes and definitions someone already wrote stay, with the generated ones filling gaps."""
    merged = {**current, "description": generated["description"] or current["description"]}
    merged["currency"] = current.get("currency") or generated.get("currency")
    merged["examples"] = generated["examples"] or current["examples"]
    tables = {name: dict(info) for name, info in current["tables"].items()}
    for name, info in generated["tables"].items():
        mine = tables.setdefault(name, {"description": "", "columns": {}})
        mine["description"] = mine.get("description") or info["description"]
        mine["columns"] = {**info["columns"], **mine.get("columns", {})}
    merged["tables"] = tables
    known = {g["term"].lower() for g in current["glossary"]}
    merged["glossary"] = [
        *current["glossary"],
        *(g for g in generated["glossary"] if g["term"].lower() not in known),
    ][:MAX_TERMS]
    return merged
