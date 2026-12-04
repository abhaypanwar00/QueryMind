import pytest

from querymind.nonevents import NonEventColumn
from querymind.schema import Column, ForeignKey, Schema, Table
from querymind.status_check import STATUS_ISSUE, unfiltered_statuses


def _table(name: str, columns: list[tuple[str, str]], fks: tuple[ForeignKey, ...] = ()) -> Table:
    cols = tuple(Column(c, t, c == "id", c == "id") for c, t in columns)
    return Table(name, cols, fks, "", ())


SCHEMA = Schema(
    (
        _table("customers", [("id", "INTEGER"), ("name", "TEXT"), ("signup_date", "DATE")]),
        _table(
            "orders",
            [
                ("id", "INTEGER"),
                ("customer_id", "INTEGER"),
                ("store_id", "INTEGER"),
                ("status", "VARCHAR(12)"),
                ("order_date", "DATE"),
                ("shipping_cost", "DECIMAL(8,2)"),
            ],
        ),
        _table(
            "items",
            [("id", "INTEGER"), ("order_id", "INTEGER"), ("qty", "INTEGER"), ("price", "REAL")],
            (ForeignKey("order_id", "orders", "id"),),
        ),
        _table(
            "payments",
            [
                ("id", "INTEGER"),
                ("order_id", "INTEGER"),
                ("payment_status", "TEXT"),
                ("amount", "DECIMAL(10,2)"),
            ],
            (ForeignKey("order_id", "orders", "id"),),
        ),
    )
)
ORDERS = NonEventColumn("orders", "status", ("Cancelled",), ("Delivered", "Shipped"))
PAYMENTS = NonEventColumn("payments", "payment_status", ("Failed", "Refunded"), ("Completed",))
COLUMNS = [ORDERS, PAYMENTS]


def found(sql: str) -> list[str]:
    return [f.column.name for f in unfiltered_statuses(sql, SCHEMA, COLUMNS)]


def test_flags_revenue_over_items_with_orders_joined_but_not_filtered() -> None:
    sql = """
        SELECT o.store_id, SUM(i.qty * i.price) AS revenue
        FROM items i JOIN orders o ON o.id = i.order_id
        WHERE o.order_date >= '2025-01-01'
        GROUP BY o.store_id
    """
    assert found(sql) == ["orders.status"]


def test_flags_payments_summed_without_their_status_even_when_orders_are_filtered() -> None:
    sql = """
        SELECT c.name, SUM(p.amount) AS spent
        FROM customers c
        JOIN orders o ON o.customer_id = c.id
        JOIN payments p ON p.order_id = o.id
        WHERE o.status <> 'Cancelled'
        GROUP BY c.id, c.name ORDER BY spent DESC LIMIT 5
    """
    assert found(sql) == ["payments.payment_status"]


@pytest.mark.parametrize(
    "sql",
    [
        # filtered in WHERE
        "SELECT SUM(i.qty * i.price) FROM items i JOIN orders o ON o.id = i.order_id "
        "WHERE o.status <> 'Cancelled'",
        # filtered in the join condition
        "SELECT SUM(i.qty) FROM items i JOIN orders o "
        "ON o.id = i.order_id AND o.status IN ('Delivered', 'Shipped')",
        # filtered inside the total
        "SELECT SUM(CASE WHEN o.status = 'Cancelled' THEN 0 ELSE i.qty END) "
        "FROM items i JOIN orders o ON o.id = i.order_id",
        # split by status, so the rows are shown apart
        "SELECT o.status, SUM(i.qty) FROM items i JOIN orders o ON o.id = i.order_id "
        "GROUP BY o.status",
        # filtered in a CTE, summed outside it
        "WITH ok AS (SELECT o.id FROM orders o WHERE o.status <> 'Cancelled') "
        "SELECT SUM(i.qty) FROM items i JOIN ok ON ok.id = i.order_id",
        # counting rows, not adding up amounts: every order counts
        "SELECT o.store_id, COUNT(*) FROM orders o GROUP BY o.store_id",
        # averaging dates, not amounts
        "SELECT AVG(julianday(o.order_date) - julianday(c.signup_date)) "
        "FROM orders o JOIN customers c ON c.id = o.customer_id",
        # payments filtered to completed ones
        "SELECT SUM(p.amount) FROM payments p WHERE p.payment_status = 'Completed'",
        # an average over lines whose orders are not in the query: only totals look past
        "SELECT AVG(i.price) FROM items i",
        # payments have a status of their own, so their orders' status is not asked about
        "SELECT SUM(p.amount) FROM payments p WHERE p.payment_status = 'Completed'",
        # not one readable query
        "SELECT FROM WHERE",
    ],
)
def test_leaves_filtered_counted_and_unrelated_queries_alone(sql: str) -> None:
    assert found(sql) == []


def test_flags_a_total_of_lines_whose_orders_are_left_out_of_the_query() -> None:
    (finding,) = unfiltered_statuses(
        "SELECT SUM(i.qty * i.price) AS revenue FROM items i", SCHEMA, COLUMNS
    )
    assert finding.column.name == "orders.status" and finding.via == "items"
    assert "join orders" in finding.issue()
    assert "items rows of orders marked 'Cancelled'" in finding.warning()


def test_checks_each_select_on_its_own() -> None:
    sql = """
        WITH spend AS (
            SELECT o.customer_id, SUM(i.qty * i.price) AS total
            FROM orders o JOIN items i ON i.order_id = o.id
            GROUP BY o.customer_id
        )
        SELECT AVG(total) FROM spend
    """
    assert found(sql) == ["orders.status"]  # once, from the CTE; the outer AVG reads the CTE


def test_issue_and_warning_name_the_column_and_its_values() -> None:
    (finding,) = unfiltered_statuses("SELECT SUM(p.amount) FROM payments p", SCHEMA, COLUMNS)
    issue = finding.issue()
    assert issue.startswith(STATUS_ISSUE)
    assert "payments.payment_status" in issue and "'Failed' or 'Refunded'" in issue
    assert "unless the question asks" in issue.lower()
    warning = finding.warning()
    assert "'Failed' or 'Refunded'" in warning and "payments" in warning


def test_no_columns_means_nothing_to_check() -> None:
    assert unfiltered_statuses("SELECT SUM(p.amount) FROM payments p", SCHEMA, []) == []


def test_a_filter_in_a_left_joins_condition_does_not_leave_the_summed_rows_out() -> None:
    sql = (
        "SELECT SUM(i.qty * i.price) FROM items i "
        "LEFT JOIN orders o ON o.id = i.order_id AND o.status <> 'Cancelled'"
    )
    (finding,) = unfiltered_statuses(sql, SCHEMA, COLUMNS)
    assert finding.column.name == "orders.status" and finding.in_join_on
    assert "LEFT JOIN" in finding.issue() and "WHERE" in finding.issue()


def test_a_left_join_condition_on_the_summed_table_itself_does_leave_rows_out() -> None:
    sql = (
        "SELECT o.id, SUM(p.amount) FROM orders o LEFT JOIN payments p "
        "ON p.order_id = o.id AND p.payment_status = 'Completed' "
        "WHERE o.status <> 'Cancelled' GROUP BY o.id"
    )
    assert found(sql) == []
