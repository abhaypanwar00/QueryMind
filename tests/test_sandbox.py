from pathlib import Path

import pytest

from querymind.sandbox import SQLExecutionError, execute_readonly, format_table


def test_returns_columns_and_rows(shop_db: Path) -> None:
    result = execute_readonly(shop_db, "SELECT name, city FROM customers ORDER BY id")
    assert result.columns == ("name", "city")
    assert result.rows == [("Ada", "Leeds"), ("Grace", None), ("Alan", "Bath")]
    assert not result.truncated


def test_caps_rows_and_flags_truncation(shop_db: Path) -> None:
    result = execute_readonly(shop_db, "SELECT id FROM customers ORDER BY id", max_rows=2)
    assert result.rows == [(1,), (2,)]
    assert result.truncated
    assert len(execute_readonly(shop_db, "SELECT id FROM customers", max_rows=None).rows) == 3


def test_allows_joins_subqueries_functions_and_recursive_ctes(shop_db: Path) -> None:
    sql = """
        WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n WHERE x < 2)
        SELECT upper(c.name), (SELECT SUM(amount) FROM "order lines" o WHERE o.customer_id = c.id)
        FROM customers c JOIN n ON n.x = c.id ORDER BY c.id
    """
    assert execute_readonly(shop_db, sql).rows == [("ADA", 15.0), ("GRACE", 20.0)]


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM customers",
        "UPDATE customers SET name = 'x'",
        "INSERT INTO customers VALUES (9, 'x', 'y')",
        "DROP TABLE customers",
        "CREATE TEMP TABLE t (x)",
        "ATTACH DATABASE 'other.sqlite' AS other",
        "PRAGMA table_info(customers)",
    ],
)
def test_rejects_anything_but_reading(shop_db: Path, sql: str) -> None:
    with pytest.raises(SQLExecutionError, match="read-only"):
        execute_readonly(shop_db, sql)
    assert len(execute_readonly(shop_db, "SELECT * FROM customers").rows) == 3


def test_rejects_multiple_statements(shop_db: Path) -> None:
    with pytest.raises(SQLExecutionError, match="one statement"):
        execute_readonly(shop_db, "SELECT 1; DELETE FROM customers")


def test_times_out_runaway_queries(shop_db: Path) -> None:
    sql = "WITH RECURSIVE n(x) AS (SELECT 1 UNION ALL SELECT x + 1 FROM n) SELECT COUNT(*) FROM n"
    with pytest.raises(SQLExecutionError, match="timed out"):
        execute_readonly(shop_db, sql, timeout_s=0.2)


def test_reports_sql_errors_and_missing_databases(shop_db: Path, tmp_path: Path) -> None:
    with pytest.raises(SQLExecutionError, match="no such column: nope"):
        execute_readonly(shop_db, "SELECT nope FROM customers")
    with pytest.raises(SQLExecutionError, match="database not found"):
        execute_readonly(tmp_path / "absent.sqlite", "SELECT 1")
    assert not (tmp_path / "absent.sqlite").exists()


def test_format_table_aligns_and_truncates() -> None:
    text = format_table(["id", "name"], [(1, None), (22, "x" * 50)], max_width=10)
    assert text.splitlines() == ["id  name", "--  ----------", "1   NULL", "22  xxxxxxxxx…"]


def test_format_table_hides_float_noise() -> None:
    text = format_table(["v"], [(128116.84000000001,), (0.1,), (2.0,)])
    assert text.splitlines()[2:] == ["128116.84", "0.1", "2"]


def test_connections_do_not_trust_functions_inside_the_file(shop_db: Path) -> None:
    from querymind.sandbox import connect_readonly

    conn = connect_readonly(shop_db)
    try:
        assert conn.execute("PRAGMA trusted_schema").fetchone()[0] == 0
    finally:
        conn.close()
