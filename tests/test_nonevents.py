import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from querymind.engines import SQLiteDatabase
from querymind.nonevents import NonEventColumn, find_non_event_columns


@pytest.fixture
def shop(tmp_path: Path) -> SQLiteDatabase:
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, note TEXT, state TEXT);
            CREATE TABLE payments (id INTEGER PRIMARY KEY, payment_status TEXT, amount REAL);
            CREATE TABLE shipments (id INTEGER PRIMARY KEY, status TEXT);
            CREATE TABLE cancellations (id INTEGER PRIMARY KEY, status TEXT);
            INSERT INTO orders VALUES
                (1, 'Delivered', 'failed once, then fine', 'Delhi'),
                (2, 'Cancelled', 'ok', 'Goa'),
                (3, 'Shipped', NULL, 'Kerala');
            INSERT INTO payments VALUES
                (1, 'Completed', 10), (2, 'Failed', 10), (3, 'Refunded', 5), (4, 'Pending', 3);
            INSERT INTO shipments VALUES (1, 'In transit'), (2, 'Delivered');
            INSERT INTO cancellations VALUES (1, 'Cancelled'), (2, 'Cancelled');
            """
        )
    return SQLiteDatabase(path)


def test_finds_status_columns_with_values_that_did_not_happen(shop: SQLiteDatabase) -> None:
    found = {(c.table, c.column): c for c in find_non_event_columns(shop, shop.load_schema())}

    assert set(found) == {("orders", "status"), ("payments", "payment_status")}
    assert found[("orders", "status")].non_events == ("Cancelled",)
    assert found[("payments", "payment_status")].non_events == ("Failed", "Refunded")
    assert found[("payments", "payment_status")].others == ("Completed", "Pending")


def test_ignores_free_text_status_free_columns_and_all_non_event_tables(
    shop: SQLiteDatabase,
) -> None:
    found = {(c.table, c.column) for c in find_non_event_columns(shop, shop.load_schema())}

    assert ("orders", "note") not in found  # "failed" inside free text, not a status column
    assert ("orders", "state") not in found  # a status-like name, but no non-event value
    assert ("shipments", "status") not in found  # nothing in it means "did not happen"
    assert ("cancellations", "status") not in found  # every row is one: nothing to leave out


def test_ignores_columns_with_too_many_distinct_values(tmp_path: Path) -> None:
    path = tmp_path / "log.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, status TEXT)")
        conn.executemany(
            "INSERT INTO jobs (status) VALUES (?)",
            [(f"failed with code {i}",) for i in range(60)] + [("done",)],
        )
    db = SQLiteDatabase(path)

    assert find_non_event_columns(db, db.load_schema()) == []


def test_describes_the_column_for_notes_and_issues() -> None:
    column = NonEventColumn("payments", "payment_status", ("Failed", "Refunded"), ("Completed",))

    assert column.listed() == "'Failed' or 'Refunded'"
    note = column.note()
    assert "'Failed' or 'Refunded'" in note
    assert "unless the question asks" in note
