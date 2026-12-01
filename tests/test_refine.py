from typing import Any

import pytest

from querymind.refine import (
    Answered,
    ChangeModel,
    FollowUpsModel,
    suggest_change,
    suggest_follow_ups,
)

ANSWER = Answered(
    question="How many customers shopped again?",
    understood="How many August 2026 customers ordered again after August?",
    sql="SELECT COUNT(*) FROM customers",
    summary="31 customers ordered again.",
    assumptions=(
        "Shopping again means an order after August 2026.",
        "Cancelled orders do not count.",
    ),
    glossary="- new customers: first-time buyers.",
)


class Model:
    """A chat model stand-in whose structured output replays `reply` (or raises it)."""

    def __init__(self, reply: Any) -> None:
        self.reply = reply
        self.seen: list[Any] = []
        self.schemas: list[type] = []

    def with_structured_output(self, schema: type) -> "Model":
        self.schemas.append(schema)
        return self

    def invoke(self, messages: Any) -> Any:
        self.seen.append(messages)
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def test_the_model_asks_one_question_about_what_to_change() -> None:
    reply = ChangeModel(
        question="Which orders count as shopping again?",
        options=[
            {"label": "Any second order", "description": "Including another order in August."},
            {"label": "Only orders after August", "description": "As the answer assumed."},
        ],
    )
    model = Model(reply)
    asked = suggest_change(model, ANSWER)
    assert asked.question == "Which orders count as shopping again?"
    assert [o.label for o in asked.options] == ["Any second order", "Only orders after August"]
    prompt = model.seen[0][-1].content
    for part in (
        ANSWER.question,
        ANSWER.understood,
        ANSWER.sql,
        ANSWER.assumptions[0],
        ANSWER.glossary,
    ):
        assert part in prompt


def test_without_the_model_the_assumptions_become_the_choices() -> None:
    for failing in (Model(RuntimeError("429 quota")), Model(ChangeModel(question="", options=[]))):
        asked = suggest_change(failing, ANSWER)
        assert asked.question == "What should change?"
        assert [o.label for o in asked.options] == [
            "Not this: Shopping again means an order after August 2026.",
            "Not this: Cancelled orders do not count.",
        ]
    plain = Answered(question="Revenue?", sql="SELECT 1")
    assert [o.label for o in suggest_change(Model(RuntimeError()), plain).options] == [
        "A different time period",
        "A different calculation",
        "Different filters",
    ]


def test_follow_ups_are_at_most_three_questions_and_failures_are_raised() -> None:
    reply = FollowUpsModel(
        questions=["Which city do they live in?", " ", "What did they buy first?", "a", "b"]
    )
    assert suggest_follow_ups(Model(reply), ANSWER) == [
        "Which city do they live in?",
        "What did they buy first?",
        "a",
    ]
    with pytest.raises(RuntimeError, match="down"):  # said so, not passed off as "none to suggest"
        suggest_follow_ups(Model(RuntimeError("down")), ANSWER)
    assert suggest_follow_ups(Model(FollowUpsModel(questions=[])), ANSWER) == []
