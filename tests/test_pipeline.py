from pathlib import Path

import pytest
from langchain_core.language_models.fake_chat_models import FakeListChatModel

from fakes import RecordingModel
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
    with_values = build_messages("How many?", "S", "H", values="- t.x: 'a'")[1].text
    assert with_values == (
        "Database schema:\nS\n\n"
        "Database values that match words in the question:\n- t.x: 'a'\n\n"
        "Hints:\nH\n\nQuestion: How many?"
    )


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


def test_people_see_the_value_behind_a_ranking_but_benchmarks_do_not() -> None:
    from querymind.critic import review_prompt
    from querymind.pipeline import SYSTEM_PROMPT, system_prompt

    assert system_prompt() == SYSTEM_PROMPT  # benchmark runs are unchanged
    assert "Return only the columns the question asks for" in SYSTEM_PROMPT
    people = system_prompt("sqlite", show_values=True)
    assert "also return that measure's value" in people
    assert "Return only" not in people
    assert "value used to rank" in review_prompt("sqlite", show_values=True)
    assert "value used to rank" not in review_prompt("sqlite")


def test_people_get_rules_for_groups_shares_and_comparisons_but_benchmarks_do_not() -> None:
    from querymind.critic import review_prompt
    from querymind.pipeline import SYSTEM_PROMPT, system_prompt

    for dialect in ("sqlite", "mysql", "postgres"):
        people = system_prompt(dialect, show_values=True)
        review = review_prompt(dialect, show_values=True)
        for text in (people, review):
            assert "comparison group" in text  # role filters apply inside the group's average
            assert "0 to 100" in text and "_pct" in text  # shares as percentages
            assert "one row for each side" in text  # "A compared with B"
            assert "average over no rows has no value" in text  # not COALESCE(AVG(...), 0)
        assert "comparison group" not in system_prompt(dialect)
        assert "comparison group" not in review_prompt(dialect)
    assert system_prompt() == SYSTEM_PROMPT
