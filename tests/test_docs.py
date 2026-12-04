from datetime import date
from pathlib import Path

import pytest

from querymind.config import ConfigError
from querymind.docs import (
    docs_path_for,
    load_docs,
    mentioned_terms,
    parse_docs,
    render_glossary,
    unresolved_ambiguities,
)
from querymind.schema import load_schema, render_schema

DOCS = {
    "database": {"description": "Shop", "today": "2026-10-01", "examples": ["Revenue by month?"]},
    "tables": {
        "customers": {"description": "People who signed up.", "columns": {"city": "May be NULL."}}
    },
    "glossary": [
        {"term": "gross revenue", "definition": "Before discounts.", "sql": "SUM(amount)"},
        {"term": "net revenue", "definition": "After discounts.", "aliases": ["net sales"]},
        {
            "term": "revenue",
            "definition": "Gross or net.",
            "options": ["gross revenue", "net revenue"],
        },
    ],
}


def test_parse_docs_reads_tables_columns_and_glossary() -> None:
    docs = parse_docs(DOCS)
    assert docs.today == date(2026, 10, 1)
    assert docs.examples == ("Revenue by month?",)
    assert docs.tables == {"customers": "People who signed up."}
    assert docs.columns == {("customers", "city"): "May be NULL."}
    revenue = docs.term("Revenue")
    assert revenue is not None and revenue.ambiguous
    assert docs.term("net sales") is docs.term("net revenue")


def test_options_must_name_glossary_terms() -> None:
    bad = {"glossary": [{"term": "revenue", "definition": "x", "options": ["profit"]}]}
    with pytest.raises(ConfigError, match="'profit'"):
        parse_docs(bad)
    with pytest.raises(ConfigError, match="term and a definition"):
        parse_docs({"glossary": [{"term": "x"}]})


def test_longer_terms_hide_the_terms_inside_them() -> None:
    docs = parse_docs(DOCS)
    assert [t.term for t in mentioned_terms(docs, "Net revenue by month")] == ["net revenue"]
    assert [t.term for t in mentioned_terms(docs, "Revenue by month")] == ["revenue"]
    assert [t.term for t in mentioned_terms(docs, "net sales vs gross revenue")] == [
        "net revenue",
        "gross revenue",
    ]


def test_ambiguous_term_is_resolved_by_naming_one_of_its_options() -> None:
    docs = parse_docs(DOCS)
    assert [t.term for t in unresolved_ambiguities(docs, "Revenue in 2025?")] == ["revenue"]
    clarified = "Revenue in 2025?\nClarifications from the user:\n- net revenue"
    assert unresolved_ambiguities(docs, clarified) == []


def test_render_glossary_skips_ambiguous_terms() -> None:
    docs = parse_docs(DOCS)
    text = render_glossary(mentioned_terms(docs, "gross revenue and revenue"))
    assert text == "- gross revenue: Before discounts. Compute as: SUM(amount)"


def test_load_docs_reads_the_file_beside_the_database(shop_db: Path) -> None:
    assert load_docs(shop_db).glossary == ()  # no docs file: empty docs
    docs_path_for(shop_db).write_text(
        '[tables.customers]\ndescription = "Buyers."\ncolumns = { city = "Home city." }\n'
    )
    docs = load_docs(shop_db)
    text = render_schema(load_schema(shop_db), ["customers"], docs)
    assert "/* Notes on customers:\n  Buyers.\n  city: Home city.\n*/" in text
    docs_path_for(shop_db).write_text("not = [valid")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_docs(shop_db)


def test_demo_docs_are_valid(tmp_path: Path) -> None:
    from querymind.demo_db import write_demo_docs

    db = tmp_path / "retail.sqlite"
    db.touch()
    write_demo_docs(db)
    docs = load_docs(db)
    assert docs.today == date(2026, 10, 1)
    assert {t.term for t in docs.glossary if t.ambiguous} == {"revenue", "new customers"}
    assert len(docs.examples) == 4


def test_demo_docs_define_units_sold_in_everyday_words(tmp_path: Path) -> None:
    from querymind.demo_db import write_demo_docs

    db = tmp_path / "retail.sqlite"
    db.touch()
    write_demo_docs(db)
    docs = load_docs(db)
    for question in (
        "Top 10 products that sold most",
        "Best-selling products in 2025",
        "Which category sells the most?",
        "Top selling brands last quarter",
        "Units sold by month",
        "Quantity sold per product",
    ):
        assert "units sold" in [t.term for t in mentioned_terms(docs, question)], question
    assert [t.term for t in mentioned_terms(docs, "Net units sold by product")] == [
        "net units sold"
    ]
    units = docs.term("units sold")
    assert units is not None
    assert "not cancelled" in units.definition and "not subtracted" in units.definition


def test_parse_docs_reads_the_currency_and_refuses_anything_but_a_code() -> None:
    assert parse_docs({"database": {"currency": "inr"}}).currency == "INR"
    assert parse_docs({}).currency == ""
    with pytest.raises(ConfigError, match="currency"):
        parse_docs({"database": {"currency": "rupees"}})
