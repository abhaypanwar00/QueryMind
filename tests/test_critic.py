from pathlib import Path

import pytest

from querymind.critic import (
    Review,
    build_review_messages,
    parse_review,
    referenced_tables,
    result_issues,
    result_preview,
    result_warnings,
    static_issues,
)
from querymind.sandbox import QueryResult
from querymind.schema import Schema, load_schema


@pytest.fixture
def schema(shop_db: Path) -> Schema:
    return load_schema(shop_db, sample_rows=0)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT name, city FROM customers",
        "SELECT NAME FROM Customers",  # SQLite names are case-insensitive
        'SELECT c.name, SUM(o.amount) FROM customers c JOIN "order lines" o '
        "ON o.customer_id = c.id GROUP BY c.name",
        "SELECT `amount` FROM `order lines`",
        'WITH big AS (SELECT customer_id FROM "order lines" WHERE amount > 5) '
        "SELECT name FROM customers WHERE id IN (SELECT customer_id FROM big)",
        "SELECT x FROM (SELECT city AS x FROM customers) ORDER BY x",
        "SELECT city, COUNT(*) AS n FROM customers GROUP BY city ORDER BY n DESC",
        "SELECT name FROM customers WHERE city = 'Leeds'",
    ],
)
def test_valid_queries_pass(schema: Schema, sql: str) -> None:
    assert static_issues(sql, schema) == []


def test_unknown_table_lists_the_real_ones(schema: Schema) -> None:
    assert static_issues("SELECT * FROM customer", schema) == [
        "Table customer does not exist. Tables: customers, order lines."
    ]


def test_unknown_column_keeps_spelling_and_lists_columns(schema: Schema) -> None:
    [issue] = static_issues("SELECT Town FROM customers", schema)
    assert issue.startswith("Column Town does not exist")
    assert "customers(id, name, city)" in issue


def test_ambiguous_column_suggests_qualified_names(schema: Schema) -> None:
    sql = 'SELECT id FROM customers c JOIN "order lines" o ON o.customer_id = c.id'
    [issue] = static_issues(sql, schema)
    assert "ambiguous" in issue
    assert "customers.id or order lines.id" in issue


def test_double_quoted_text_value_gets_single_quote_fix(schema: Schema) -> None:
    [issue] = static_issues('SELECT name FROM customers WHERE city = "Leeds"', schema)
    assert "'Leeds'" in issue  # original capitalisation is kept


@pytest.mark.parametrize(
    "sql", ["DELETE FROM customers", "DROP TABLE customers", "PRAGMA table_info(customers)"]
)
def test_write_statements_are_rejected(schema: Schema, sql: str) -> None:
    assert static_issues(sql, schema) == ["Only read-only SELECT queries are allowed."]


def test_multiple_statements_are_rejected(schema: Schema) -> None:
    assert static_issues("SELECT 1; SELECT 2", schema) == ["Write exactly one SQL statement."]


def test_syntax_errors_are_left_to_sqlite(schema: Schema) -> None:
    assert static_issues("SELEC name FROM", schema) == []


def test_referenced_tables_excludes_ctes() -> None:
    sql = "WITH t AS (SELECT * FROM Orders) SELECT * FROM t JOIN customers c ON 1 = 1"
    assert referenced_tables(sql) == {"orders", "customers"}
    assert referenced_tables("not sql at all (") == set()


@pytest.mark.parametrize(
    ("raw", "ok", "issues"),
    [
        (Review(ok=True), True, ()),
        (Review(ok=False, issues=["Filter on city.", " "]), False, ("Filter on city.",)),
        (Review(ok=False), True, ()),  # a rejection with no reason gives nothing to fix
        (Review(ok=True, issues=["minor nit"]), True, ()),
        ({"ok": False, "issues": ["Use DISTINCT."]}, False, ("Use DISTINCT.",)),
        (None, True, ()),
    ],
)
def test_parse_review(raw: object, ok: bool, issues: tuple[str, ...]) -> None:
    review = parse_review(raw)
    assert (review.ok, review.issues) == (ok, issues)


def test_result_preview_and_review_prompt() -> None:
    assert result_preview(QueryResult(("n",), [], False, 0.0)) == "The query returned no rows."
    result = QueryResult(("n",), [(i,) for i in range(8)], True, 0.0)
    preview = result_preview(result)
    assert preview.endswith("(8+ rows in total)")
    assert "\n5\n" not in preview  # only the first 5 rows are shown

    _, human = build_review_messages("How many?", "hint", "CREATE TABLE t (n)", "SELECT n", result)
    assert "Question: How many?" in human.text
    assert "```sql\nSELECT n\n```" in human.text
    assert "Hints:\nhint" in human.text


def test_result_issues_flag_empty_and_all_null_results() -> None:
    assert result_issues(QueryResult(("a",), [(1,)], False, 0.0)) == []
    [empty] = result_issues(QueryResult(("a",), [], False, 0.0))
    assert "no rows" in empty
    [nulls] = result_issues(QueryResult(("a", "total"), [(1, None), (2, None)], False, 0.0))
    assert "total" in nulls and "a," not in nulls


def test_result_warnings_flag_duplicates_from_joins_only() -> None:
    rows = [("Ada", 1), ("Ada", 1), ("Alan", 2)]
    result = QueryResult(("name", "n"), rows, False, 0.0)
    join = "SELECT c.name, o.n FROM customers c JOIN orders o ON o.cid = c.id"
    [warning] = result_warnings(join, result)
    assert warning.startswith("1 row(s) are exact duplicates")
    assert result_warnings("SELECT name, n FROM customers", result) == []
    assert result_warnings(join.replace("SELECT", "SELECT DISTINCT"), result) == []
    assert result_warnings(join, QueryResult(("n",), [(1,), (2,)], False, 0.0)) == []
