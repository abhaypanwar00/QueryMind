import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from querymind.docs import GlossaryTerm
from querymind.engines import SQLiteDatabase
from querymind.fanout import check_joins
from querymind.receipt import (
    Receipt,
    ReceiptContext,
    build_receipt,
    discloses,
    receipt_text,
)
from querymind.schema import load_schema
from querymind.shape import parse_shape
from querymind.values import ValueMatch


@pytest.fixture
def shop(tmp_path: Path) -> SQLiteDatabase:
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE campaigns (id INTEGER PRIMARY KEY, channel TEXT NOT NULL);
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY, placed TEXT NOT NULL, status TEXT NOT NULL,
                campaign_id INTEGER, shipped TEXT, fee REAL
            );
            CREATE TABLE items (id INTEGER PRIMARY KEY, order_id INTEGER NOT NULL, qty INTEGER);
            INSERT INTO campaigns VALUES (1, 'Email'), (2, 'Social');
            INSERT INTO orders VALUES
                (1, '2026-07-02', 'paid', 1, '2026-07-03', 5),
                (2, '2026-08-10', 'paid', NULL, NULL, 7),
                (3, '2026-09-30', 'cancelled', 2, '2026-10-01', 9),
                (4, '2025-01-05', 'paid', NULL, '2025-01-06', 3);
            INSERT INTO items VALUES (1, 1, 2), (2, 1, 1), (3, 2, 4), (4, 3, 1);
            """
        )
    return SQLiteDatabase(path)


def receipt(db: SQLiteDatabase, sql: str, question: str = "", **context) -> Receipt:  # type: ignore[no-untyped-def]
    schema = db.load_schema()
    result = build_receipt(
        sql,
        db,
        schema,
        ReceiptContext(question, today=date(2026, 10, 1), **context),
        check_joins(sql, db, schema),
    )
    assert result is not None
    return result


def lines(result: Receipt, kind: str) -> list[str]:
    return [line.text for line in result.lines if line.kind == kind]


def test_tables_joins_filters_grouping_measures_rows_and_order(shop: SQLiteDatabase) -> None:
    result = receipt(
        shop,
        "SELECT c.channel, SUM(i.qty) AS units FROM items i JOIN orders o ON o.id = i.order_id "
        "JOIN campaigns c ON c.id = o.campaign_id WHERE o.status = 'paid' "
        "GROUP BY c.channel ORDER BY units DESC LIMIT 5",
        "Units sold per campaign channel, paid orders",
    )
    assert lines(result, "tables") == ["items, orders, campaigns"]
    assert lines(result, "join") == [
        "orders on items.order_id = orders.id",
        "campaigns on orders.campaign_id = campaigns.id",
    ]
    first = next(line for line in result.lines if line.kind == "join")
    assert first.status == "ok" and "no rows counted twice" in (first.detail or "")
    assert lines(result, "filter") == ["orders.status is 'paid'"]
    assert lines(result, "group") == ["one row per campaigns.channel"]
    assert lines(result, "measure") == ["SUM(items.qty)"]
    assert lines(result, "rows") == ["2 rows matched the joins and filters before grouping"]
    assert lines(result, "order") == ["top 5 by units, highest first"]
    assert result.complete


def test_rows_dropped_by_an_inner_join_are_counted(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT COUNT(*) FROM orders o JOIN campaigns c ON c.id = o.campaign_id")
    [line] = [line for line in result.lines if line.kind == "unmatched"]
    assert line.text == "2 orders rows have no matching campaigns, so they are left out"
    assert (line.count, line.table) == (2, "orders")
    assert discloses(result, "unmatched", "orders", None)
    left = receipt(
        shop, "SELECT COUNT(*) FROM orders o LEFT JOIN campaigns c ON c.id = o.campaign_id"
    )
    assert lines(left, "unmatched") == []
    assert "every orders row, matched or not" in left.lines[1].detail  # type: ignore[operator]


def test_rows_dropped_on_the_joined_side_are_counted_too(shop: SQLiteDatabase) -> None:
    result = receipt(
        shop,
        "SELECT c.channel, COUNT(o.id) FROM campaigns c JOIN orders o ON o.campaign_id = c.id "
        "WHERE o.placed >= '2026-01-01' GROUP BY c.channel",
    )
    # Order 2 (2026, no campaign) is dropped; order 4 has no campaign either but is from 2025.
    assert lines(result, "unmatched") == [
        "1 orders rows have no matching campaigns, so they are left out"
    ]
    assert discloses(result, "unmatched", "orders", None)


def test_rows_removed_by_filters_are_not_called_unmatched(shop: SQLiteDatabase) -> None:
    result = receipt(
        shop,
        "SELECT SUM(i.qty) FROM campaigns c JOIN orders o ON o.campaign_id = c.id "
        "AND o.placed >= '2026-01-01' JOIN items i ON i.order_id = o.id",
    )
    # Order 2 (2026) has no campaign. Order 4's item is gone because order 4 is from 2025: that
    # is the date condition's doing, not a missing order, so it is not reported as unmatched.
    assert lines(result, "unmatched") == [
        "1 orders rows have no matching campaigns, so they are left out"
    ]


def test_empty_values_left_out_of_an_average_are_counted(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT AVG(JULIANDAY(shipped) - JULIANDAY(placed)) FROM orders")
    [line] = [line for line in result.lines if line.kind == "empty"]
    assert line.text.startswith("1 rows have no orders.shipped, so AVG(")
    assert discloses(result, "empty", None, "shipped")


def test_a_negative_condition_on_an_empty_column_is_explained(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT COUNT(*) FROM orders WHERE campaign_id <> 1")
    [line] = [line for line in result.lines if line.kind == "empty"]
    assert line.text == (
        "2 rows have no orders.campaign_id, so “orders.campaign_id is not 1” leaves them out"
    )
    handled = receipt(
        shop, "SELECT COUNT(*) FROM orders WHERE campaign_id IS NULL OR campaign_id <> 1"
    )
    assert lines(handled, "empty") == []


def test_a_fan_out_shows_on_the_join_line(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT SUM(o.fee) FROM orders o JOIN items i ON i.order_id = o.id")
    [join] = [line for line in result.lines if line.kind == "join"]
    assert join.status == "warn" and "repeats rows" in (join.detail or "")


def test_row_counts_say_what_they_count(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT COUNT(*) FROM orders o JOIN items i ON i.order_id = o.id")
    [measure] = [line for line in result.lines if line.kind == "measure"]
    assert measure.detail == "counts one row per items row"


@pytest.mark.parametrize(
    ("condition", "words"),
    [
        ("o.status IN ('paid', 'cancelled')", "orders.status is one of 'paid', 'cancelled'"),
        ("o.status NOT IN ('paid')", "orders.status is none of 'paid'"),
        ("o.fee > 5", "orders.fee is more than 5"),
        ("o.fee <= 5", "orders.fee is at most 5"),
        ("o.placed >= '2026-01-01'", "orders.placed is on or after '2026-01-01'"),
        ("o.placed < '2026-01-01'", "orders.placed is before '2026-01-01'"),
        ("o.fee BETWEEN 1 AND 6", "orders.fee is between 1 and 6"),
        ("o.status LIKE 'p%'", "orders.status matches 'p%'"),
        ("o.status NOT LIKE 'p%'", "orders.status does not match 'p%'"),
        ("o.shipped IS NULL", "orders.shipped is empty"),
        ("o.shipped IS NOT NULL", "orders.shipped is not empty"),
        (
            "EXISTS (SELECT 1 FROM items i WHERE i.order_id = o.id)",
            "has a matching row in items",
        ),
        (
            "NOT EXISTS (SELECT 1 FROM items i WHERE i.order_id = o.id AND i.qty > 1)",
            "has no matching row in items where items.qty is more than 1",
        ),
        ("o.fee * 2 > o.id", "orders.fee * 2 > orders.id"),
    ],
)
def test_conditions_in_plain_words(shop: SQLiteDatabase, condition: str, words: str) -> None:
    result = receipt(shop, f"SELECT COUNT(*) FROM orders o WHERE {condition}")
    assert lines(result, "filter") == [words]


def test_each_filter_says_where_it_came_from(shop: SQLiteDatabase) -> None:
    sql = (
        "SELECT COUNT(*) FROM orders o JOIN campaigns c ON c.id = o.campaign_id "
        "WHERE c.channel = 'Email' AND o.status <> 'cancelled' "
        "AND o.placed BETWEEN '2026-07-01' AND '2026-09-30' AND o.fee > 4 AND o.id <> 99"
    )
    result = receipt(
        shop,
        sql,
        "How many net orders came from email last quarter with a fee above 4?",
        clarifications=("Only Email campaigns",),
        values=(ValueMatch("campaigns", "channel", "Email", "email", True),),
        terms=(GlossaryTerm("net orders", "orders with status <> 'cancelled'"),),
    )
    origins = [(line.text, line.source) for line in result.lines if line.kind == "filter"]
    assert origins == [
        ("campaigns.channel is 'Email'", "choice"),
        ("orders.status is not 'cancelled'", "definition"),
        ("orders.placed is from '2026-07-01' to '2026-09-30'", "date"),
        ("orders.fee is more than 4", "question"),
        ("orders.id is not 99", "assumed"),
    ]


def test_a_value_inside_exists_counts_as_the_questions_words(shop: SQLiteDatabase) -> None:
    result = receipt(
        shop,
        "SELECT COUNT(*) FROM orders o WHERE EXISTS "
        "(SELECT 1 FROM campaigns c WHERE c.id = o.campaign_id AND c.channel = 'Email')",
        "orders from Email campaigns",
    )
    [line] = [line for line in result.lines if line.kind == "filter"]
    assert line.text == "has a matching row in campaigns where campaigns.channel is 'Email'"
    assert line.source == "question"


def test_a_value_named_in_the_question_counts_as_its_words(shop: SQLiteDatabase) -> None:
    result = receipt(
        shop,
        "SELECT COUNT(*) FROM orders o JOIN campaigns c ON c.id = o.campaign_id "
        "WHERE c.channel = 'Email'",
        "orders from e-mail",
        values=(ValueMatch("campaigns", "channel", "Email", "e mail", False),),
    )
    assert [line.source for line in result.lines if line.kind == "filter"] == ["question"]


def test_no_time_means_not_counted_and_incomplete(shop: SQLiteDatabase) -> None:
    schema = shop.load_schema()
    sql = "SELECT COUNT(*) FROM orders o JOIN campaigns c ON c.id = o.campaign_id"
    result = build_receipt(sql, shop, schema, ReceiptContext("q"), budget_s=0)
    assert result is not None and not result.complete
    assert lines(result, "rows") == ["rows used: not counted (it took too long)"]
    assert lines(result, "unmatched") == []


def test_unions_list_their_tables_only(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT id FROM orders UNION SELECT id FROM items")
    assert lines(result, "tables") == ["orders, items"]
    assert not result.complete and result.lines[-1].kind == "note"


def test_unreadable_sql_gets_no_receipt(shop: SQLiteDatabase) -> None:
    assert build_receipt("SELECT FROM", shop, shop.load_schema(), ReceiptContext("q")) is None


def test_the_receipt_reuses_the_join_checks_parse(shop: SQLiteDatabase) -> None:
    schema = load_schema(shop.path)
    sql = "SELECT COUNT(*) FROM orders"
    check = check_joins(sql, shop, schema)
    assert check.shape is not None
    result = build_receipt(sql, shop, schema, ReceiptContext("q"), check)
    assert result is not None and parse_shape(sql, schema) is not None


def test_as_dict_and_text(shop: SQLiteDatabase) -> None:
    result = receipt(shop, "SELECT COUNT(*) FROM orders WHERE status = 'paid'", "paid orders")
    data = result.as_dict()
    assert data["complete"] is True
    assert {"kind": "filter", "text": "orders.status is 'paid'", "source": "question"} in data[
        "lines"
    ]
    assert "filter: orders.status is 'paid' [your words]" in receipt_text(result)


def test_a_saved_choice_is_named_and_its_conditions_labelled(shop: SQLiteDatabase) -> None:
    from querymind.choices import SavedChoice

    result = receipt(
        shop,
        "SELECT SUM(fee) FROM orders WHERE status <> 'cancelled' AND fee > 1",
        "What was net fee income?",
        saved=(SavedChoice("fee income", "net fee income", id=5),),
        terms=(GlossaryTerm("net fee income", "Fees on orders with status <> 'cancelled'."),),
    )
    [saved] = [line for line in result.lines if line.kind == "saved"]
    assert (saved.text, saved.choice_id) == ("“fee income” means net fee income", 5)
    origins = [line.source for line in result.lines if line.kind == "filter"]
    assert origins == ["saved", "assumed"]
    assert "saved: “fee income” means net fee income (your saved choice for this database)" in (
        receipt_text(result)
    )
