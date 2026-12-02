import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from querymind.engines import SQLiteDatabase
from querymind.fanout import check_joins
from querymind.traps import legacy_flags, load_trap_items, no_disclosure, score_detector


@pytest.fixture
def shop(tmp_path: Path) -> SQLiteDatabase:
    """Orders with several items each, payments split per order, and a table without a key."""
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE orders (id INTEGER PRIMARY KEY, fee REAL, status TEXT);
            CREATE TABLE products (id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE items (
                id INTEGER PRIMARY KEY, order_id INTEGER, product_id INTEGER, qty INTEGER
            );
            CREATE TABLE payments (
                id INTEGER PRIMARY KEY, order_id INTEGER, method TEXT, amount REAL
            );
            CREATE TABLE notes (order_id INTEGER, text TEXT);
            INSERT INTO orders VALUES (1, 5, 'paid'), (2, 7, 'paid'), (3, 9, 'open');
            INSERT INTO products VALUES (1, 'pen'), (2, 'ink'), (3, 'rare');
            INSERT INTO items VALUES
                (1, 1, 1, 2), (2, 1, 2, 1), (3, 2, 1, 4), (4, 2, 3, 1), (5, 3, 2, 1);
            INSERT INTO payments VALUES
                (1, 1, 'card', 3), (2, 1, 'cash', 2), (3, 2, 'card', 7), (4, 3, 'card', 9);
            INSERT INTO notes VALUES (1, 'a'), (2, 'b'), (2, 'c');
            """
        )
    return SQLiteDatabase(path)


def check(db: SQLiteDatabase, sql: str, **kwargs):  # type: ignore[no-untyped-def]
    return check_joins(sql, db, db.load_schema(), **kwargs)


def test_a_sum_over_a_one_to_many_join_is_flagged(shop: SQLiteDatabase) -> None:
    result = check(shop, "SELECT SUM(o.fee) FROM orders o JOIN items i ON i.order_id = o.id")
    [rep] = result.repetitions
    assert (rep.measure, rep.via, rep.keys) == ("orders", "items", ("order_id",))
    assert (rep.rows, rep.distinct, rep.honest_total) == (5, 3, 21.0)
    assert "items.order_id is not unique" in rep.issue()
    assert "5 joined rows hold only 3 distinct orders rows" in rep.issue()
    assert [(f.table, f.status) for f in result.joins] == [("items", "repeats")]
    assert result.checked


def test_counting_a_key_over_a_repeating_join_is_flagged(shop: SQLiteDatabase) -> None:
    [rep] = check(
        shop, "SELECT COUNT(o.id) FROM orders o JOIN items i ON i.order_id = o.id"
    ).repetitions
    assert rep.counts and "COUNT(DISTINCT ...)" in rep.issue()


@pytest.mark.parametrize(
    "aggregate",
    [
        "COUNT(*)",
        "COUNT(o.status)",
        "SUM(CASE WHEN o.status = 'paid' THEN 1 ELSE 0 END)",
        "SUM(IIF(o.fee > 6, 0, 1))",
    ],
)
def test_row_counts_are_left_to_the_receipt(shop: SQLiteDatabase, aggregate: str) -> None:
    sql = f"SELECT {aggregate} FROM orders o JOIN items i ON i.order_id = o.id"
    assert check(shop, sql).repetitions == []


def test_a_conditional_sum_adds_up_its_result_column(shop: SQLiteDatabase) -> None:
    sql = (
        "SELECT SUM(CASE WHEN i.qty > 1 THEN o.fee ELSE 0 END) FROM orders o "
        "JOIN items i ON i.order_id = o.id"
    )
    [rep] = check(shop, sql).repetitions
    assert rep.measure == "orders"


def test_a_row_repeated_only_across_groups_is_not_flagged(shop: SQLiteDatabase) -> None:
    sql = (
        "SELECT i.product_id, SUM(o.fee) FROM orders o JOIN items i ON i.order_id = o.id "
        "GROUP BY i.product_id"
    )
    assert check(shop, sql).repetitions == []


def test_the_joined_tables_on_conditions_count(shop: SQLiteDatabase) -> None:
    sql = (
        "SELECT SUM(o.fee) FROM orders o JOIN payments p ON p.order_id = o.id AND p.method = 'card'"
    )
    assert check(shop, sql).repetitions == []


def test_a_join_to_the_one_side_is_safe(shop: SQLiteDatabase) -> None:
    result = check(
        shop,
        "SELECT SUM(i.qty), COUNT(*) FROM items i JOIN orders o ON o.id = i.order_id "
        "JOIN products p ON p.id = i.product_id",
    )
    assert result.repetitions == []
    assert [f.status for f in result.joins] == ["ok", "ok"]


def test_the_far_tables_own_filter_can_make_it_unique(shop: SQLiteDatabase) -> None:
    sql = (
        "SELECT SUM(o.fee) FROM orders o JOIN payments p ON p.order_id = o.id WHERE p.method = '{}'"
    )
    assert check(shop, sql.format("card")).repetitions == []
    assert check(
        shop, "SELECT SUM(o.fee) FROM orders o JOIN payments p ON p.order_id = o.id"
    ).repetitions


def test_a_join_that_could_repeat_but_does_not_here(shop: SQLiteDatabase) -> None:
    result = check(
        shop,
        "SELECT SUM(o.fee) FROM orders o JOIN items i ON i.order_id = o.id "
        "JOIN products p ON p.id = i.product_id WHERE p.name = 'rare'",
    )
    assert result.repetitions == []


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT COUNT(DISTINCT o.id), MAX(o.fee), MIN(o.fee) FROM orders o "
        "JOIN items i ON i.order_id = o.id",
        "SELECT SUM(o.fee) FROM orders o WHERE EXISTS "
        "(SELECT 1 FROM items i WHERE i.order_id = o.id AND i.qty > 1)",
        "SELECT SUM(o.fee), SUM(t.n) FROM orders o JOIN "
        "(SELECT order_id, SUM(qty) AS n FROM items GROUP BY order_id) t ON t.order_id = o.id",
        "WITH t AS (SELECT order_id, SUM(qty) AS n FROM items GROUP BY order_id) "
        "SELECT SUM(o.fee) FROM orders o JOIN t ON t.order_id = o.id",
        "SELECT o.id, i.qty FROM orders o JOIN items i ON i.order_id = o.id",
    ],
)
def test_queries_that_count_each_row_once(shop: SQLiteDatabase, sql: str) -> None:
    assert check(shop, sql).repetitions == []


def test_a_table_without_a_key_uses_rowid(shop: SQLiteDatabase) -> None:
    [rep] = check(
        shop, "SELECT SUM(LENGTH(n.text)) FROM notes n JOIN items i ON i.order_id = n.order_id"
    ).repetitions
    assert (rep.measure, rep.rows, rep.distinct) == ("notes", 6, 3)


def test_grouped_queries_get_no_honest_total(shop: SQLiteDatabase) -> None:
    [rep] = check(
        shop,
        "SELECT o.status, SUM(o.fee) FROM orders o JOIN items i ON i.order_id = o.id "
        "GROUP BY o.status",
    ).repetitions
    assert rep.honest_total is None and rep.rows == 5


def test_no_time_left_means_unchecked_not_flagged(shop: SQLiteDatabase) -> None:
    result = check(
        shop, "SELECT SUM(o.fee) FROM orders o JOIN notes n ON n.order_id = o.id", budget_s=0
    )
    assert result.repetitions == [] and not result.checked
    assert [f.status for f in result.joins] == ["unchecked"]


def test_unreadable_sql_is_unchecked(shop: SQLiteDatabase) -> None:
    result = check(shop, "SELECT FROM WHERE")
    assert result.shape is None and not result.checked and result.issues() == []


def test_the_join_check_catches_every_trap_and_raises_no_false_alarm(tmp_path: Path) -> None:
    from querymind.demo_db import build_demo_db

    path = tmp_path / "retail.sqlite"
    build_demo_db(path, scale=0.2)
    db = SQLiteDatabase(path)
    schema = db.load_schema()
    items = load_trap_items()

    def flags(sql: str) -> bool:
        return bool(check_joins(sql, db, schema).repetitions)

    before = score_detector(items, legacy_flags(path), no_disclosure)
    after = score_detector(items, flags, no_disclosure)
    assert before.caught == 0
    assert (after.caught, after.repeats, after.false_alarms) == (8, 9, 0)
    # COUNT(*) counts rows at a level only the question decides; the receipt says what it counts.
    assert [m for m in after.missed if "(" not in m] == ["orders-with-returns"]


def test_no_bird_reference_query_is_flagged() -> None:
    """The check stays quiet on BIRD Mini-Dev's 500 reference queries (when downloaded)."""
    from querymind.bird import database_path, load_questions, questions_path

    data_dir = Path(__file__).resolve().parents[1] / "data"
    path = questions_path(data_dir)
    if not path.is_file():
        pytest.skip("BIRD Mini-Dev is not downloaded")
    schemas: dict[str, object] = {}
    flagged = []
    for question in load_questions(path):
        db = SQLiteDatabase(database_path(data_dir, question.db_id))
        schema = schemas.setdefault(question.db_id, db.load_schema())
        if check_joins(question.gold_sql, db, schema).repetitions:  # type: ignore[arg-type]
            flagged.append(question.question_id)
    assert flagged == []
