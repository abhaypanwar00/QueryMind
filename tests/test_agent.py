from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from fakes import HashEmbedding, RecordingModel
from querymind.agent import AgentConfig, AgentPipeline, build_system
from querymind.critic import Review
from querymind.llm import LLM
from querymind.pipeline import BaselinePipeline
from querymind.retrieval import SchemaRetriever

GOOD = "```sql\nSELECT name FROM customers WHERE city = 'Leeds'\n```"


class ScriptedReviewer:
    def __init__(self, reviews: Iterable[Review]) -> None:
        self.reviews = list(reviews)
        self.calls = 0

    def __call__(self, messages: Any) -> Review:
        self.calls += 1
        return self.reviews.pop(0)


def make_agent(
    replies: list[str], reviews: Iterable[Review] = (), **config: Any
) -> tuple[AgentPipeline, RecordingModel, ScriptedReviewer]:
    model = RecordingModel(responses=replies)
    reviewer = ScriptedReviewer(reviews)
    options = {"use_retrieval": False, "use_llm_critic": True, **config}
    agent = AgentPipeline(LLM(model), AgentConfig(**options), reviewer=reviewer)
    return agent, model, reviewer


def test_accepts_a_query_that_passes_every_check(shop_db: Path) -> None:
    agent, _, reviewer = make_agent([GOOD], [Review(ok=True)])
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.sql == "SELECT name FROM customers WHERE city = 'Leeds'"
    assert prediction.attempts == 1 and prediction.error is None and not prediction.abstained
    assert [s["stage"] for s in prediction.steps] == ["passed"]
    assert reviewer.calls == 1
    assert prediction.tables == ("customers", "order lines")


def test_static_problem_is_fed_back_and_fixed(shop_db: Path) -> None:
    agent, model, reviewer = make_agent(
        ["```sql\nSELECT town FROM customers\n```", GOOD], [Review(ok=True)]
    )
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.attempts == 2
    assert [s["stage"] for s in prediction.steps] == ["static", "passed"]
    retry_prompt = model.seen[1]
    assert retry_prompt[-2].text.startswith("```sql\nSELECT town")  # the failed reply
    assert "Column town does not exist" in retry_prompt[-1].text  # the Critic's feedback
    assert reviewer.calls == 1  # the broken query never reached the reviewer


def test_execution_error_is_fed_back(shop_db: Path) -> None:
    agent, model, _ = make_agent(
        ["```sql\nSELEC name FROM customers\n```", GOOD], [Review(ok=True)]
    )
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert [s["stage"] for s in prediction.steps] == ["execution", "passed"]
    assert "SQLite error" in model.seen[1][-1].text


def test_review_rejection_triggers_a_retry(shop_db: Path) -> None:
    agent, model, reviewer = make_agent(
        ["```sql\nSELECT name FROM customers\n```", GOOD],
        [Review(ok=False, issues=["Filter to customers in Leeds."]), Review(ok=True)],
    )
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.sql == "SELECT name FROM customers WHERE city = 'Leeds'"
    assert [s["stage"] for s in prediction.steps] == ["review", "passed"]
    assert "Filter to customers in Leeds." in model.seen[1][-1].text
    assert reviewer.calls == 2


def test_reply_without_sql_is_retried(shop_db: Path) -> None:
    agent, _, _ = make_agent(["I am not sure.", GOOD], [Review(ok=True)])
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert [s["stage"] for s in prediction.steps] == ["format", "passed"]


def rejecting(n: int) -> list[Review]:
    return [Review(ok=False, issues=[f"problem {i}"]) for i in range(n)]


def test_gives_up_after_max_attempts_with_best_query(shop_db: Path) -> None:
    replies = [
        "```sql\nSELECT name FROM customers\n```",
        "```sql\nSELECT city FROM customers\n```",
        "```sql\nSELECT nope FROM customers\n```",
    ]
    agent, model, reviewer = make_agent(replies, rejecting(2))
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.attempts == 3 and len(model.seen) == 3
    assert reviewer.calls == 2  # the third query failed the static check, so it was not reviewed
    assert [s["stage"] for s in prediction.steps] == ["review", "review", "static"]
    assert prediction.sql == "SELECT city FROM customers"  # the last query that ran
    assert prediction.error is not None and "nope" in prediction.error
    assert not prediction.abstained


def test_abstains_when_configured(shop_db: Path) -> None:
    agent, _, _ = make_agent([GOOD] * 3, rejecting(3), on_failure="abstain")
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.abstained
    assert prediction.error == "problem 2"


def test_single_attempt_without_critic_never_retries(shop_db: Path) -> None:
    agent, model, reviewer = make_agent(
        ["```sql\nSELECT nope FROM customers\n```"], use_llm_critic=False, max_attempts=1
    )
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.attempts == 1 and len(model.seen) == 1 and reviewer.calls == 0
    assert prediction.sql == "SELECT nope FROM customers"


def test_retry_shows_the_full_schema_after_retrieval(shop_db: Path) -> None:
    model = RecordingModel(responses=["```sql\nSELECT amount FROM customers\n```", GOOD])
    retriever = SchemaRetriever(top_columns=0, top_tables=0, embedding_function=HashEmbedding())
    agent = AgentPipeline(
        LLM(model),
        AgentConfig(use_retrieval=True, use_llm_critic=False),
        retriever=retriever,
    )
    prediction = agent.predict("Which customers live in each city?", shop_db)
    assert prediction.tables == ("customers",)
    assert '"order lines"' not in model.seen[0][1].text
    assert '"order lines"' in model.seen[1][1].text
    assert prediction.attempts == 2


def test_build_system_configurations(tmp_path: Path) -> None:
    llm = LLM(RecordingModel(responses=["x"]))
    assert isinstance(build_system("baseline", llm), BaselinePipeline)
    rag = build_system("rag", llm, tmp_path / "index")
    assert isinstance(rag, AgentPipeline) and rag.name == "rag"
    assert rag.config.max_attempts == 1 and not rag.config.use_llm_critic
    with pytest.raises(ValueError, match="unknown system"):
        build_system("nope", llm)
