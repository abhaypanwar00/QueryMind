from pathlib import Path

from querymind.schema import load_schema, quote_identifier, render_schema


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


def test_render_schema_explains_how_to_roll_up_a_self_referencing_table(tmp_path: Path) -> None:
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
    text = render_schema(load_schema(path))
    categories, products = text.split("CREATE TABLE products")
    assert "Hierarchy: categories.parent_id points to another categories row" in categories
    assert "COALESCE" in categories and "LEFT JOIN" in categories
    assert "no rows under it" in categories
    assert "Hierarchy" not in products


def test_render_schema_has_no_hierarchy_hint_without_a_self_reference(shop_db: Path) -> None:
    assert "Hierarchy" not in render_schema(load_schema(shop_db))


def test_render_links_lists_how_the_tables_connect(shop_db: Path) -> None:
    from querymind.schema import render_links

    assert render_links(load_schema(shop_db)) == '- "order lines".customer_id → customers.id'
