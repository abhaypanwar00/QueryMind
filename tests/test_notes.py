import tomllib
from pathlib import Path

import pytest

from querymind.config import ConfigError
from querymind.docs import dump_docs, parse_docs
from querymind.notes import (
    NotesDraft,
    build_draft_messages,
    docs_from_notes,
    notes_from_docs,
    parse_draft,
)
from querymind.schema import load_schema

NOTES = {
    "description": 'Orders from the "web" shop.\nOne row per line.',
    "today": "2026-10-01",
    "examples": ["Top customers by spend?", "Orders per month in 2025"],
    "tables": {
        "customers": {"description": "People who ordered", "columns": {"city": "Home town"}},
        "order lines": {"description": "", "columns": {"amount": "In euros, before tax"}},
    },
    "glossary": [
        {
            "term": "spend",
            "definition": "Total amount ordered",
            "aliases": ["revenue"],
            "sql": 'SUM("order lines".amount)',
            "options": [],
        },
        {
            "term": "Ünïcode ✓",
            "definition": "Tabs\tand \\ backslashes",
            "aliases": [],
            "sql": "",
            "options": [],
        },
    ],
}


def test_notes_round_trip_through_toml() -> None:
    text = dump_docs(docs_from_notes(NOTES))
    assert notes_from_docs(text) == NOTES
    docs = parse_docs(tomllib.loads(text))
    assert docs.columns[("order lines", "amount")] == "In euros, before tax"
    assert docs.term("revenue").term == "spend"
    assert (
        notes_from_docs(None)
        == notes_from_docs("")
        == {
            "description": "",
            "today": None,
            "examples": [],
            "tables": {},
            "glossary": [],
        }
    )


def test_empty_notes_drop_out_of_the_file() -> None:
    data = docs_from_notes({"tables": {"customers": {"description": "", "columns": {"city": " "}}}})
    assert data == {}
    assert dump_docs(data) == ""


def test_glossary_options_must_name_terms() -> None:
    notes = {"glossary": [{"term": "revenue", "definition": "d", "options": ["net revenue"]}]}
    with pytest.raises(ConfigError, match="not a term"):
        parse_docs(tomllib.loads(dump_docs(docs_from_notes(notes))))


def test_draft_prompt_shows_tables_and_example_rows(shop_db: Path) -> None:
    system, human = build_draft_messages(load_schema(shop_db))
    assert "glossary" in system.content
    assert 'CREATE TABLE "order lines"' in human.content and "'Leeds'" in human.content


def test_drafts_keep_only_real_tables_and_columns(shop_db: Path) -> None:
    draft = NotesDraft.model_validate(
        {
            "description": "  A small shop. ",
            "tables": [
                {
                    "table": "Customers",
                    "description": "People",
                    "columns": [
                        {"column": "CITY", "note": "Town"},
                        {"column": "made_up", "note": "x"},
                    ],
                },
                {"table": "ghosts", "description": "Not real", "columns": []},
            ],
            "glossary": [
                {"term": "spend", "definition": "Money spent"},
                {"term": " ", "definition": ""},
            ],
            "examples": [f"Question {i}?" for i in range(9)],
        }
    )
    notes = parse_draft(draft, load_schema(shop_db))
    assert notes["description"] == "A small shop."
    assert notes["tables"] == {"customers": {"description": "People", "columns": {"city": "Town"}}}
    assert [g["term"] for g in notes["glossary"]] == ["spend"]
    assert len(notes["examples"]) == 5
    assert parse_draft(None, load_schema(shop_db)) is None


def test_basic_notes_describe_the_tables_without_the_model() -> None:
    from querymind.notes import basic_notes
    from querymind.schema import Column, Schema, Table

    def table(name: str) -> Table:
        return Table(name, (Column("id", "INTEGER", True, True),), (), "", ())

    schema = Schema((table("order_items"), table("customers"), table("orders")))
    notes = basic_notes(schema)
    assert notes["description"] == "3 tables: order_items, customers, orders."
    assert notes["examples"] == [
        "How many order items are there?",
        "How many customers are there?",
        "How many orders are there?",
    ]
    many = basic_notes(Schema(tuple(table(f"t{i}") for i in range(9))))
    assert many["description"] == "9 tables: t0, t1, t2, t3, t4, t5 and 3 more."
    assert len(many["examples"]) == 5


def test_drafts_carry_a_short_name_for_the_database(shop_db: Path) -> None:
    schema = load_schema(shop_db)
    draft = NotesDraft.model_validate({"description": "A shop.", "name": ' "Shop  orders." '})
    assert parse_draft(draft, schema)["name"] == "Shop orders"
    long = NotesDraft.model_validate({"description": "A shop.", "name": "word " * 40})
    assert len(parse_draft(long, schema)["name"]) <= 60
    assert parse_draft(NotesDraft.model_validate({"description": "A shop."}), schema)["name"] == ""
