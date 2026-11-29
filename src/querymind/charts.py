"""Suggest a chart for a query result from its shape, without asking a model.

one number                         -> metric
dates (or years) + numbers         -> line chart
up to 30 categories + numbers      -> bar chart
anything else                      -> table only
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

ChartType = Literal["metric", "line", "bar"]
MAX_BARS = 30
MAX_SERIES = 3
_DATE = re.compile(r"^\d{4}(-\d{2}){0,2}$|^\d{4}-Q[1-4]$")


@dataclass(frozen=True)
class ChartSpec:
    type: ChartType
    x: str | None  # category or date column (None for a metric)
    y: tuple[str, ...]  # numeric columns


def _values(rows: Sequence[Sequence[Any]], i: int) -> list[Any]:
    return [row[i] for row in rows if row[i] is not None]


def _numeric(values: list[Any]) -> bool:
    return bool(values) and all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in values
    )


def _dates(values: list[Any]) -> bool:
    if values and all(isinstance(v, str) and _DATE.match(v) for v in values):
        return True
    return bool(values) and all(isinstance(v, int) and 1900 <= v <= 2100 for v in values)


def suggest_chart(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> ChartSpec | None:
    if not rows or not columns:
        return None
    if len(rows) == 1 and len(columns) == 1 and _numeric(_values(rows, 0)):
        return ChartSpec("metric", None, (columns[0],))
    if len(rows) < 2:
        return None
    numeric = [c for i, c in enumerate(columns) if _numeric(_values(rows, i))]
    others = [i for i, c in enumerate(columns) if c not in numeric]
    if len(others) == 1:
        x = others[0]
        y = tuple(numeric[:MAX_SERIES])
        if not y:
            return None
        if _dates(_values(rows, x)):
            return ChartSpec("line", columns[x], y)
        if len(rows) <= MAX_BARS:
            return ChartSpec("bar", columns[x], y)
        return None
    if not others and len(columns) >= 2 and _dates(_values(rows, 0)):  # e.g. year, total
        return ChartSpec("line", columns[0], tuple(columns[1 : 1 + MAX_SERIES]))
    return None
