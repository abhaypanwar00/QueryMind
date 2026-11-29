import pytest

from querymind.charts import ChartSpec, suggest_chart


@pytest.mark.parametrize(
    ("columns", "rows", "expected"),
    [
        (["n"], [(42,)], ChartSpec("metric", None, ("n",))),
        (
            ["month", "revenue"],
            [("2026-01", 1.0), ("2026-02", 2.0)],
            ChartSpec("line", "month", ("revenue",)),
        ),
        (["year", "orders"], [(2025, 10), (2026, 12)], ChartSpec("line", "year", ("orders",))),
        (
            ["channel", "orders", "revenue"],
            [("web", 3, 9.5), ("app", 2, 4.0)],
            ChartSpec("bar", "channel", ("orders", "revenue")),
        ),
        (["name"], [("Ada",), ("Alan",)], None),
        (["name"], [("Ada",)], None),
        (["a", "b"], [("x", "y"), ("z", "w")], None),
        (["city", "n"], [(f"c{i}", i) for i in range(31)], None),  # too many bars
        (["n"], [], None),
        (["flag"], [(True,)], None),
    ],
)
def test_suggest_chart(columns: list[str], rows: list[tuple], expected: ChartSpec | None) -> None:
    assert suggest_chart(columns, rows) == expected


def test_nulls_are_ignored_when_judging_a_column() -> None:
    spec = suggest_chart(["day", "n"], [("2026-01-01", None), ("2026-01-02", 3)])
    assert spec == ChartSpec("line", "day", ("n",))
