from datetime import date

import pytest

from querymind.dates import date_reference


def lines(today: date) -> dict[str, str]:
    return dict(line.split(": ", 1) for line in date_reference(today).splitlines())


def test_periods_for_the_first_day_of_a_quarter() -> None:
    ref = lines(date(2026, 10, 1))
    assert ref["Today"] == "2026-10-01 (Thursday)"
    assert ref["This month"] == "2026-10-01 to 2026-10-31"
    assert ref["Last month"] == "2026-09-01 to 2026-09-30"
    assert ref["This quarter (Q4 2026)"] == "2026-10-01 to 2026-12-31"
    assert ref["Last quarter (Q3 2026)"] == "2026-07-01 to 2026-09-30"
    assert ref["Last year"] == "2025-01-01 to 2025-12-31"
    assert ref["Last 90 days"] == "2026-07-03 to 2026-10-01"


@pytest.mark.parametrize(
    ("today", "last_quarter", "this_quarter"),
    [
        (date(2026, 1, 15), "Last quarter (Q4 2025)", "This quarter (Q1 2026)"),
        (date(2026, 3, 31), "Last quarter (Q4 2025)", "This quarter (Q1 2026)"),
        (date(2026, 12, 31), "Last quarter (Q3 2026)", "This quarter (Q4 2026)"),
    ],
)
def test_quarter_boundaries(today: date, last_quarter: str, this_quarter: str) -> None:
    ref = lines(today)
    assert last_quarter in ref and this_quarter in ref


def test_leap_february() -> None:
    assert lines(date(2024, 3, 10))["Last month"] == "2024-02-01 to 2024-02-29"
