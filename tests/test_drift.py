import sqlite3
from contextlib import closing
from pathlib import Path

from querymind.drift import SchemaRegistry, describe_changes, structure_fingerprint
from querymind.schema import load_schema


def test_describe_changes() -> None:
    old = {"orders": ["id INTEGER", "coupon TEXT", "total REAL"], "legacy": ["id INTEGER"]}
    new = {"orders": ["id INTEGER", "total TEXT", "channel TEXT"], "refunds": ["id INTEGER"]}
    assert describe_changes(old, new) == [
        "added table refunds",
        "removed table legacy",
        "added column orders.channel",
        "removed column orders.coupon",
        "changed type of orders.total",
    ]


def test_registry_reports_changes_once(tmp_path: Path, shop_db: Path) -> None:
    registry = SchemaRegistry(tmp_path / "state.json")
    assert registry.check(shop_db, load_schema(shop_db)) == []  # first sighting
    assert registry.check(shop_db, load_schema(shop_db)) == []  # unchanged
    before = structure_fingerprint(load_schema(shop_db))
    with closing(sqlite3.connect(shop_db)) as conn, conn:
        conn.execute("ALTER TABLE customers ADD COLUMN email TEXT")
        conn.execute("INSERT INTO customers (id, name) VALUES (9, 'New')")  # data: not drift
    assert SchemaRegistry(tmp_path / "state.json").check(shop_db, load_schema(shop_db)) == [
        "added column customers.email"
    ]
    assert registry.check(shop_db, load_schema(shop_db)) == []
    assert structure_fingerprint(load_schema(shop_db)) != before


def test_registry_forgets_a_deleted_database(tmp_path: Path, shop_db: Path) -> None:
    registry = SchemaRegistry(tmp_path / "state.json")
    registry.check(shop_db, load_schema(shop_db))
    registry.forget(shop_db)
    registry.forget(shop_db)  # twice is fine
    assert str(shop_db.resolve()) not in (tmp_path / "state.json").read_text()
