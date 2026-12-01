from typing import Any

import pytest
from langchain_core.messages import AIMessage

from querymind.titles import MAX_CHARS, clean_title, fallback_title, generate_title


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Revenue by sales channel, 2025", "Revenue by sales channel, 2025"),
        ('"Top products by profit."', "Top products by profit"),
        ("Title: **monthly net revenue**", "Monthly net revenue"),
        ("Return rate by category\nExtra line", "Return rate by category"),
        ("", None),
        ("   ", None),
    ],
)
def test_model_titles_are_tidied(raw: str, expected: str | None) -> None:
    assert clean_title(raw) == expected


def test_long_model_titles_are_cut_at_a_word() -> None:
    title = clean_title("Revenue " * 30)
    assert title is not None and len(title) <= MAX_CHARS and not title.endswith(" ")


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "What was net revenue last quarter, by sales channel?",
            "Net revenue last quarter, by sales",
        ),
        ("Show me the top 5 products by profit", "Top 5 products by profit"),
        ("How many customers signed up in 2025?", "Customers signed up in 2025"),
        ("revenue?", "Revenue"),
        ("?", "New chat"),
    ],
)
def test_without_a_model_the_question_is_shortened(question: str, expected: str) -> None:
    assert fallback_title(question) == expected


class Model:
    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.seen: list[Any] = []

    def invoke(self, messages: Any) -> AIMessage:
        self.seen.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return AIMessage(content=self.reply)


def test_titles_come_from_the_model_with_the_question() -> None:
    model = Model("Monthly net revenue, 2025.")
    assert generate_title(model, "Show monthly net revenue for 2025") == "Monthly net revenue, 2025"
    assert "Show monthly net revenue for 2025" in model.seen[0][-1].content


def test_a_failing_or_empty_model_falls_back_to_the_question() -> None:
    question = "How many orders were cancelled in 2025?"
    assert (
        generate_title(Model(RuntimeError("429 quota")), question)
        == "Orders were cancelled in 2025"
    )
    assert generate_title(Model(""), question) == "Orders were cancelled in 2025"
    parts = [{"type": "text", "text": "Cancelled orders, 2025"}]  # some models reply in parts
    assert generate_title(Model(parts), question) == "Cancelled orders, 2025"
