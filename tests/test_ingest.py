import sqlite3
import zipfile
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pytest
from openpyxl import Workbook

from querymind.ingest import UploadError, UploadTooLarge, build_database, table_name


def rows(db: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(db)) as conn:
        return conn.execute(sql).fetchall()


def columns(db: Path, table: str) -> list[tuple[str, str]]:
    with closing(sqlite3.connect(db)) as conn:
        return [(r[1], r[2]) for r in conn.execute(f'PRAGMA table_info("{table}")')]


def test_csv_becomes_a_typed_table(tmp_path: Path) -> None:
    source = tmp_path / "Sales 2025.csv"
    source.write_text(
        "﻿Region;Orders;Revenue;Launched;Notes\n"
        "North;12;1500.5;2025-01-03;\n"
        "South;7;980;2025-02-14;late\n",
        encoding="utf-8",
    )
    target = tmp_path / "out.sqlite"
    summary = build_database([("Sales 2025.csv", source)], target)
    assert summary == [{"table": "sales_2025", "rows": 2, "columns": 5}]
    assert columns(target, "sales_2025") == [
        ("Region", "TEXT"),
        ("Orders", "INTEGER"),
        ("Revenue", "REAL"),
        ("Launched", "TEXT"),
        ("Notes", "TEXT"),
    ]
    assert rows(target, 'SELECT * FROM sales_2025 ORDER BY "Orders"') == [
        ("South", 7, 980.0, "2025-02-14", "late"),
        ("North", 12, 1500.5, "2025-01-03", None),
    ]


def test_headers_are_cleaned_and_several_files_become_several_tables(tmp_path: Path) -> None:
    a = tmp_path / "a.csv"
    a.write_text("id,,id, Name \n1,x,2,Ada\n")
    b = tmp_path / "b.tsv"
    b.write_text("x\ty\n1\t2\n")
    target = tmp_path / "out.sqlite"
    summary = build_database([("customers.csv", a), ("customers.tsv", b)], target)
    assert [s["table"] for s in summary] == ["customers", "customers_2"]
    assert [c for c, _ in columns(target, "customers")] == ["id", "column_2", "id_2", "Name"]


def test_excel_sheets_become_tables_with_iso_dates(tmp_path: Path) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = "Orders"
    sheet.append([])  # a leading empty row
    sheet.append(["order_id", "placed", "paid"])
    sheet.append([1, datetime(2025, 3, 1), True])
    sheet.append([2, date(2025, 3, 2), False])
    sheet.append([None, None, None])  # a trailing empty row
    empty = book.create_sheet("Notes")
    del empty
    source = tmp_path / "shop.xlsx"
    book.save(source)
    target = tmp_path / "out.sqlite"
    summary = build_database([("shop.xlsx", source)], target)
    assert summary == [{"table": "orders", "rows": 2, "columns": 3}]  # the empty sheet is skipped
    assert rows(target, "SELECT * FROM orders") == [(1, "2025-03-01", 1), (2, "2025-03-02", 0)]


def make_sqlite(path: Path) -> Path:
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (1)")
    return path


def test_sqlite_upload_is_validated_and_kept(tmp_path: Path) -> None:
    source = make_sqlite(tmp_path / "mine.db")
    target = tmp_path / "out.sqlite"
    summary = build_database([("mine.db", source)], target)
    assert summary == [{"table": "t", "rows": 1, "columns": 1}]
    assert rows(target, "SELECT * FROM t") == [(1,)]


@pytest.mark.parametrize(
    ("files", "message"),
    [
        ([("notes.txt", b"hello")], "Unsupported file type"),
        ([("fake.sqlite", b"not really a database")], "not a SQLite database"),
        ([("empty.csv", b"")], "empty"),
        ([("header.csv", b"a,b\n")], "no rows"),
    ],
)
def test_bad_uploads_are_refused(tmp_path: Path, files: list, message: str) -> None:
    paths = []
    for name, content in files:
        path = tmp_path / name
        path.write_bytes(content)
        paths.append((name, path))
    with pytest.raises(UploadError, match=message):
        build_database(paths, tmp_path / "out.sqlite")
    assert not (tmp_path / "out.sqlite").exists()


def test_a_sqlite_file_cannot_be_mixed_with_others(tmp_path: Path) -> None:
    db = make_sqlite(tmp_path / "mine.sqlite")
    csv = tmp_path / "a.csv"
    csv.write_text("x\n1\n")
    with pytest.raises(UploadError, match="on its own"):
        build_database([("mine.sqlite", db), ("a.csv", csv)], tmp_path / "out.sqlite")


def test_damaged_sqlite_is_refused(tmp_path: Path) -> None:
    db = make_sqlite(tmp_path / "broken.sqlite")
    data = bytearray(db.read_bytes())
    data[100:4096] = b"\xff" * (4096 - 100)  # damage the first page after the header
    db.write_bytes(bytes(data))
    with pytest.raises(UploadError, match=r"damaged|not a SQLite"):
        build_database([("broken.sqlite", db)], tmp_path / "out.sqlite")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Sales 2025", "sales_2025"),
        ("2025 sales", "t_2025_sales"),
        ("***", "data"),
        ("Ünïcode", "ünïcode"),
    ],
)
def test_table_names(name: str, expected: str) -> None:
    assert table_name(name) == expected


def test_decimal_commas_become_numbers(tmp_path: Path) -> None:
    source = tmp_path / "ventes.csv"
    source.write_text("Région;Montant;Mixte\nNord;10,5;1,5\nSud;1.234,56;3.2\nEst;7;4\n")
    target = tmp_path / "out.sqlite"
    build_database([("ventes.csv", source)], target)
    assert columns(target, "ventes") == [("Région", "TEXT"), ("Montant", "REAL"), ("Mixte", "TEXT")]
    assert [r[0] for r in rows(target, "SELECT Montant FROM ventes")] == [10.5, 1234.56, 7.0]


def _workbook(path: Path, rows_count: int) -> Path:
    book = Workbook()
    sheet = book.active
    sheet.append(["name", "city"])
    for i in range(rows_count):
        sheet.append([f"customer number {i}", f"a city called {i}"])
    book.save(path)
    # openpyxl writes strings inline; Excel keeps them in a shared-strings part, as here.
    strings = "".join(f"<si><t>customer number {i}</t></si>" for i in range(rows_count))
    with zipfile.ZipFile(path, "a") as archive:
        archive.writestr("xl/sharedStrings.xml", f"<sst>{strings}</sst>")
    return path


def test_a_workbook_that_expands_too_far_is_refused_before_it_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # A small, highly compressed .xlsx can unpack to gigabytes; openpyxl would hold its shared
    # strings in memory. The sizes the zip records are checked before anything is unpacked.
    import querymind.ingest as ingest

    book = _workbook(tmp_path / "big.xlsx", 200)
    monkeypatch.setattr(ingest, "MAX_SHARED_STRINGS_BYTES", 1_000)
    with pytest.raises(UploadError, match="too large once unpacked"):
        build_database([("big.xlsx", book)], tmp_path / "out.sqlite")
    monkeypatch.setattr(ingest, "MAX_SHARED_STRINGS_BYTES", 10**9)
    monkeypatch.setattr(ingest, "MAX_EXCEL_UNPACKED_BYTES", 5_000)
    with pytest.raises(UploadError, match="too large once unpacked"):
        build_database([("big.xlsx", book)], tmp_path / "out.sqlite")
    assert not (tmp_path / "out.sqlite").exists()


def test_conversion_stops_once_the_database_outgrows_the_room_left(tmp_path: Path) -> None:
    csv = tmp_path / "big.csv"
    csv.write_text("id,note\n" + "".join(f"{i},{'x' * 200}\n" for i in range(20_000)))
    with pytest.raises(UploadError, match="more space") as caught:
        build_database([("big.csv", csv)], tmp_path / "out.sqlite", max_bytes=200_000)
    assert isinstance(caught.value, UploadTooLarge)
    assert not (tmp_path / "out.sqlite").exists() and not list(tmp_path.glob("*.part"))
    assert build_database([("big.csv", csv)], tmp_path / "ok.sqlite", max_bytes=10**9)
