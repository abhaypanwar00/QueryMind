import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from querymind.demo_db import DATA_END, DATA_START, build_demo_db

SCALE = 0.1  # ~400 customers: fast, but large enough for the statistical checks below


@pytest.fixture(scope="module")
def demo_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("demo") / "retail.sqlite"
    build_demo_db(path, seed=7, scale=SCALE)
    return path


def query(path: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(path)) as conn, conn:
        return conn.execute(sql).fetchall()


def dump_hash(path: Path) -> str:
    with closing(sqlite3.connect(path)) as conn, conn:
        return hashlib.sha256("\n".join(conn.iterdump()).encode()).hexdigest()


def test_returns_row_counts_for_every_table(tmp_path: Path) -> None:
    counts = build_demo_db(tmp_path / "db.sqlite", seed=1, scale=SCALE)
    assert set(counts) == {
        "customers",
        "products",
        "campaigns",
        "orders",
        "order_items",
        "payments",
        "returns",
    }
    assert all(n > 0 for n in counts.values())


def test_same_seed_is_reproducible_and_different_seed_is_not(tmp_path: Path) -> None:
    a, b, c = (tmp_path / name for name in ("a.sqlite", "b.sqlite", "c.sqlite"))
    build_demo_db(a, seed=3, scale=0.02)
    build_demo_db(b, seed=3, scale=0.02)
    build_demo_db(c, seed=4, scale=0.02)
    assert dump_hash(a) == dump_hash(b)
    assert dump_hash(a) != dump_hash(c)


def test_rebuild_replaces_existing_file(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    path.write_text("not a database")
    build_demo_db(path, seed=1, scale=0.02)
    assert query(path, "SELECT COUNT(*) FROM customers")[0][0] > 0
    assert not path.with_suffix(".sqlite.tmp").exists()


def test_foreign_keys_are_consistent(demo_db: Path) -> None:
    assert query(demo_db, "PRAGMA foreign_key_check") == []


def test_orders_fall_inside_the_data_window_and_after_signup(demo_db: Path) -> None:
    lo, hi = query(demo_db, "SELECT MIN(order_date), MAX(order_date) FROM orders")[0]
    assert DATA_START.isoformat() <= lo and hi <= DATA_END.isoformat()
    early = query(
        demo_db,
        "SELECT COUNT(*) FROM orders o JOIN customers c USING (customer_id) "
        "WHERE o.order_date < c.signup_date",
    )[0][0]
    assert early == 0


def test_no_product_is_sold_before_launch(demo_db: Path) -> None:
    rows = query(
        demo_db,
        "SELECT COUNT(*) FROM order_items i JOIN orders o USING (order_id) "
        "JOIN products p USING (product_id) WHERE o.order_date < p.launch_date",
    )
    assert rows[0][0] == 0


def test_payments_cover_order_totals(demo_db: Path) -> None:
    mismatches = query(
        demo_db,
        """
        WITH item_totals AS (
            SELECT order_id, SUM(quantity * unit_price - discount_amount) AS net
            FROM order_items GROUP BY order_id
        ), paid AS (
            SELECT order_id, SUM(amount) AS amount FROM payments GROUP BY order_id
        )
        SELECT COUNT(*) FROM orders o
        JOIN item_totals t USING (order_id) JOIN paid p USING (order_id)
        WHERE ABS(t.net + o.shipping_fee - p.amount) > 0.02
        """,
    )
    assert mismatches[0][0] == 0


def test_some_orders_have_split_payments(demo_db: Path) -> None:
    split = query(
        demo_db,
        "SELECT COUNT(*) FROM "
        "(SELECT order_id FROM payments GROUP BY order_id HAVING COUNT(*) > 1)",
    )[0][0]
    assert split > 0


def test_holiday_season_outsells_spring(demo_db: Path) -> None:
    rows = dict(
        query(
            demo_db,
            "SELECT substr(order_date, 6, 2), COUNT(*) FROM orders "
            "WHERE order_date BETWEEN '2025-01-01' AND '2025-12-31' GROUP BY 1",
        )
    )
    assert rows["12"] > rows["04"] * 1.3


def test_returns_never_exceed_purchased_quantity(demo_db: Path) -> None:
    over = query(
        demo_db,
        "SELECT COUNT(*) FROM returns r JOIN order_items i USING (order_item_id) "
        "WHERE r.quantity > i.quantity "
        "OR r.refund_amount > ROUND(i.quantity * i.unit_price - i.discount_amount, 2) + 0.005",
    )
    assert over[0][0] == 0


def test_status_matches_fulfilment_dates(demo_db: Path) -> None:
    bad = query(
        demo_db,
        """
        SELECT COUNT(*) FROM orders WHERE
            (status = 'delivered' AND delivered_date IS NULL)
            OR (status IN ('pending', 'cancelled') AND shipped_date IS NOT NULL)
            OR (status = 'shipped' AND (shipped_date IS NULL OR delivered_date IS NOT NULL))
        """,
    )
    assert bad[0][0] == 0


def test_messy_but_realistic_values_exist(demo_db: Path) -> None:
    assert query(demo_db, "SELECT COUNT(*) FROM customers WHERE email IS NULL")[0][0] > 0
    never_ordered = query(
        demo_db,
        "SELECT COUNT(*) FROM customers WHERE customer_id NOT IN (SELECT customer_id FROM orders)",
    )[0][0]
    assert never_ordered > 0
    statuses = {row[0] for row in query(demo_db, "SELECT DISTINCT status FROM orders")}
    assert {"delivered", "cancelled", "returned"} <= statuses


def test_unedited_old_demo_notes_are_refreshed_and_edited_ones_kept(tmp_path: Path) -> None:
    from importlib import resources

    from querymind.demo_db import PREVIOUS_DOCS_SHA256, refresh_demo_docs

    current = resources.files("querymind.data").joinpath("retail.docs.toml").read_text()
    assert hashlib.sha256(current.encode()).hexdigest() not in PREVIOUS_DOCS_SHA256
    db = tmp_path / "retail.sqlite"
    notes = tmp_path / "retail.docs.toml"

    old = '[database]\ndescription = "old"\n'
    notes.write_text(old)
    assert not refresh_demo_docs(db, known=frozenset())  # not a known version: maybe edited
    assert notes.read_text() == old

    known = frozenset({hashlib.sha256(old.encode()).hexdigest()})
    assert refresh_demo_docs(db, known=known)  # an earlier shipped version, untouched
    assert notes.read_text() == current
    assert not refresh_demo_docs(db, known=known)  # already current

    notes.unlink()
    assert refresh_demo_docs(db) and notes.read_text() == current  # missing notes are written


def test_the_shipped_notes_are_new_and_earlier_versions_are_known() -> None:
    import hashlib
    from importlib import resources

    from querymind.demo_db import PREVIOUS_DOCS_SHA256

    current = resources.files("querymind.data").joinpath("retail.docs.toml").read_text()
    # An edit to the shipped notes must list the version it replaces, so copies of it get updated.
    assert hashlib.sha256(current.encode()).hexdigest() not in PREVIOUS_DOCS_SHA256
    assert (
        "72b1a68ea9b5f2e78344d8c20a9333606171a93d7b00386b412d37a5115489c5" in PREVIOUS_DOCS_SHA256
    )
