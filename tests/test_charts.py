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


def test_a_percentage_is_charted_on_its_own() -> None:
    columns = ["month", "order_count", "prev_month_count", "mom_growth_pct"]
    rows = [
        ("2025-01", 425, None, None),
        ("2025-02", 390, 425, -8.2),
        ("2025-11", 1596, 792, 101.5),
    ]
    assert suggest_chart(columns, rows) == ChartSpec("line", "month", ("mom_growth_pct",))


def test_only_measures_on_a_common_scale_share_a_chart() -> None:
    columns = ["channel", "revenue", "orders"]
    rows = [("web", 1_047_034.6, 4773), ("app", 755_100.9, 3415)]
    assert suggest_chart(columns, rows) == ChartSpec("bar", "channel", ("revenue",))


def test_pie_charts_fit_a_few_positive_parts_and_are_used_when_asked() -> None:
    columns, rows = (
        ["status", "orders"],
        [("delivered", 20054), ("cancelled", 879), ("returned", 750)],
    )
    plain = suggest_chart(columns, rows)
    assert plain == ChartSpec("bar", "status", ("orders",)) and plain.options == ("bar", "pie")
    asked = suggest_chart(columns, rows, question="Show orders by status as a pie chart")
    assert asked == ChartSpec("pie", "status", ("orders",))
    many = [(f"s{i}", i + 1) for i in range(12)]
    assert suggest_chart(columns, many, question="as a pie chart").type == "bar"  # too many
    negative = [("a", 5), ("b", -2)]
    assert suggest_chart(columns, negative).options == ("bar",)


def test_a_line_chart_can_be_asked_for_dates_and_offers_bars_too() -> None:
    spec = suggest_chart(["month", "n"], [("2025-01", 1), ("2025-02", 2)], question="bar chart")
    assert spec == ChartSpec("bar", "month", ("n",)) and spec.options == ("line", "bar")


def test_id_columns_are_never_measures() -> None:
    rows = [[1, "Dr Meera Brown", 68], [2, "Dr Deepak Mehta", 79], [3, "Dr Arjun Sharma", 63]]
    spec = suggest_chart(["doctor_id", "doctor_name", "appointments"], rows)
    assert spec is not None and spec.x == "doctor_name" and spec.y == ("appointments",)
    camel = suggest_chart(["DoctorID", "name", "visits"], rows)
    assert camel is not None and camel.y == ("visits",)


def test_an_id_column_can_be_the_only_label() -> None:
    spec = suggest_chart(["doctor_id", "appointments"], [[1, 68], [2, 79], [3, 63]])
    assert spec is not None and spec.x == "doctor_id" and spec.y == ("appointments",)
    assert suggest_chart(["id", "customer_id"], [[1, 5], [2, 6]]) is None  # nothing to measure
