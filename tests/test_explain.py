from datetime import date
from pathlib import Path

from querymind.explain import (
    EXPLAIN_SYSTEM_PROMPT,
    ExplanationModel,
    build_explain_messages,
    parse_explanation,
)
from querymind.pipeline import DEFINITIONS_HEADING
from querymind.sandbox import QueryResult


def test_explain_prompt_shows_question_sql_and_result() -> None:
    result = QueryResult(("n",), [(i,) for i in range(12)], False, 0.0)
    _, human = build_explain_messages(
        "How many?", "SELECT n FROM t", result, "- AOV: x", date(2026, 10, 1)
    )
    assert human.text.startswith(f"{DEFINITIONS_HEADING}:\n- AOV: x\n\nDates (use these")
    assert "```sql\nSELECT n FROM t\n```" in human.text
    assert "(more rows not shown)" not in human.text  # all 12 rows fit


def test_parse_explanation_cleans_items_and_rejects_empty() -> None:
    raw = ExplanationModel(summary=" 42 orders. ", steps=["Count orders.", " "], assumptions=[])
    explanation = parse_explanation(raw)
    assert explanation is not None
    assert (explanation.summary, explanation.steps, explanation.assumptions) == (
        "42 orders.",
        ("Count orders.",),
        (),
    )
    assert parse_explanation(ExplanationModel(summary=" ")) is None
    assert parse_explanation(None) is None
    assert parse_explanation({"summary": "ok"}) is not None


def test_unusual_spaces_from_the_model_become_plain_spaces() -> None:
    raw = ExplanationModel(
        summary="Orders\u202fin  2025.",
        steps=["Between January\u202f1\u202f2025 and December\u00a031\u00a02025."],
    )
    explanation = parse_explanation(raw)
    assert explanation is not None
    assert explanation.summary == "Orders in 2025."
    assert explanation.steps == ("Between January 1 2025 and December 31 2025.",)


MONTHS = [
    ("2025-01", 88039.67),
    ("2025-02", 84008.13),
    ("2025-10", 180876.82),
    ("2025-11", 303658.91),
    ("2025-12", 312410.93),
]


def test_the_summary_sees_the_extremes_and_total_of_every_row() -> None:
    rows = [(f"2025-{m:02d}", 100000.0 + m) for m in range(1, 11)] + MONTHS[3:]
    result = QueryResult(("month", "net_revenue"), rows, False, 0.0)
    system, human = build_explain_messages("Monthly net revenue in 2025", "SELECT 1", result)
    assert "highest: 2025-12 = 312,410.93" in human.text  # the 12th row, past the old preview
    assert "lowest: 2025-01 = 100,001" in human.text
    assert "2025-12" in human.text.split("Column summary")[0]  # every row is shown
    assert "column summary" in system.content.lower()


def test_a_partial_result_is_never_described_as_complete() -> None:
    rows = [(i, float(i)) for i in range(60)]
    result = QueryResult(("id", "amount"), rows, True, 0.0)
    system, human = build_explain_messages("List every order item", "SELECT 1", result)
    assert "first 50 rows" in human.text and "not the whole result" in human.text
    assert "all" in system.content and "partial" in system.content
    assert "how many rows you were shown" in system.content  # not "here are the first 50"

    # With the full count known, the summary can describe the whole result.
    _, counted = build_explain_messages(
        "List every order item", "SELECT 1", result, total_rows=36831
    )
    assert "The full result has 36,831 rows" in counted.text


def test_the_explainer_is_told_the_full_row_count(shop_db: Path) -> None:
    from querymind.engines import as_database, count_rows

    database = as_database(shop_db)
    assert count_rows(database, "SELECT name FROM customers") == 3
    assert count_rows(database, "SELECT nope FROM customers") is None


def test_the_explanation_knows_which_dates_the_data_covers() -> None:
    result = QueryResult(("year", "revenue"), [("2025", 1.0), ("2026", 2.0)], False, 0.0)
    coverage = "- orders.order_date: 2024-10-01 to 2026-09-30"
    system, human = build_explain_messages("2026 vs 2025?", "SELECT 1", result, coverage=coverage)
    assert f"Dates covered by the data:\n{coverage}" in human.text
    assert "only partly" in system.content


def test_the_explanation_carries_a_short_title_for_the_result() -> None:
    raw = ExplanationModel(summary="Revenue rose.", title="  Net revenue  by month, 2025. ")
    explanation = parse_explanation(raw)
    assert explanation is not None
    assert explanation.title == "Net revenue by month, 2025"
    assert parse_explanation(ExplanationModel(summary="ok")).title == ""
    assert "title:" in EXPLAIN_SYSTEM_PROMPT


def test_the_summary_writes_money_in_the_databases_currency() -> None:
    result = QueryResult(("revenue",), [(14806922.35,)], False, 0.0)
    system, human = build_explain_messages("Revenue?", "SELECT 1", result, currency="INR")
    assert "Money in this data is in INR (₹)" in human.text
    assert "thousands separators" in system.content
    assert "never add a currency symbol" in system.content.lower()
    _, plain = build_explain_messages("Revenue?", "SELECT 1", result)
    assert "Money in this data" not in plain.text
