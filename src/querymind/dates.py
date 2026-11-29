"""Resolve relative periods ("last quarter", "this year") into exact dates for the prompt.

Language models are unreliable at calendar arithmetic, so the ranges are computed here and handed
to every step that reads the question.
"""

from __future__ import annotations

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


def date_reference(today: date) -> str:
    """Today's date and the exact range of each common relative period (inclusive)."""
    month = _month_start(today)
    last_month = _month_start(month - timedelta(days=1))
    quarter = _quarter_start(today)
    last_quarter = _quarter_start(quarter - timedelta(days=1))
    next_quarter = date(quarter.year + (quarter.month == 10), (quarter.month + 2) % 12 + 1, 1)
    lines = [
        f"Today: {today.isoformat()} ({today.strftime('%A')})",
        f"This month: {_span(month, _next_month(month) - timedelta(days=1))}",
        f"Last month: {_span(last_month, month - timedelta(days=1))}",
        f"This quarter ({_quarter(quarter)}): {_span(quarter, next_quarter - timedelta(days=1))}",
        f"Last quarter ({_quarter(last_quarter)}): "
        f"{_span(last_quarter, quarter - timedelta(days=1))}",
        f"This year: {_span(date(today.year, 1, 1), date(today.year, 12, 31))}",
        f"Last year: {_span(date(today.year - 1, 1, 1), date(today.year - 1, 12, 31))}",
    ]
    for days in (7, 30, 90):
        lines.append(f"Last {days} days: {_span(today - timedelta(days=days), today)}")
    return "\n".join(lines)


def dates_section(today: date) -> str:
    """The prompt section that pins relative periods to exact dates."""
    return f"Dates (use these exact ranges for relative periods):\n{date_reference(today)}"
