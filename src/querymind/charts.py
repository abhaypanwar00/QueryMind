"""Suggest a chart for a query result from its shape, without asking a model.

one number                         -> metric
dates (or years) + numbers         -> line chart (bars also fit)
up to 30 categories + numbers      -> bar chart (a pie also fits up to 8 positive parts)
anything else                      -> table only

Identifier columns (`id`, `doctor_id`, `DoctorID`) are labels, never measures: plotting them next
to a count draws a meaningless series. One can still be the category when nothing else names rows.

Measures on different scales do not share a chart: a percentage, rate or growth column is shown on
its own, and otherwise only measures within `MAX_SCALE_RATIO` of the first one are drawn together.
A chart type named in the question ("as a pie chart") is used when the data fits it. `options`
lists every type that fits, for a chart-type switch.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

ChartType = Literal["metric", "line", "bar", "pie"]
MAX_BARS = 30
MAX_PIE_SLICES = 8
MAX_SERIES = 3
MAX_SCALE_RATIO = 10
_DATE = re.compile(r"^\d{4}(-\d{2}){0,2}$|^\d{4}-Q[1-4]$")
_ID = re.compile(r"(^|_)id$|[a-z0-9](Id|ID)$")
_RATIO = re.compile(r"pct|percent|rate|ratio|share|growth|margin|change", re.I)
_ASKED = {
    "pie": re.compile(r"\b(pie|donut|doughnut)\b", re.I),
    "line": re.compile(r"\bline\s*(chart|graph)\b", re.I),
    "bar": re.compile(r"\b(bar|column)\s*(chart|graph)\b", re.I),
}


@dataclass(frozen=True)
class ChartSpec:
    type: ChartType
    x: str | None  # category or date column (None for a metric)
    y: tuple[str, ...]  # numeric columns
    options: tuple[str, ...] = field(default=(), compare=False)  # every chart type that fits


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


def _is_id(column: str) -> bool:
    return bool(_ID.search(column) or _ID.search(column.lower()))


def _common_scale(
    columns: Sequence[str], rows: Sequence[Sequence[Any]], numeric: list[int]
) -> tuple[str, ...]:
    """The measures to draw together: a ratio-like column alone, or those on the first's scale."""
    ratios = [i for i in numeric if _RATIO.search(columns[i])]
    if ratios and len(ratios) < len(numeric):
        return (columns[ratios[0]],)

    def size(i: int) -> float:
        return max((abs(v) for v in _values(rows, i)), default=0.0)

    first = size(numeric[0]) or 1.0
    kept = [
        i
        for i in numeric
        if size(i) and max(size(i), first) / min(size(i), first) <= MAX_SCALE_RATIO
    ]
    return tuple(columns[i] for i in (kept or numeric[:1])[:MAX_SERIES])


def suggest_chart(
    columns: Sequence[str], rows: Sequence[Sequence[Any]], question: str = ""
) -> ChartSpec | None:
    if not rows or not columns:
        return None
    if len(rows) == 1 and len(columns) == 1 and _numeric(_values(rows, 0)):
        return ChartSpec("metric", None, (columns[0],), ("metric",))
    if len(rows) < 2:
        return None
    numbers = [i for i in range(len(columns)) if _numeric(_values(rows, i))]
    ids = [i for i in numbers if _is_id(columns[i])]
    numeric = [i for i in numbers if i not in ids]
    others = [i for i in range(len(columns)) if i not in numbers]
    if len(others) == 1:
        x = others[0]
    elif not others and len(ids) == 1:  # e.g. doctor_id, appointments
        x = ids[0]
    elif not others and not ids and len(columns) >= 2 and _dates(_values(rows, 0)):  # year, total
        x, numeric = 0, numeric[1:]
    else:
        return None
    if not numeric:
        return None
    y = _common_scale(columns, rows, numeric)
    if _dates(_values(rows, x)):
        options: tuple[str, ...] = ("line", "bar") if len(rows) <= MAX_BARS else ("line",)
    elif len(rows) <= MAX_BARS:
        values = _values(rows, columns.index(y[0]))
        pie = len(y) == 1 and len(rows) <= MAX_PIE_SLICES and all(v > 0 for v in values)
        options = ("bar", "pie") if pie else ("bar",)
    else:
        return None
    chosen = next(
        (kind for kind, asked in _ASKED.items() if kind in options and asked.search(question)),
        options[0],
    )
    return ChartSpec(chosen, columns[x], y, options)  # type: ignore[arg-type]
