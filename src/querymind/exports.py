"""Query results as downloadable files: CSV, Excel, JSON or SQLite.

Text cells a spreadsheet would run as a formula ("=HYPERLINK(...)") get a leading quote in CSV and
Excel, as OWASP recommends; JSON and SQLite keep values as they are, since nothing runs them.
"""

from __future__ import annotations

import csv
import io
import json
import re
import sqlite3
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

FORMATS = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "json": "application/json",
    "sqlite": "application/vnd.sqlite3",
}
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
_MAX_NAME = 60


def plain_value(value: Any) -> Any:
    """Bytes become a short placeholder; everything else is kept."""
    return f"<{len(value)} bytes>" if isinstance(value, bytes) else value


def safe_cell(value: Any) -> Any:
    """Text a spreadsheet would run as a formula gets a leading quote."""
    if isinstance(value, str) and value.startswith(_FORMULA_START):
        return "'" + value
    return value


def _csv(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    writer.writerows([safe_cell(plain_value(v)) for v in row] for row in rows)
    return buffer.getvalue().encode()


def _xlsx(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font

    book = Workbook(write_only=True)
    sheet = book.create_sheet("Result")
    bold = Font(bold=True)
    header = []
    for name in columns:
        cell = WriteOnlyCell(sheet, value=name)
        cell.font = bold
        header.append(cell)
    sheet.append(header)
    for row in rows:
        sheet.append([_excel_value(v) for v in row])
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def _excel_value(value: Any) -> Any:
    value = safe_cell(plain_value(value))
    if isinstance(value, int | float | str) or value is None:
        return value
    return str(value)  # dates, decimals and anything else as their text


def _json(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    records = [dict(zip(columns, (plain_value(v) for v in row), strict=False)) for row in rows]
    return json.dumps(records, default=str, ensure_ascii=False, indent=1).encode()


def _sqlite_type(values: list[Any]) -> str:
    present = [v for v in values if v is not None]
    if present and all(isinstance(v, int) and not isinstance(v, bool) for v in present):
        return "INTEGER"
    if present and all(isinstance(v, int | float) and not isinstance(v, bool) for v in present):
        return "REAL"
    return "TEXT"


def _unique(columns: Sequence[str]) -> list[str]:
    seen: dict[str, int] = {}
    names = []
    for name in columns:
        count = seen.get(name.lower(), 0) + 1
        seen[name.lower()] = count
        names.append(name if count == 1 else f"{name}_{count}")
    return names


def _sqlite(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> bytes:
    names = _unique(columns)
    types = [_sqlite_type([row[i] for row in rows]) for i in range(len(names))]
    quoted = ", ".join(
        f'"{n.replace(chr(34), chr(34) * 2)}" {t}' for n, t in zip(names, types, strict=True)
    )
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "result.sqlite"
        conn = sqlite3.connect(path)
        try:
            conn.execute(f"CREATE TABLE result ({quoted})")
            marks = ", ".join("?" for _ in names)
            conn.executemany(
                f"INSERT INTO result VALUES ({marks})",
                ([_sqlite_value(v) for v in row] for row in rows),
            )
            conn.commit()
        finally:
            conn.close()
        return path.read_bytes()


def _sqlite_value(value: Any) -> Any:
    value = plain_value(value)
    return value if isinstance(value, int | float | str) or value is None else str(value)


_WRITERS = {"csv": _csv, "xlsx": _xlsx, "json": _json, "sqlite": _sqlite}


def export_file(
    columns: Sequence[str], rows: Sequence[Sequence[Any]], fmt: str
) -> tuple[bytes, str]:
    """The file's bytes and its media type."""
    if fmt not in _WRITERS:
        raise ValueError(f"Unknown export format {fmt!r}.")
    return _WRITERS[fmt](columns, rows), FORMATS[fmt]


def file_name(title: str | None, database: str, fmt: str) -> str:
    """A file name from the question ("what-was-net-revenue-in-2025.xlsx"), else the database's."""
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "").lower()).strip("-")[:_MAX_NAME].strip("-")
    stem = slug or re.sub(r"[^A-Za-z0-9._-]+", "-", database).strip("-") + "-result"
    return f"{stem}.{fmt}"
