"""Turn uploaded files into a SQLite database QueryMind can ask questions of.

Accepted uploads:

- one SQLite file (`.sqlite`, `.sqlite3`, `.db`), checked for damage and copied clean;
- CSV/TSV files, one table each, with column types worked out from the values;
- Excel workbooks (`.xlsx`, `.xlsm`), one table per sheet that has data.

Files are read in two passes (types first, then rows), so large uploads are never held in memory.
"""

from __future__ import annotations

import csv
import os
import re
import sqlite3
import zipfile
from collections.abc import Callable, Generator, Iterable, Iterator, Sequence
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from querymind.sandbox import connect_readonly

SQLITE_EXTENSIONS = frozenset({".sqlite", ".sqlite3", ".db"})
CSV_EXTENSIONS = frozenset({".csv", ".tsv"})
EXCEL_EXTENSIONS = frozenset({".xlsx", ".xlsm"})
SUPPORTED_EXTENSIONS = SQLITE_EXTENSIONS | CSV_EXTENSIONS | EXCEL_EXTENSIONS

MAX_FILES = 20
MAX_COLUMNS = 1000
# A workbook is a zip file: a small upload can unpack to gigabytes. openpyxl holds a workbook's
# shared strings in memory, so both they and the whole workbook are limited once unpacked.
MAX_SHARED_STRINGS_BYTES = 128 * 1024 * 1024
MAX_EXCEL_UNPACKED_BYTES = 2 * 1024 * 1024 * 1024
_SQLITE_HEADER = b"SQLite format 3\x00"
_BATCH = 5000
_INT = re.compile(r"[+-]?(0|[1-9]\d*)")  # leading zeros (zip codes, ids) stay text
# Numbers written with a decimal comma, as in many European exports: "10,5" or "1.234,56".
_COMMA_DECIMAL = re.compile(r"[+-]?(\d{1,3}(\.\d{3})+|\d+),\d+")
_REAL_COMMA = "REAL_COMMA"  # a column of such numbers; created as REAL
_REAL = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?")


class UploadError(ValueError):
    """An upload that cannot be turned into a database; the message is safe to show."""


class UploadTooLarge(UploadError):
    """The database being built outgrew the space it may take."""


@dataclass
class _Table:
    name: str
    header: list[str]
    rows: Callable[[], Iterator[Sequence[Any]]]  # called once per pass


def table_name(name: str) -> str:
    """A tidy lowercase SQL name: `Sales 2025` -> `sales_2025`, `2025 sales` -> `t_2025_sales`."""
    cleaned = re.sub(r"\W+", "_", name.strip().lower()).strip("_")
    if not cleaned:
        return "data"
    return f"t_{cleaned}" if cleaned[0].isdigit() else cleaned


def build_database(
    files: Sequence[tuple[str, Path]], target: Path, max_bytes: int | None = None
) -> list[dict[str, Any]]:
    """Convert `files` (original name, saved path) into a new SQLite file at `target`.

    Returns one `{"table", "rows", "columns"}` summary per table. Conversion stops with
    UploadTooLarge as soon as the database grows past `max_bytes`. Nothing is left at `target`
    when the upload is refused.
    """
    if not files:
        raise UploadError("Choose at least one file.")
    if len(files) > MAX_FILES:
        raise UploadError(f"Upload at most {MAX_FILES} files at a time.")
    kinds = [_kind(name) for name, _ in files]
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    try:
        if "sqlite" in kinds:
            if len(files) > 1:
                raise UploadError("A SQLite database has to be uploaded on its own.")
            summary = _copy_sqlite(files[0][0], files[0][1], part)
            _check_size(part, max_bytes)
        else:
            summary = _write_tables(_tables(files, kinds), part, max_bytes)
        os.replace(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return summary


def _kind(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix in SQLITE_EXTENSIONS:
        return "sqlite"
    if suffix in CSV_EXTENSIONS:
        return "csv"
    if suffix in EXCEL_EXTENSIONS:
        return "excel"
    hint = " Save it as .xlsx first." if suffix == ".xls" else ""
    allowed = ", ".join(sorted(SUPPORTED_EXTENSIONS))
    raise UploadError(f"Unsupported file type: {name}. Use {allowed}.{hint}")


# --- SQLite ---------------------------------------------------------------------------------------


def _copy_sqlite(name: str, path: Path, part: Path) -> list[dict[str, Any]]:
    with path.open("rb") as handle:
        if handle.read(len(_SQLITE_HEADER)) != _SQLITE_HEADER:
            raise UploadError(f"{name} is not a SQLite database.")
    try:
        with closing(connect_readonly(path)) as conn:
            check = conn.execute("PRAGMA quick_check").fetchone()
            if not check or check[0] != "ok":
                raise UploadError(f"{name} looks damaged (SQLite's integrity check failed).")
            tables = [r[0] for r in conn.execute(_TABLES_SQL)]
            if not tables:
                raise UploadError(f"{name} has no tables.")
            # A fresh, compact copy: no deleted leftovers, no write-ahead log beside it.
            conn.execute("VACUUM INTO ?", (str(part),))
    except sqlite3.DatabaseError as exc:
        raise UploadError(f"{name} looks damaged or is not a SQLite database.") from exc
    return _summarise(part)


_TABLES_SQL = (
    "SELECT name FROM sqlite_master"
    " WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
)


def _summarise(path: Path) -> list[dict[str, Any]]:
    with closing(connect_readonly(path)) as conn:
        summary = []
        for (name,) in conn.execute(_TABLES_SQL).fetchall():
            quoted = _quote(name)
            rows = conn.execute(f"SELECT count(*) FROM {quoted}").fetchone()[0]
            columns = len(conn.execute(f"PRAGMA table_info({quoted})").fetchall())
            summary.append({"table": name, "rows": rows, "columns": columns})
    return summary


# --- CSV and Excel --------------------------------------------------------------------------------


def _tables(files: Sequence[tuple[str, Path]], kinds: Sequence[str]) -> list[_Table]:
    tables: list[_Table] = []
    for (name, path), kind in zip(files, kinds, strict=True):
        found = _csv_table(name, path) if kind == "csv" else _excel_tables(name, path)
        tables.extend(found)
    if not tables:
        raise UploadError("These files have no rows to import.")
    taken: set[str] = set()
    for table in tables:
        table.name = _unique(table.name, taken)
    return tables


def _csv_table(name: str, path: Path) -> list[_Table]:
    encoding = _encoding(path)
    with path.open(encoding=encoding, newline="") as handle:
        sample = handle.read(64 * 1024)
    if not sample.strip():
        raise UploadError(f"{name} is empty.")
    if Path(name).suffix.lower() == ".tsv":
        dialect: Any = csv.excel_tab
    else:
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel

    def read() -> Iterator[list[str]]:
        with path.open(encoding=encoding, newline="") as handle:
            try:
                yield from (
                    row for row in csv.reader(handle, dialect) if any(v.strip() for v in row)
                )
            except csv.Error as exc:
                raise UploadError(f"{name} could not be read as CSV: {exc}.") from exc

    first = next(read(), None)
    if first is None:
        raise UploadError(f"{name} is empty.")
    table = _Table(table_name(Path(name).stem), first, lambda: _skip_first(read()))
    if next(table.rows(), None) is None:
        raise UploadError(f"{name} has a header but no rows.")
    return [table]


def _encoding(path: Path) -> str:
    """UTF-8 (with or without a byte-order mark) if it decodes, else Latin-1, which always does."""
    try:
        with path.open(encoding="utf-8-sig") as handle:
            while handle.read(1 << 20):
                pass
    except UnicodeDecodeError:
        return "latin-1"
    return "utf-8-sig"


def _check_size(part: Path, max_bytes: int | None) -> None:
    if max_bytes is not None and part.stat().st_size > max_bytes:
        raise UploadTooLarge("This upload needs more space than you have left.")


def _check_unpacked_size(name: str, path: Path) -> None:
    """Refuse a workbook that would unpack far beyond its size, before anything is unpacked. The
    sizes come from the zip's own records, which reading the files enforces."""
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
    except (zipfile.BadZipFile, OSError) as exc:
        raise UploadError(f"{name} is not a readable Excel workbook.") from exc
    shared = sum(m.file_size for m in members if m.filename.endswith("sharedStrings.xml"))
    total = sum(m.file_size for m in members)
    if shared > MAX_SHARED_STRINGS_BYTES or total > MAX_EXCEL_UNPACKED_BYTES:
        raise UploadError(
            f"{name} is too large once unpacked. Save its sheets as CSV files and upload those."
        )


def _excel_tables(name: str, path: Path) -> list[_Table]:
    from openpyxl import load_workbook

    _check_unpacked_size(name, path)
    try:
        book = load_workbook(path, read_only=True, data_only=True)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as exc:
        raise UploadError(f"{name} is not a readable Excel workbook.") from exc
    sheets = [sheet.title for sheet in book.worksheets]  # chart-only sheets have no cells
    book.close()

    def reader(sheet: str) -> Callable[[], Generator[Sequence[Any]]]:
        def read() -> Generator[Sequence[Any]]:
            workbook = load_workbook(path, read_only=True, data_only=True)
            try:
                worksheet = workbook[sheet]
                worksheet.reset_dimensions()  # some writers record a wrong sheet size
                for row in worksheet.iter_rows(values_only=True):
                    if any(_blank(v) is not None for v in row):
                        yield row
            finally:
                workbook.close()

        return read

    tables = []
    for sheet in sheets:
        read = reader(sheet)
        rows = read()
        first = next(rows, None)
        has_data = next(rows, None) is not None
        rows.close()
        if first is not None and has_data:
            header = ["" if v is None else str(v) for v in first]
            tables.append(_Table(table_name(sheet), header, lambda read=read: _skip_first(read())))
    return tables


def _skip_first(rows: Iterator[Sequence[Any]]) -> Iterator[Sequence[Any]]:
    next(rows, None)
    yield from rows


# --- Writing --------------------------------------------------------------------------------------


def _write_tables(
    tables: Iterable[_Table], part: Path, max_bytes: int | None = None
) -> list[dict[str, Any]]:
    summary = []
    with closing(sqlite3.connect(part)) as conn:
        for table in tables:
            width, types = _profile(table)
            names = _column_names(table.header, width)
            if width > MAX_COLUMNS:
                raise UploadError(f"{table.name} has {width} columns; the limit is {MAX_COLUMNS}.")
            columns = ", ".join(
                f"{_quote(n)} {'REAL' if t == _REAL_COMMA else t}"
                for n, t in zip(names, types, strict=True)
            )
            conn.execute(f"CREATE TABLE {_quote(table.name)} ({columns})")
            insert = f"INSERT INTO {_quote(table.name)} VALUES ({', '.join('?' * width)})"
            count = 0
            batch: list[list[Any]] = []
            for row in table.rows():
                batch.append([_convert(_cell(row, i), t) for i, t in enumerate(types)])
                if len(batch) >= _BATCH:
                    conn.executemany(insert, batch)
                    conn.commit()  # so the file's size shows what was written
                    _check_size(part, max_bytes)
                    count += len(batch)
                    batch.clear()
            conn.executemany(insert, batch)
            count += len(batch)
            conn.commit()
            _check_size(part, max_bytes)
            summary.append({"table": table.name, "rows": count, "columns": width})
    return summary


def _profile(table: _Table) -> tuple[int, list[str]]:
    """The table's width (ignoring empty trailing cells) and a SQLite type for every column."""
    width = _used_width(table.header)
    seen: list[set[str]] = []
    for row in table.rows():
        width = max(width, _used_width(row))
        while len(seen) < width:
            seen.append(set())
        for i, value in enumerate(row[:width]):
            kind = _value_kind(value)
            if kind:
                seen[i].add(kind)
    seen.extend(set() for _ in range(width - len(seen)))
    return width, [_column_type(kinds) for kinds in seen[:width]]


def _used_width(row: Sequence[Any]) -> int:
    width = len(row)
    while width and _blank(row[width - 1]) is None:
        width -= 1
    return width


def _value_kind(value: Any) -> str | None:
    value = _blank(value)
    if value is None:
        return None
    if isinstance(value, bool):
        return "int"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "real"
    if isinstance(value, str):
        text = value.strip()
        if _INT.fullmatch(text):
            return "int"
        if _REAL.fullmatch(text):
            return "real"
        if _COMMA_DECIMAL.fullmatch(text):
            return "comma"
    return "text"


def _column_type(kinds: set[str]) -> str:
    if kinds and kinds <= {"int"}:
        return "INTEGER"
    if kinds and kinds <= {"int", "real"}:
        return "REAL"
    if "comma" in kinds and kinds <= {"int", "comma"}:
        return _REAL_COMMA  # stored as REAL; "1.234,56" -> 1234.56
    return "TEXT"


def _convert(value: Any, column_type: str) -> Any:
    value = _blank(value)
    if value is None:
        return None
    if column_type == "INTEGER":
        return int(value.strip()) if isinstance(value, str) else int(value)
    if column_type == "REAL":
        return float(value.strip()) if isinstance(value, str) else float(value)
    if column_type == _REAL_COMMA:
        if isinstance(value, str):
            return float(value.strip().replace(".", "").replace(",", "."))
        return float(value)
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat(sep=" ")
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    return value if isinstance(value, str) else str(value)


def _blank(value: Any) -> Any:
    """None for an empty cell, else the value unchanged."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return value


def _cell(row: Sequence[Any], index: int) -> Any:
    return row[index] if index < len(row) else None


def _column_names(header: Sequence[str], width: int) -> list[str]:
    taken: set[str] = set()
    names = []
    for i in range(width):
        raw = header[i].strip() if i < len(header) and header[i] else ""
        names.append(_unique(raw or f"column_{i + 1}", taken))
    return names


def _unique(name: str, taken: set[str]) -> str:
    """`name`, or `name_2`, `name_3`, ... when it is already used (SQLite ignores case in names)."""
    candidate, n = name, 1
    while candidate.lower() in taken:
        n += 1
        candidate = f"{name}_{n}"
    taken.add(candidate.lower())
    return candidate


def _quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


with suppress(AttributeError):  # Python builds without a limit setter keep the default
    csv.field_size_limit(16 * 1024 * 1024)
