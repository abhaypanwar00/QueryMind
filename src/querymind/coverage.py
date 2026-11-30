"""Which dates a database covers, so answers can say when a period is only partly in the data.

"2026 vs 2025" means little if the data ends in September 2026, and "revenue in 2030" has no answer
at all. The earliest and latest value of each date-like column are read once per database (with a
short time limit, at most `MAX_COLUMNS` columns), and used to warn about partial periods and to
decline questions about years the data does not reach.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any

from querymind.engines import Database
from querymind.sandbox import SQLExecutionError
from querymind.schema import Schema, quote_identifier

MAX_COLUMNS = 10
TIMEOUT_S = 5.0
_DATE_NAME = re.compile(r"(^|_)(date|day|time|timestamp)$|_(at|on)$|^(date|day|time)(_|$)", re.I)
_DATE_TYPE = re.compile(r"date|time", re.I)
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_YEAR = re.compile(r"\b(1[89]\d{2}|2[01]\d{2})\b")
_COUNT_BEFORE = re.compile(
    r"\b(top|first|last|bottom|over|under|above|below|than|least|most|limit|show|list)\s+$", re.I
)


@dataclass(frozen=True)
class Coverage:
    columns: tuple[tuple[str, date, date], ...]  # ("orders.order_date", first, last)

    @property
    def first(self) -> date:
        return min(c[1] for c in self.columns)

    @property
    def last(self) -> date:
        return max(c[2] for c in self.columns)

    def text(self) -> str:
        return "\n".join(
            f"- {name}: {first.isoformat()} to {last.isoformat()}"
            for name, first, last in self.columns
        )

    def describe(self) -> str:
        return f"{self.first:%B %Y} to {self.last:%B %Y}"


def _as_date(value: Any) -> date | None:
    if isinstance(value, date):
        return value
    if isinstance(value, str) and (m := _ISO.match(value.strip())):
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def compute_coverage(database: Database, schema: Schema) -> Coverage | None:
    """The date range of each date-like column (None when the data has no dates)."""
    found = []
    candidates = [
        (table.name, column.name)
        for table in schema.tables
        for column in table.columns
        if _DATE_NAME.search(column.name) or _DATE_TYPE.search(column.type or "")
    ][:MAX_COLUMNS]
    for table, column in candidates:
        col = quote_identifier(column, database.dialect)
        sql = f"SELECT MIN({col}), MAX({col}) FROM {quote_identifier(table, database.dialect)}"
        try:
            rows = database.execute(sql, timeout_s=TIMEOUT_S, max_rows=1).rows
        except SQLExecutionError:
            continue  # a slow or unusual column is skipped
        if not rows:
            continue
        first, last = _as_date(rows[0][0]), _as_date(rows[0][1])
        if first and last:
            found.append((f"{table}.{column}", first, last))
    return Coverage(tuple(found)) if found else None


def years_outside(text: str, first: date, last: date) -> list[int]:
    """The years a question names when none of them is in [first, last]; else an empty list."""
    years = sorted(
        {
            int(m.group(1))
            for m in _YEAR.finditer(text)
            if not _COUNT_BEFORE.search(text[: m.start()])  # "top 2000 products" is a count
        }
    )
    if not years or any(first.year <= y <= last.year for y in years):
        return []
    return years
