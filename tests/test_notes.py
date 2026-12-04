import tomllib
from datetime import date, timedelta
from pathlib import Path

import pytest

from querymind.config import ConfigError
from querymind.docs import dump_docs, parse_docs
from querymind.nonevents import NonEventColumn
from querymind.notes import (
    MAX_ALIASES,
    MAX_COLUMN_NOTE,
    STALE_AFTER_DAYS,
    NotesDraft,
    add_status_notes,
    build_draft_messages,
    default_today,
    docs_from_notes,
    notes_from_docs,
    parse_draft,
)
from querymind.schema import load_schema

NOTES = {
    "description": 'Orders from the "web" shop.\nOne row per line.',
    "today": "2026-10-01",
    "currency": "EUR",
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
            "currency": None,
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


ORDER_STATUS = NonEventColumn("orders", "status", ("Cancelled",), ("Delivered", "Shipped"))
PAYMENT_STATUS = NonEventColumn("payments", "payment_status", ("Failed",), ("Completed",))


def test_draft_prompt_names_rows_that_did_not_happen_and_asks_for_metric_sql(
    shop_db: Path,
) -> None:
    system, human = build_draft_messages(load_schema(shop_db), [ORDER_STATUS, PAYMENT_STATUS])
    assert "sql" in system.content and "aliases" in system.content
    assert "spend is revenue per customer, with the same formula" in system.content
    assert "Shipping, tax and fees are separate" in system.content
    assert "make, made, makes" in system.content  # aliases in every form people write them
    assert "orders.status: 'Cancelled'" in human.content
    assert "payments.payment_status: 'Failed'" in human.content
    _, plain = build_draft_messages(load_schema(shop_db))
    assert "did not go through" not in plain.content


def test_drafts_keep_metric_sql_and_unique_aliases(shop_db: Path) -> None:
    draft = NotesDraft.model_validate(
        {
            "description": "A shop.",
            "glossary": [
                {
                    "term": "revenue",
                    "definition": "Line sales, cancelled orders left out",
                    "sql": ' SUM("order lines".amount) ',
                    "aliases": ["sales", "Revenue", "sold", "SALES", " "]
                    + [f"word {i}" for i in range(12)],
                },
                {"term": "units", "definition": "Units ordered", "aliases": ["sold", "volume"]},
                {"term": "huge", "definition": "Too long to keep", "sql": "x" * 2001},
            ],
        }
    )
    glossary = parse_draft(draft, load_schema(shop_db))["glossary"]
    revenue, units, huge = glossary
    assert revenue["sql"] == 'SUM("order lines".amount)'
    assert revenue["aliases"][:2] == ["sales", "sold"]  # no repeats, not the term itself
    assert len(revenue["aliases"]) == MAX_ALIASES
    assert units["aliases"] == ["volume"]  # "sold" already belongs to revenue
    assert huge["sql"] == ""  # a cut-off formula would mislead: dropped instead


def test_status_notes_fill_gaps_and_extend_drafted_notes_but_keep_them_once() -> None:
    notes = {
        "description": "",
        "today": None,
        "examples": [],
        "glossary": [],
        "tables": {"orders": {"description": "Orders", "columns": {"status": "Order state"}}},
    }
    noted = add_status_notes(notes, [ORDER_STATUS, PAYMENT_STATUS])
    status = noted["tables"]["orders"]["columns"]["status"]
    assert status.startswith("Order state. Rows marked 'Cancelled'")
    payments = noted["tables"]["payments"]["columns"]["payment_status"]
    assert payments.startswith("Values: Completed, Failed. Rows marked 'Failed'")
    assert notes["tables"]["orders"]["columns"]["status"] == "Order state"  # not changed in place
    assert add_status_notes(noted, [ORDER_STATUS, PAYMENT_STATUS]) == noted  # drafting twice
    long = add_status_notes(
        {**notes, "tables": {"orders": {"description": "", "columns": {"status": "x" * 490}}}},
        [ORDER_STATUS],
    )
    assert len(long["tables"]["orders"]["columns"]["status"]) <= MAX_COLUMN_NOTE
    assert ORDER_STATUS.note() in long["tables"]["orders"]["columns"]["status"]


def test_default_today_is_the_last_date_of_data_that_ended_a_while_ago() -> None:
    now = date(2026, 12, 4)
    notes = {"description": "", "today": None, "examples": [], "tables": {}, "glossary": []}

    dated = default_today(notes, date(2025, 12, 31), now)
    assert dated["today"] == "2025-12-31"
    assert notes["today"] is None  # the input is left as it was

    recent = now - timedelta(days=STALE_AFTER_DAYS)
    assert default_today(notes, recent, now)["today"] is None  # current data: today is today
    assert default_today(notes, None, now)["today"] is None  # no dates in the data
    assert default_today(notes, date(2027, 1, 1), now)["today"] is None  # dates ahead of now
    chosen = {**notes, "today": "2025-06-30"}
    assert default_today(chosen, date(2025, 12, 31), now)["today"] == "2025-06-30"  # kept


@pytest.mark.parametrize(
    ("drafted", "kept"), [("INR", "INR"), ("usd", "USD"), ("rupees", None), ("", None)]
)
def test_the_draft_keeps_a_currency_code_and_nothing_else(drafted: str, kept: str | None) -> None:
    from querymind.notes import parse_draft

    raw = {"description": "Shop", "currency": drafted}
    notes = parse_draft(raw, load_schema_of_nothing())
    assert notes is not None and notes["currency"] == kept


def load_schema_of_nothing():  # a schema with no tables: only the database-wide fields matter
    from querymind.schema import Schema

    return Schema(())


def test_a_currency_someone_chose_is_kept_when_notes_are_drafted_again() -> None:
    from querymind.notes import empty_notes, merge_generated

    drafted = {**empty_notes(), "currency": "INR"}
    assert merge_generated(empty_notes(), drafted)["currency"] == "INR"
    assert merge_generated({**empty_notes(), "currency": "EUR"}, drafted)["currency"] == "EUR"


def test_the_draft_prompt_asks_for_the_currency() -> None:
    from querymind.notes import DRAFT_SYSTEM_PROMPT

    assert "currency" in DRAFT_SYSTEM_PROMPT and "ISO" in DRAFT_SYSTEM_PROMPT
