import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from querymind.coverage import compute_coverage, years_outside
from querymind.engines import SQLiteDatabase


@pytest.fixture
def dated_db(tmp_path: Path) -> Path:
    path = tmp_path / "store.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE orders (id INTEGER PRIMARY KEY, order_date TEXT, amount REAL, note TEXT);
            INSERT INTO orders VALUES (1, '2024-10-03', 5, 'x'), (2, '2026-09-28 10:00:00', 7, 'y');
            CREATE TABLE customers (id INTEGER PRIMARY KEY, signup_date TEXT, name TEXT);
            INSERT INTO customers VALUES (1, '2024-01-15', 'Ada'), (2, NULL, 'Bo');
            CREATE TABLE codes (id INTEGER PRIMARY KEY, valid_from TEXT);
            INSERT INTO codes VALUES (1, 'soon');
            """
        )
    return path


def test_coverage_reads_the_dates_each_table_holds(dated_db: Path) -> None:
    database = SQLiteDatabase(dated_db)
    coverage = compute_coverage(database, database.load_schema())
    assert coverage is not None
    assert (coverage.first, coverage.last) == (date(2024, 1, 15), date(2026, 9, 28))
    text = coverage.text()
    assert "orders.order_date: 2024-10-03 to 2026-09-28" in text
    assert "customers.signup_date: 2024-01-15 to 2024-01-15" in text
    assert "codes" not in text  # "soon" is not a date


def test_no_dates_means_no_coverage(shop_db: Path) -> None:
    database = SQLiteDatabase(shop_db)
    assert compute_coverage(database, database.load_schema()) is None


@pytest.mark.parametrize(
    ("question", "outside"),
    [
        ("What was revenue in 2030?", [2030]),
        ("Compare 2019 and 2020", [2019, 2020]),
        ("What was revenue in 2025?", []),
        ("Revenue in 2023 and 2025", []),  # one year has data: answer it
        ("How many orders?", []),
        ("Top 3000 products", []),
        ("Top 2000 products by revenue", []),
        ("Customers with more than 2000 orders", []),
    ],
)
def test_years_outside_the_data(question: str, outside: list[int]) -> None:
    assert years_outside(question, date(2024, 10, 1), date(2026, 9, 30)) == outside
