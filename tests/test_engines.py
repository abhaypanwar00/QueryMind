import os
from pathlib import Path

from querymind.engines import Database, SQLiteDatabase, as_database


def test_paths_become_sqlite_databases_with_the_old_cache_key(shop_db: Path) -> None:
    database = as_database(shop_db)
    assert isinstance(database, SQLiteDatabase) and isinstance(database, Database)
    assert database.key == str(shop_db.resolve())  # what verified queries and indexes stored
    assert (database.dialect, database.engine, database.label) == ("sqlite", "SQLite", "shop")
    assert as_database(database) is database
    assert database == SQLiteDatabase(shop_db) and len({database, SQLiteDatabase(shop_db)}) == 1


def test_sqlite_reads_schema_rows_and_values(shop_db: Path) -> None:
    database = SQLiteDatabase(shop_db)
    assert [t.name for t in database.load_schema().tables] == ["customers", "order lines"]
    assert database.table_rows(["customers", "order lines"]) == {"customers": 3, "order lines": 3}
    assert database.execute("SELECT COUNT(*) FROM customers").rows == [(3,)]
    with database.reader() as reader:
        assert sorted(reader.distinct_values("customers", "city", 10)) == ["Bath", "Leeds"]
        assert reader.distinct_values("order lines", "amount", 10, text_only=True) == []
        notes = reader.distinct_values("order lines", "note", 10, text_only=True, max_length=10)
        assert notes == ["first"]


def test_signature_changes_with_the_notes(shop_db: Path) -> None:
    database = SQLiteDatabase(shop_db)
    before = database.signature()
    database.docs_path.write_text('[database]\ndescription = "Shop"\n')
    os.utime(database.docs_path, ns=(1, 1))
    assert database.signature() != before
