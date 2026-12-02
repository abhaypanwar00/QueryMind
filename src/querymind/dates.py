"""Resolve relative periods ("last quarter", "this year") into exact dates for the prompt.

Language models are unreliable at calendar arithmetic, so the ranges are computed here and handed
to every step that reads the question.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def _quarter_start(d: date) -> date:
    return date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)


def _quarter(d: date) -> str:
    return f"Q{(d.month - 1) // 3 + 1} {d.year}"


def _span(start: date, end: date) -> str:
    return f"{start.isoformat()} to {end.isoformat()}"


@dataclass(frozen=True)
class RelativeRange:
    """A relative period ("last quarter") and the exact dates it covers, inclusive."""

    label: str  # as shown to the model, e.g. "Last quarter (Q3 2026)"
    phrase: str  # how a question says it, e.g. "last quarter"
    start: date
    end: date


def relative_ranges(today: date) -> list[RelativeRange]:
    """The exact range of each common relative period on `today`."""
    month = _month_start(today)
    last_month = _month_start(month - timedelta(days=1))
    quarter = _quarter_start(today)
    last_quarter = _quarter_start(quarter - timedelta(days=1))
    next_quarter = date(quarter.year + (quarter.month == 10), (quarter.month + 2) % 12 + 1, 1)
    ranges = [
        RelativeRange("This month", "this month", month, _next_month(month) - timedelta(days=1)),
        RelativeRange("Last month", "last month", last_month, month - timedelta(days=1)),
        RelativeRange(
            f"This quarter ({_quarter(quarter)})",
            "this quarter",
            quarter,
            next_quarter - timedelta(days=1),
        ),
        RelativeRange(
            f"Last quarter ({_quarter(last_quarter)})",
            "last quarter",
            last_quarter,
            quarter - timedelta(days=1),
        ),
        RelativeRange("This year", "this year", date(today.year, 1, 1), date(today.year, 12, 31)),
        RelativeRange(
            "Last year", "last year", date(today.year - 1, 1, 1), date(today.year - 1, 12, 31)
        ),
    ]
    for days in (7, 30, 90):
        label = f"Last {days} days"
        ranges.append(RelativeRange(label, label.lower(), today - timedelta(days=days), today))
    return ranges


def date_reference(today: date) -> str:
    """Today's date and the exact range of each common relative period (inclusive)."""
    lines = [f"Today: {today.isoformat()} ({today.strftime('%A')})"]
    lines += [f"{r.label}: {_span(r.start, r.end)}" for r in relative_ranges(today)]
    return "\n".join(lines)


def dates_section(today: date) -> str:
    """The prompt section that pins relative periods to exact dates."""
    return f"Dates (use these exact ranges for relative periods):\n{date_reference(today)}"
