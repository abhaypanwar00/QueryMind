from datetime import date

import pytest

from querymind.conversation import (
    HistoryTurn,
    Rewrite,
    build_rewrite_messages,
    parse_rewrite,
    previous_query_section,
    render_history,
)

PROFIT = HistoryTurn(
    question="Which product had the highest profit in 2025 and 2026?",
    sql="SELECT product_name FROM products LIMIT 1",
    columns=("product_name",),
    rows=(("Aurora Lamp",),),
    row_count=1,
    summary="The Aurora Lamp had the highest profit.",
)


def test_render_history_numbers_turns_and_previews_results() -> None:
    text = render_history([PROFIT, HistoryTurn("How many orders in 2025?")])
    assert text.splitlines()[:4] == [
        "Question 1: Which product had the highest profit in 2025 and 2026?",
        "SQL: SELECT product_name FROM products LIMIT 1",
        "Result: 1 row(s), columns product_name; first rows: (Aurora Lamp)",
        "Answer: The Aurora Lamp had the highest profit.",
    ]
    assert text.endswith("Question 2: How many orders in 2025?")


def test_render_history_drops_the_oldest_turns_to_fit() -> None:
    turns = [HistoryTurn(f"Question number {i} " + "x" * 80) for i in range(10)]
    text = render_history(turns, max_chars=300)
    assert "number 9" in text and "number 0" not in text
    assert len(text) <= 300


def test_long_sql_and_values_are_shortened() -> None:
    turn = HistoryTurn("q", sql="SELECT " + "a, " * 1000, columns=("c",), rows=(("v" * 100,),))
    text = render_history([turn])
    assert len(text) < 1_700 and "…" in text


def test_rewrite_prompt_has_the_conversation_dates_and_message() -> None:
    system, human = build_rewrite_messages("and in 2026?", [PROFIT], date(2026, 10, 1))
    assert "answered on its own" in system.text and "depends_on_history" in system.text
    assert human.text.startswith("Conversation so far:\nQuestion 1:")
    assert "Today: 2026-10-01" in human.text
    assert human.text.endswith("Latest message: and in 2026?")


def test_parse_rewrite() -> None:
    follow = parse_rewrite(
        Rewrite(
            question="For 2025 and 2026 separately, which  product ...?", depends_on_history=True
        ),
        "show them separately",
    )
    assert (follow.question, follow.follow_up) == (
        "For 2025 and 2026 separately, which product ...?",
        True,
    )
    same = parse_rewrite(
        Rewrite(question="How many orders?", depends_on_history=True), "How many orders?"
    )
    assert not same.follow_up  # unchanged text is not a follow-up, whatever the flag says
    assert parse_rewrite(None, " and in 2026? ").question == "and in 2026?"
    assert parse_rewrite({"question": " "}, "q").question == "q"


def test_previous_query_section_uses_the_latest_turn_with_sql() -> None:
    assert previous_query_section([PROFIT, HistoryTurn("declined question")]).startswith(
        "Question: Which product had the highest profit"
    )
    assert previous_query_section([HistoryTurn("no sql")]) == ""


def test_assumptions_of_earlier_answers_are_part_of_the_conversation() -> None:
    from querymind.conversation import HistoryTurn, render_history

    turn = HistoryTurn(
        "Top product by profit?", sql="SELECT 1", assumptions=("Refunds are not subtracted.", " ")
    )
    assert "Assumptions: Refunds are not subtracted." in render_history([turn])


def test_rewrites_say_when_the_message_is_about_an_earlier_answer() -> None:
    from querymind.conversation import Rewrite, parse_rewrite

    raw = Rewrite(
        question="How was profit computed?", depends_on_history=True, about_previous_answer=True
    )
    assert parse_rewrite(raw, "how did you get that?").about_previous_answer
    assert not parse_rewrite(
        Rewrite(question="q", depends_on_history=True), "m"
    ).about_previous_answer
    assert not parse_rewrite(None, "m").about_previous_answer


@pytest.mark.parametrize(
    "message",
    [
        "can you give an example from the data for this refund calculation thing",
        "Show me the numbers behind it",
        "break it down by month",
        "can you show the actual figures for each product?",
        "list the rows you used",
    ],
)
def test_requests_to_see_data_are_not_treated_as_questions_about_the_answer(message: str) -> None:
    from querymind.conversation import Rewrite, asks_for_data, parse_rewrite

    assert asks_for_data(message)
    raw = Rewrite(question=message, depends_on_history=True, about_previous_answer=True)
    assert not parse_rewrite(raw, message).about_previous_answer


@pytest.mark.parametrize(
    "message",
    [
        "have you considered refunds too for calculating profit",
        "is this for 2025 and 2026 combined or separately?",
        "why is 2026 so low?",
        "what does the assumption about cancelled orders mean?",
    ],
)
def test_questions_about_the_method_stay_questions_about_the_answer(message: str) -> None:
    from querymind.conversation import asks_for_data

    assert not asks_for_data(message)


def test_explanations_keep_earlier_details_answer_the_question_asked_and_never_invent_numbers() -> (
    None
):
    from querymind.conversation import HistoryTurn, build_discussion_messages

    earlier = HistoryTurn(
        "Top product by profit in 2025 and 2026? (each year separately)", sql="SELECT 1"
    )
    system, human = build_discussion_messages("combined or separately?", "", [earlier])
    rules = system.content
    assert "clarification the user chose" in rules and "each year separately" in human.content
    assert "either/or" in rules  # name the option instead of answering "No"
    assert "made-up" in rules or "invent" in rules
    assert "show the values" in rules  # suggestions ask to see the numbers behind the answer


def test_suggestions_keep_the_choices_the_user_made_earlier() -> None:
    from querymind.conversation import Discussion, HistoryTurn, keep_earlier_choices

    earlier = [
        HistoryTurn(
            "Top product by profit in 2025 and 2026?",
            sql="SELECT 1",
            clarifications=("Separately for each year (2025 and 2026)",),
        )
    ]
    dropped = Discussion(
        answer="No.", suggested_question="Top product in 2025 and 2026 after refunds?"
    )
    kept = keep_earlier_choices(dropped, earlier)
    assert kept.suggested_question == (
        "Top product in 2025 and 2026 after refunds? (Separately for each year (2025 and 2026))"
    )
    already = Discussion(
        answer="No.", suggested_question="Top product, separately for each year (2025 and 2026)?"
    )
    assert keep_earlier_choices(already, earlier) == already
    none = Discussion(answer="No.")
    assert keep_earlier_choices(none, earlier) == none


def test_what_querymind_asked_back_is_part_of_the_conversation() -> None:
    from querymind.conversation import REWRITE_SYSTEM_PROMPT, HistoryTurn, render_history

    turn = HistoryTurn(
        "Name the product with the highest profit in 2025 and 2026.",
        asked="Combined across both years, or the top product for each year separately?",
    )
    text = render_history([turn])
    assert "QueryMind asked: Combined across both years, or the top product for each year" in text
    assert "answers a question QueryMind asked" in REWRITE_SYSTEM_PROMPT
    assert '"highest"' in REWRITE_SYSTEM_PROMPT  # limits such as "highest" are kept


def test_why_questions_get_a_breakdown_to_ask() -> None:
    from querymind.conversation import DISCUSS_SYSTEM_PROMPT

    assert "why" in DISCUSS_SYSTEM_PROMPT and "breaks the result down" in DISCUSS_SYSTEM_PROMPT
