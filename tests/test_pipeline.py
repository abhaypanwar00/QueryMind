from pathlib import Path
from typing import Any

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.messages import BaseMessage
from pydantic import Field

from querymind.llm import LLM
from querymind.pipeline import BaselinePipeline, build_messages, extract_sql


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ("```sql\nSELECT 1;\n```", "SELECT 1"),
        ("Here you go:\n```SQL\nSELECT a\nFROM t\n```\nDone.", "SELECT a\nFROM t"),
        ("```\nWITH x AS (SELECT 1) SELECT * FROM x\n```", "WITH x AS (SELECT 1) SELECT * FROM x"),
        ("```sql\nSELECT 1\n```\nBetter:\n```sql\nSELECT 2\n```", "SELECT 2"),
        ("```python\nprint()\n```\n```sql\nSELECT 3\n```", "SELECT 3"),
        ("select name from t;", "select name from t"),
        ("```sql\nsql\nSELECT 4\n```", "SELECT 4"),  # stray language tag inside the block
        ("```\nSQL\nSELECT 5\n```", "SELECT 5"),
        ("I can't answer that.", None),
        ("```sql\n;\n```", None),
    ],
)
def test_extract_sql(reply: str, expected: str | None) -> None:
    assert extract_sql(reply) == expected


def test_build_messages_includes_schema_hints_and_question() -> None:
    system, human = build_messages("How many?", "CREATE TABLE t (x)", evidence="x is a count")
    assert "SQLite" in system.text
    assert human.text == (
        "Database schema:\nCREATE TABLE t (x)\n\nHints:\nx is a count\n\nQuestion: How many?"
    )
    assert "Hints" not in build_messages("How many?", "CREATE TABLE t (x)")[1].text


class RecordingModel(FakeListChatModel):
    """Fake model that remembers the prompts it was sent."""

    seen: list[list[BaseMessage]] = Field(default_factory=list)

    def _call(self, messages: list[BaseMessage], *args: Any, **kwargs: Any) -> str:
        self.seen.append(messages)
        return super()._call(messages, *args, **kwargs)


def test_baseline_sends_full_schema_and_returns_sql(shop_db: Path) -> None:
    model = RecordingModel(responses=["```sql\nSELECT COUNT(*) FROM customers;\n```"])
    prediction = BaselinePipeline(LLM(model)).predict("How many customers?", shop_db, "hint")
    assert prediction.sql == "SELECT COUNT(*) FROM customers"
    assert prediction.error is None and not prediction.abstained and prediction.attempts == 1
    prompt = model.seen[0][1].text
    assert "CREATE TABLE customers" in prompt and 'CREATE TABLE "order lines"' in prompt
    assert "Hints:\nhint" in prompt


def test_baseline_reports_replies_without_sql(shop_db: Path) -> None:
    pipeline = BaselinePipeline(LLM(FakeListChatModel(responses=["Sorry, no idea."])))
    prediction = pipeline.predict("What is the meaning of life?", shop_db)
    assert prediction.sql is None
    assert prediction.error is not None and "no SQL" in prediction.error


def test_baseline_reads_each_schema_once(shop_db: Path) -> None:
    pipeline = BaselinePipeline(LLM(FakeListChatModel(responses=["SELECT 1"])))
    pipeline.predict("a", shop_db)
    pipeline.predict("b", shop_db)
    assert len(pipeline._schemas) == 1
