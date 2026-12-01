import csv
import io
import json
import sqlite3
from pathlib import Path

import pytest
from openpyxl import load_workbook

from querymind.exports import FORMATS, export_file, file_name

COLUMNS = ("city", "orders", "revenue", "note")
ROWS = [
    ("Leeds", 3, 120.5, '=HYPERLINK("http://evil")'),
    ("Bath", 1, 40.0, None),
    ("York", 2, 75.25, "plain"),
]


def test_csv_neutralises_formulas() -> None:
    data, media_type = export_file(COLUMNS, ROWS, "csv")
    assert media_type == "text/csv"
    lines = list(csv.reader(io.StringIO(data.decode())))
    assert lines[0] == list(COLUMNS)
    assert lines[1] == ["Leeds", "3", "120.5", '\'=HYPERLINK("http://evil")']
    assert lines[2][3] == ""


def test_excel_keeps_numbers_and_neutralises_formulas() -> None:
    data, _ = export_file(COLUMNS, ROWS, "xlsx")
    sheet = load_workbook(io.BytesIO(data)).active
    values = [[cell.value for cell in row] for row in sheet.iter_rows()]
    assert values[0] == list(COLUMNS)
    assert sheet["A1"].font.bold
    assert values[1] == ["Leeds", 3, 120.5, '\'=HYPERLINK("http://evil")']  # text, not a formula
    assert values[2] == ["Bath", 1, 40.0, None]


def test_json_is_a_list_of_rows() -> None:
    data, media_type = export_file(COLUMNS, ROWS, "json")
    assert media_type == "application/json"
    assert json.loads(data)[0] == {
        "city": "Leeds",
        "orders": 3,
        "revenue": 120.5,
        "note": '=HYPERLINK("http://evil")',  # JSON is data, not a spreadsheet: kept as is
    }


def test_sqlite_has_one_typed_table(tmp_path: Path) -> None:
    data, _ = export_file(COLUMNS, ROWS, "sqlite")
    path = tmp_path / "result.sqlite"
    path.write_bytes(data)
    with sqlite3.connect(path) as conn:
        types = {row[1]: row[2] for row in conn.execute("PRAGMA table_info(result)")}
        rows = conn.execute("SELECT * FROM result").fetchall()
    assert types == {"city": "TEXT", "orders": "INTEGER", "revenue": "REAL", "note": "TEXT"}
    assert rows == ROWS


def test_repeated_and_awkward_column_names_still_export(tmp_path: Path) -> None:
    columns = ("COUNT(*)", "name", "name")
    data, _ = export_file(columns, [(2, "a", "b")], "sqlite")
    path = tmp_path / "x.sqlite"
    path.write_bytes(data)
    with sqlite3.connect(path) as conn:
        names = [row[1] for row in conn.execute("PRAGMA table_info(result)")]
    assert names == ["COUNT(*)", "name", "name_2"]


def test_files_are_named_after_the_question() -> None:
    assert (
        file_name("What was net revenue in 2025?", "retail", "xlsx")
        == "what-was-net-revenue-in-2025.xlsx"
    )
    assert file_name(None, "retail", "csv") == "retail-result.csv"
    assert file_name("???", "retail", "json") == "retail-result.json"
    assert len(file_name("x" * 300, "retail", "csv")) <= 64


def test_unknown_formats_are_refused() -> None:
    assert set(FORMATS) == {"csv", "xlsx", "json", "sqlite"}
    with pytest.raises(ValueError):
        export_file(COLUMNS, ROWS, "pdf")
