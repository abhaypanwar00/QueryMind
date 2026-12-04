from pathlib import Path

import pytest

from querymind.schema import (
    asks_for_top_level,
    load_schema,
    quote_identifier,
    render_schema,
)


def test_load_schema_reads_tables_columns_and_foreign_keys(shop_db: Path) -> None:
    schema = load_schema(shop_db)
    assert [t.name for t in schema.tables] == ["customers", "order lines"]
    customers = schema.table("CUSTOMERS")
    assert customers is not None
    assert [(c.name, c.type, c.primary_key, c.not_null) for c in customers.columns] == [
        ("id", "INTEGER", True, False),
        ("name", "TEXT", False, True),
        ("city", "TEXT", False, False),
    ]
    lines = schema.table("order lines")
    assert lines is not None
    assert [(fk.column, fk.ref_table, fk.ref_column) for fk in lines.foreign_keys] == [
        ("customer_id", "customers", "id")
    ]
    assert len(lines.sample_rows) == 3
    assert schema.table("missing") is None


def test_render_schema_shows_ddl_and_shortened_examples(shop_db: Path) -> None:
    text = render_schema(load_schema(shop_db, sample_rows=3))
    assert 'CREATE TABLE "order lines"' in text
    assert "Example rows from customers (id, name, city):" in text
    assert "(2, 'Grace', NULL)" in text
    assert "..." in text  # the 101-character note is shortened
    assert max(len(line) for line in text.splitlines()) < 120


def test_render_schema_can_limit_tables_and_skip_samples(shop_db: Path) -> None:
    text = render_schema(load_schema(shop_db, sample_rows=0), tables=["customers"])
    assert text.startswith("CREATE TABLE customers")
    assert "order lines" not in text
    assert "Example rows" not in text


def test_quote_identifier_escapes_quotes() -> None:
    assert quote_identifier('a "b"') == '"a ""b"""'


def _tree_db(tmp_path: Path) -> Path:
    import sqlite3
    from contextlib import closing

    path = tmp_path / "tree.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE categories (
                id INTEGER PRIMARY KEY,
                name TEXT,
                parent_id INTEGER REFERENCES categories(id)
            );
            CREATE TABLE products (
                id INTEGER PRIMARY KEY, category_id INTEGER REFERENCES categories(id)
            );
            """
        )
    return path


def test_render_schema_explains_how_to_roll_up_when_the_question_asks_for_the_top_level(
    tmp_path: Path,
) -> None:
    question = "Total revenue of each top-level category, including all of its sub-categories?"
    text = render_schema(load_schema(_tree_db(tmp_path)), question=question)
    categories, products = text.split("CREATE TABLE products")
    assert "Hierarchy: categories.parent_id points to another categories row" in categories
    assert "COALESCE" in categories and "LEFT JOIN" in categories
    assert "no rows under it" in categories
    assert "Hierarchy" not in products


@pytest.mark.parametrize(
    "question",
    [
        None,  # benchmark prompts stay as they are
        "What was the total revenue for each product category in 2025?",
        "Which category sold the most units?",
    ],
)
def test_render_schema_leaves_the_hierarchy_hint_out_unless_the_question_rolls_up(
    tmp_path: Path, question: str | None
) -> None:
    assert "Hierarchy" not in render_schema(load_schema(_tree_db(tmp_path)), question=question)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Revenue by top-level category", True),
        ("Revenue for each top level category", True),
        ("Sales per main category including subcategories", True),
        ("Revenue of each parent category", True),
        ("Roll up revenue to the department above", True),
        ("Revenue for each product category in 2025", False),
        ("Top 5 categories by revenue", False),
        ("Which is the main store in Delhi?", False),
    ],
)
def test_asks_for_top_level(question: str, expected: bool) -> None:
    assert asks_for_top_level(question) is expected


def test_render_schema_has_no_hierarchy_hint_without_a_self_reference(shop_db: Path) -> None:
    assert "Hierarchy" not in render_schema(load_schema(shop_db))


def test_render_links_lists_how_the_tables_connect(shop_db: Path) -> None:
    from querymind.schema import render_links

    assert render_links(load_schema(shop_db)) == '- "order lines".customer_id → customers.id'


def test_load_schema_marks_columns_no_two_rows_share(tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    path = tmp_path / "returns.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE returns (
                return_id INTEGER PRIMARY KEY,
                order_item_id INTEGER NOT NULL UNIQUE,
                code TEXT,
                store_id INTEGER,
                day TEXT,
                UNIQUE (store_id, day)
            );
            CREATE UNIQUE INDEX returns_code ON returns (code);
            CREATE UNIQUE INDEX returns_open ON returns (day) WHERE code IS NULL;
            CREATE TABLE pairs (a INTEGER, b INTEGER, PRIMARY KEY (a, b));
            """
        )
    schema = load_schema(path)
    returns, pairs = schema.table("returns"), schema.table("pairs")
    assert returns is not None and pairs is not None
    assert {c.name: c.unique for c in returns.columns} == {
        "return_id": True,  # the only primary key column
        "order_item_id": True,  # UNIQUE on the column
        "code": True,  # a unique index on it alone
        "store_id": False,  # unique only together with day
        "day": False,  # unique only among some rows (a partial index)
    }
    assert {c.name: c.unique for c in pairs.columns} == {"a": False, "b": False}
