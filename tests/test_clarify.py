from datetime import date

import pytest

from querymind.clarify import (
    Option,
    Triage,
    asks_to_change_data,
    build_triage_messages,
    glossary_clarification,
    parse_triage,
    with_clarifications,
)
from querymind.docs import parse_docs
from querymind.pipeline import DEFINITIONS_HEADING

DOCS = parse_docs(
    {
        "glossary": [
            {"term": "gross revenue", "definition": "Before discounts."},
            {"term": "net revenue", "definition": "After discounts."},
            {
                "term": "revenue",
                "definition": "Either.",
                "options": ["gross revenue", "net revenue"],
            },
        ]
    }
)


def test_with_clarifications_appends_the_answers() -> None:
    assert with_clarifications(" Revenue? ", []) == "Revenue?"
    assert with_clarifications("Revenue?", ["net revenue", " "]) == (
        "Revenue?\nClarifications from the user:\n- net revenue"
    )


def test_glossary_clarification_offers_the_defined_options() -> None:
    clarification = glossary_clarification(DOCS, "What was revenue in 2025?")
    assert clarification is not None
    assert clarification.question == 'By "revenue", do you mean gross revenue or net revenue?'
    assert clarification.term == "revenue"
    assert clarification.options == (
        Option("gross revenue", "Before discounts."),
        Option("net revenue", "After discounts."),
    )
    assert glossary_clarification(DOCS, "What was net revenue in 2025?") is None
    answered = with_clarifications("What was revenue in 2025?", ["gross revenue"])
    assert glossary_clarification(DOCS, answered) is None


def test_parse_triage_decisions() -> None:
    assert parse_triage(Triage(decision="answer")).decision == "answer"
    unanswerable = parse_triage(Triage(decision="unanswerable", reason="No salary data."))
    assert (unanswerable.decision, unanswerable.reason) == ("unanswerable", "No salary data.")

    raw = Triage(decision="clarify", clarifying_question="Which year?", options=["2024", "2025"])
    clarify = parse_triage(raw)
    assert clarify.decision == "clarify" and clarify.clarification is not None
    assert [o.label for o in clarify.clarification.options] == ["2024", "2025"]


def test_parse_triage_falls_back_to_answering() -> None:
    one_option = Triage(decision="clarify", clarifying_question="Sure?", options=["yes"])
    assert parse_triage(one_option).decision == "answer"  # a question needs real choices
    two = Triage(decision="clarify", options=["a", "b"])
    assert parse_triage(two, allow_clarify=False).decision == "answer"
    assert parse_triage(None).decision == "answer"
    assert parse_triage({"decision": "unanswerable"}).reason  # a default reason is filled in


def test_triage_prompt_includes_context_and_stops_repeat_questions() -> None:
    system, human = build_triage_messages(
        "Revenue?", "CREATE TABLE t (x)", glossary="- net revenue: x", today=date(2026, 10, 1)
    )
    assert "unanswerable" in system.text
    assert "asks to change the data" in system.text  # write requests are declined, not answered
    assert "not a limit" in system.text  # asking for another calculation is answered as asked
    assert "suggest what they could ask instead" in system.text  # declines are helpful
    assert f"{DEFINITIONS_HEADING}:\n- net revenue: x" in human.text
    assert "Today: 2026-10-01" in human.text
    no_more, _ = build_triage_messages("q", "s", allow_clarify=False)
    assert "do not choose clarify" in no_more.text


@pytest.mark.parametrize(
    "message",
    [
        "Delete all the returns from the database",
        "please drop table orders",
        "Can you delete customer 5?",
        "Could you truncate payments",
        "update orders set status = 'shipped'",
        "INSERT INTO customers VALUES (1)",
    ],
)
def test_requests_to_change_data_are_recognised(message: str) -> None:
    assert asks_to_change_data(message)


@pytest.mark.parametrize(
    "message",
    [
        "Deleted orders in 2025?",
        "How many orders were updated last week?",
        "Add up revenue by month",
        "Create a chart of sales by month",
        "Which customers dropped off after their first order?",
        "Show the update history of order 7",
    ],
)
def test_ordinary_questions_are_not_mistaken_for_changes(message: str) -> None:
    assert not asks_to_change_data(message)


def test_a_triage_reply_that_flags_a_change_declines() -> None:
    result = parse_triage(Triage(decision="answer", changes_data=True))
    assert result.decision == "unanswerable" and "only reads data" in result.reason


def test_triage_sees_how_tables_connect_and_which_dates_the_data_covers() -> None:
    system, human = build_triage_messages(
        "Running revenue for 2025?",
        "CREATE TABLE orders (x)",
        links="- orders.store_id → stores.store_id",
        coverage="- orders.order_date: 2024-01-01 to 2025-12-31",
    )
    assert "How the tables connect:\n- orders.store_id → stores.store_id" in human.text
    assert "Dates the data covers" in human.text and "2025-12-31" in human.text
    assert "several joins in a row are fine" in system.text  # look for a join path first
    assert "never decline because of dates" in system.text.lower()
    assert "something close to it" in system.text  # answer with the nearest reading
    assert "nothing in the data relates" in system.text  # the only reason to decline
    assert "not a reason to decline" in system.text  # vague wording: clarify or answer
    _, plain = build_triage_messages("q", "s")
    assert "How the tables connect" not in plain.text and "Dates the data covers" not in plain.text
