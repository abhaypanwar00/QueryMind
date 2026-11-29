import sqlite3
from contextlib import closing
from pathlib import Path

import pytest


@pytest.fixture
def shop_db(tmp_path: Path) -> Path:
    """A two-table database with a foreign key, a quoted name and a long text value."""
    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT);
            CREATE TABLE "order lines" (
                id INTEGER PRIMARY KEY,
                customer_id INTEGER REFERENCES customers(id),
                amount REAL,
                note TEXT
            );
            INSERT INTO customers VALUES
                (1, 'Ada', 'Leeds'), (2, 'Grace', NULL), (3, 'Alan', 'Bath');
            INSERT INTO "order lines" VALUES
                (1, 1, 10.5, 'first'), (2, 1, 4.5, NULL), (3, 2, 20.0, 'x' || hex(zeroblob(50)));
            """
        )
    return path
