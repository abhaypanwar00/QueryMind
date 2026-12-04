from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from fakes import HashEmbedding, RecordingModel
from querymind.agent import AgentConfig, AgentPipeline, build_system
from querymind.clarify import Triage
from querymind.critic import Review
from querymind.llm import LLM
from querymind.pipeline import DEFINITIONS_HEADING, BaselinePipeline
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


# --- trust features -----------------------------------------------------------------------


class Scripted:
    """A structured-output stand-in that replays answers and counts calls."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.calls = 0
        self.seen: list[Any] = []

    def __call__(self, messages: Any) -> Any:
        self.calls += 1
        self.seen.append(messages)
        return self.answers.pop(0)


def trusted_agent(
    replies: list[str], tmp_path: Path, **parts: Any
) -> tuple[AgentPipeline, RecordingModel]:
    model = RecordingModel(responses=replies or ["unused"])
    config = AgentConfig(
        use_retrieval=False,
        use_llm_critic="reviewer" in parts,
        clarify="triager" in parts,
        explain="explainer" in parts,
    )
    return AgentPipeline(LLM(model), config, **parts), model


def test_empty_result_is_retried(shop_db: Path, tmp_path: Path) -> None:
    replies = ["```sql\nSELECT name FROM customers WHERE city = 'leeds'\n```", GOOD]
    agent, model = trusted_agent(replies, tmp_path)
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert [s["stage"] for s in prediction.steps] == ["result", "passed"]
    assert "returned no rows" in model.seen[1][-1].text


def test_duplicate_rows_from_a_join_become_a_warning(shop_db: Path, tmp_path: Path) -> None:
    sql = 'SELECT c.name FROM customers c JOIN "order lines" o ON o.customer_id = c.id'
    agent, _ = trusted_agent([f"```sql\n{sql}\n```"], tmp_path)
    prediction = agent.predict("Who has ordered?", shop_db)
    assert prediction.error is None
    assert any("duplicates" in w for w in prediction.warnings)


def test_ambiguous_glossary_term_asks_without_calling_the_model(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(
        '[[glossary]]\nterm = "gross revenue"\ndefinition = "Before discounts."\n'
        '[[glossary]]\nterm = "net revenue"\ndefinition = "After discounts."\n'
        '[[glossary]]\nterm = "revenue"\ndefinition = "Either."\n'
        'options = ["gross revenue", "net revenue"]\n'
    )
    triager = Scripted(Triage(decision="answer"))
    agent, model = trusted_agent(
        ['```sql\nSELECT SUM(amount) FROM "order lines"\n```'], tmp_path, triager=triager
    )
    first = agent.predict("What was revenue?", shop_db)
    assert first.sql is None and first.clarification is not None
    assert [o.label for o in first.clarification.options] == ["gross revenue", "net revenue"]
    assert first.clarification.term == "revenue"
    assert triager.calls == 0 and model.seen == []

    answered = agent.predict("What was revenue?", shop_db, clarifications=["gross revenue"])
    assert answered.sql is not None and triager.calls == 1
    prompt = model.seen[0][1].text
    assert "Clarifications from the user:\n- gross revenue" in prompt
    assert f"{DEFINITIONS_HEADING}:\n- gross revenue: Before discounts." in prompt


def test_triage_can_ask_or_decline(shop_db: Path, tmp_path: Path) -> None:
    ask = Triage(decision="clarify", clarifying_question="Which city?", options=["Leeds", "Bath"])
    agent, model = trusted_agent([], tmp_path, triager=Scripted(ask))
    prediction = agent.predict("Who lives there?", shop_db)
    assert prediction.clarification is not None
    assert prediction.clarification.question == "Which city?"
    assert model.seen == []

    no_data = Triage(decision="unanswerable", reason="There is no salary data.")
    agent, model = trusted_agent([], tmp_path, triager=Scripted(no_data))
    prediction = agent.predict("What do customers earn?", shop_db)
    assert prediction.abstained and prediction.error == "There is no salary data."
    assert prediction.sql is None and model.seen == []


def test_explanation_is_attached_to_accepted_answers(shop_db: Path, tmp_path: Path) -> None:
    from querymind.explain import ExplanationModel

    explainer = Scripted(ExplanationModel(summary="Ada lives in Leeds.", steps=["Filter."]))
    agent, _ = trusted_agent([GOOD], tmp_path, explainer=explainer)
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert prediction.explanation is not None
    assert prediction.explanation.summary == "Ada lives in Leeds."


def test_verified_query_is_reused_without_calling_the_model(shop_db: Path, tmp_path: Path) -> None:
    from querymind.verified import VerifiedStore

    embed = HashEmbedding()
    store = VerifiedStore(tmp_path / "v.sqlite", embed=lambda texts: embed(texts))
    store.add(shop_db, "Who lives in Leeds?", "SELECT name FROM customers WHERE city = 'Leeds'", "")
    agent, model = trusted_agent([], tmp_path, verified=store)
    prediction = agent.predict("who lives in Leeds", shop_db)
    assert prediction.verified and prediction.attempts == 0 and model.seen == []
    assert prediction.sql == "SELECT name FROM customers WHERE city = 'Leeds'"

    similar, model = trusted_agent([GOOD], tmp_path, verified=store)
    other = similar.predict("Who lives in Bath?", shop_db)
    assert not other.verified
    assert "Verified queries for similar questions:" in model.seen[0][1].text


def test_broken_verified_query_falls_back_to_generation(shop_db: Path, tmp_path: Path) -> None:
    from querymind.verified import VerifiedStore

    embed = HashEmbedding()
    store = VerifiedStore(tmp_path / "v.sqlite", embed=lambda texts: embed(texts))
    store.add(shop_db, "Who lives in Leeds?", "SELECT name FROM customers WHERE town = 'Leeds'", "")
    agent, model = trusted_agent([GOOD], tmp_path, verified=store)
    prediction = agent.predict("Who lives in Leeds?", shop_db)
    assert not prediction.verified and prediction.attempts == 1 and len(model.seen) == 1
    assert [s["stage"] for s in prediction.steps] == ["static", "passed"]
    assert any("no longer passes" in w for w in prediction.warnings)


def test_schema_changes_are_reported_once(shop_db: Path, tmp_path: Path) -> None:
    import sqlite3
    from contextlib import closing

    agent, _ = trusted_agent([GOOD] * 3, tmp_path)
    assert agent.predict("Who lives in Leeds?", shop_db).warnings == ()
    with closing(sqlite3.connect(shop_db)) as conn, conn:
        conn.execute("ALTER TABLE customers ADD COLUMN email TEXT")
    changed = agent.predict("Who lives in Leeds?", shop_db)
    assert changed.warnings == ("The database schema changed: added column customers.email.",)
    assert agent.predict("Who lives in Leeds?", shop_db).warnings == ()


def test_review_sees_business_definitions_and_today(shop_db: Path, tmp_path: Path) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(
        '[database]\ntoday = "2026-10-01"\n'
        '[[glossary]]\nterm = "Leeds residents"\ndefinition = "Customers whose city is Leeds."\n'
    )
    seen: list[Any] = []

    def reviewer(messages: Any) -> Review:
        seen.append(messages)
        return Review(ok=True)

    agent, _ = trusted_agent([GOOD], tmp_path, reviewer=reviewer)
    agent.predict("Who are the Leeds residents?", shop_db)
    prompt = seen[0][1].text
    assert f"{DEFINITIONS_HEADING}:\n- Leeds residents: Customers whose city is Leeds." in prompt
    assert "Today: 2026-10-01" in prompt


def test_progress_callback_announces_each_step(shop_db: Path, tmp_path: Path) -> None:
    review = Review(ok=False, issues=["Filter to Leeds."])
    agent, _ = trusted_agent(
        ["```sql\nSELECT name FROM customers\n```", GOOD],
        tmp_path,
        reviewer=Scripted(review, Review(ok=True), Review(ok=True)),  # the last is for the rerun
    )
    steps: list[dict[str, Any]] = []
    prediction = agent.predict("Who lives in Leeds?", shop_db, on_step=steps.append)
    assert prediction.sql == "SELECT name FROM customers WHERE city = 'Leeds'"
    assert [s["step"] for s in steps] == [
        "retrieve",
        "generate",
        "static_check",
        "execute",
        "result_check",
        "review",
        "retry",
        "generate",
        "static_check",
        "execute",
        "result_check",
        "review",
    ]
    assert steps[1]["label"] == "Writing SQL" and steps[1]["attempt"] == 1
    assert steps[7]["attempt"] == 2
    assert agent.predict("Who lives in Leeds?", shop_db).sql  # no callback: nothing breaks


def test_follow_up_is_rewritten_and_builds_on_the_previous_query(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.conversation import HistoryTurn, Rewrite

    rewriter = Scripted(Rewrite(question="Which customers live in Leeds?", depends_on_history=True))
    agent, model = trusted_agent([GOOD], tmp_path, rewriter=rewriter)
    history = [HistoryTurn("Which customers live in Bath?", sql="SELECT name FROM customers")]
    steps: list[dict[str, Any]] = []
    prediction = agent.predict("and in Leeds?", shop_db, history=history, on_step=steps.append)

    assert prediction.interpreted_question == "Which customers live in Leeds?"
    assert steps[0]["step"] == "contextualize"
    prompt = model.seen[0][1].text
    assert prompt.endswith("Question: Which customers live in Leeds?")
    assert "Earlier in this conversation" in prompt
    assert "```sql\nSELECT name FROM customers\n```" in prompt


def test_standalone_message_with_history_keeps_its_wording(shop_db: Path, tmp_path: Path) -> None:
    from querymind.conversation import HistoryTurn, Rewrite

    rewriter = Scripted(Rewrite(question="Who lives in Leeds?", depends_on_history=False))
    agent, model = trusted_agent([GOOD], tmp_path, rewriter=rewriter)
    history = [HistoryTurn("How many customers?", sql="SELECT COUNT(*) FROM customers")]
    prediction = agent.predict("Who lives in Leeds?", shop_db, history=history)
    assert prediction.interpreted_question is None
    assert "Earlier in this conversation" not in model.seen[0][1].text


def test_first_question_never_calls_the_rewriter(shop_db: Path, tmp_path: Path) -> None:
    rewriter = Scripted()  # would fail if called
    agent, _ = trusted_agent([GOOD], tmp_path, rewriter=rewriter)
    assert agent.predict("Who lives in Leeds?", shop_db).sql is not None
    assert rewriter.calls == 0


class Raises:
    """A structured-output stand-in that fails like a model that ignores the requested format."""

    def __init__(self, message: str = "tool_use_failed: model did not call a tool") -> None:
        self.message = message
        self.calls = 0

    def __call__(self, messages: Any) -> Any:
        self.calls += 1
        raise RuntimeError(self.message)


def test_failed_side_steps_degrade_instead_of_failing_the_question(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.conversation import HistoryTurn

    agent, _ = trusted_agent(
        [GOOD], tmp_path, triager=Raises(), reviewer=Raises(), explainer=Raises(), rewriter=Raises()
    )
    prediction = agent.predict(
        "and in Leeds?", shop_db, history=[HistoryTurn("Who lives in Bath?", sql="SELECT 1")]
    )
    assert prediction.sql == "SELECT name FROM customers WHERE city = 'Leeds'"
    assert prediction.explanation is None and prediction.interpreted_question is None
    assert any("could not be linked to the earlier questions" in w for w in prediction.warnings)
    assert any("was not reviewed" in w for w in prediction.warnings)


def test_quota_errors_in_side_steps_still_stop_the_question(shop_db: Path, tmp_path: Path) -> None:
    agent, _ = trusted_agent([GOOD], tmp_path, triager=Raises("429 RESOURCE_EXHAUSTED"))
    with pytest.raises(RuntimeError, match="RESOURCE_EXHAUSTED"):
        agent.predict("Who lives in Leeds?", shop_db)


PROFIT_SQL = (
    "SELECT p.name, SUM(l.amount - l.cost) AS profit FROM lines l JOIN products p "
    "ON p.id = l.product_id GROUP BY p.name ORDER BY profit DESC LIMIT 1"
)


def earlier_profit_answer(sql: str | None = PROFIT_SQL) -> list[Any]:
    from querymind.conversation import HistoryTurn

    return [
        HistoryTurn(
            "Which product had the highest profit in 2025?",
            sql=sql,
            summary="The Trail Jacket had the highest profit.",
            assumptions=("Profit is sales minus cost; refunds are not taken into account.",),
        )
    ]


def test_questions_about_an_earlier_answer_are_explained_not_declined(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.conversation import Discussion, Rewrite

    rewriter = Scripted(
        Rewrite(
            question="Did the profit calculation subtract each product's refunds?",
            depends_on_history=True,
            about_previous_answer=True,
        )
    )
    discusser = Scripted(
        Discussion(
            answer="No. Profit was each product's sales minus its cost; refunds were not used.",
            suggested_question="Which product had the highest profit in 2025 after its refunds?",
        )
    )
    triager = Scripted()  # would fail if called: this is not a question for the data
    agent, model = trusted_agent(
        [GOOD], tmp_path, rewriter=rewriter, triager=triager, discusser=discusser
    )
    steps: list[dict[str, Any]] = []
    prediction = agent.predict(
        "have you subtracted the refund of a product from its profit?",
        shop_db,
        history=earlier_profit_answer(),
        on_step=steps.append,
    )

    assert prediction.discussion is not None
    assert prediction.discussion.answer.startswith("No. Profit was")
    assert prediction.discussion.suggested_question.endswith("after its refunds?")
    assert prediction.sql is None and not prediction.abstained and prediction.attempts == 0
    assert triager.calls == 0 and model.seen == []  # no triage, no SQL written
    assert [s["step"] for s in steps] == ["contextualize", "discuss"]
    prompt = discusser.seen[0][-1].text
    assert PROFIT_SQL in prompt and "refunds are not taken into account" in prompt
    assert "have you subtracted the refund of a product from its profit?" in prompt


def test_a_failed_explanation_falls_back_to_answering_from_the_data(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.conversation import Rewrite

    rewriter = Scripted(
        Rewrite(question="Who lives in Leeds?", depends_on_history=True, about_previous_answer=True)
    )
    agent, _ = trusted_agent([GOOD], tmp_path, rewriter=rewriter, discusser=Raises())
    prediction = agent.predict("why?", shop_db, history=earlier_profit_answer())
    assert prediction.discussion is None and prediction.sql is not None


def test_without_an_earlier_query_there_is_nothing_to_explain(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.conversation import Rewrite

    rewriter = Scripted(
        Rewrite(question="Who lives in Leeds?", depends_on_history=True, about_previous_answer=True)
    )
    agent, _ = trusted_agent([GOOD], tmp_path, rewriter=rewriter, discusser=Scripted())
    prediction = agent.predict("why?", shop_db, history=earlier_profit_answer(sql=None))
    assert prediction.discussion is None and prediction.sql is not None


def test_people_get_the_value_behind_a_ranking(shop_db: Path, tmp_path: Path) -> None:
    from querymind.agent import build_system

    agent, model = trusted_agent([GOOD], tmp_path)
    agent.config = AgentConfig(use_retrieval=False, use_llm_critic=False, show_values=True)
    agent.predict("Who lives in Leeds?", shop_db)
    assert "also return that measure's value" in model.seen[0][0].text

    class Structured(RecordingModel):
        def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
            from langchain_core.runnables import RunnableLambda

            return RunnableLambda(lambda value: None)

    fake = LLM(Structured(responses=["unused"]))
    assert build_system("agent", fake, explain=True).config.show_values
    assert not build_system("agent", fake).config.show_values  # benchmark runs


REVENUE_DOCS = (
    '[[glossary]]\nterm = "gross revenue"\ndefinition = "Before discounts."\n'
    '[[glossary]]\nterm = "net revenue"\ndefinition = "After discounts."\n'
    '[[glossary]]\nterm = "revenue"\ndefinition = "Either."\n'
    'options = ["gross revenue", "net revenue"]\n'
)
SUM_SQL = '```sql\nSELECT SUM(amount) FROM "order lines"\n```'


def test_follow_ups_keep_the_clarifying_answers_already_given(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.conversation import HistoryTurn, Rewrite
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    rewriter = Scripted(Rewrite(question="What was revenue in 2026?", depends_on_history=True))
    agent, model = trusted_agent(
        [SUM_SQL], tmp_path, triager=Scripted(Triage(decision="answer")), rewriter=rewriter
    )
    earlier = HistoryTurn(
        "What was revenue in 2025?", sql="SELECT 1", clarifications=("gross revenue",)
    )
    prediction = agent.predict("and in 2026?", shop_db, history=[earlier])
    assert prediction.clarification is None and prediction.sql is not None  # not asked again
    assert "Clarifications from the user:\n- gross revenue" in model.seen[0][1].text
    # Reported with the answer, so the next follow-up keeps it too.
    assert prediction.clarifications == ("gross revenue",)


def test_a_typed_answer_to_a_clarifying_question_is_not_asked_again(
    shop_db: Path, tmp_path: Path
) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    agent, _ = trusted_agent([SUM_SQL], tmp_path, triager=Scripted(Triage(decision="answer")))
    prediction = agent.predict("What was revenue?", shop_db, clarifications=["same as before"])
    assert prediction.clarification is None and prediction.sql is not None


def test_questions_about_years_without_data_are_declined_with_the_dates_covered(
    tmp_path: Path,
) -> None:
    import sqlite3
    from contextlib import closing

    from querymind.docs import docs_path_for

    db = tmp_path / "store.sqlite"
    with closing(sqlite3.connect(db)) as conn, conn:
        conn.execute("CREATE TABLE orders (id INTEGER, order_date TEXT, revenue REAL)")
        conn.execute("INSERT INTO orders VALUES (1, '2024-10-01', 5), (2, '2026-09-30', 7)")
    docs_path_for(db).write_text(REVENUE_DOCS)  # "revenue" alone would ask gross or net
    agent, model = trusted_agent([SUM_SQL], tmp_path, triager=Scripted())
    prediction = agent.predict("What was revenue in 2030?", db)
    assert prediction.abstained and prediction.clarification is None
    assert "October 2024 to September 2026" in (prediction.error or "")
    assert model.seen == []


EMPTY = "```sql\nSELECT name FROM customers WHERE city = 'Paris'\n```"
EMPTY_AGAIN = "```sql\nSELECT name FROM customers WHERE city LIKE 'paris'\n```"


def test_people_get_an_empty_answer_after_one_retry(shop_db: Path, tmp_path: Path) -> None:
    from querymind.agent import build_system

    agent, model = trusted_agent([EMPTY, EMPTY_AGAIN, GOOD], tmp_path)
    agent.config = AgentConfig(
        use_retrieval=False, use_llm_critic=False, accept_repeated_empty=True
    )
    prediction = agent.predict("Who lives in Paris?", shop_db)
    assert prediction.attempts == 2 and prediction.error is None  # nothing matched: an answer
    assert prediction.sql == "SELECT name FROM customers WHERE city LIKE 'paris'"
    assert len(model.seen) == 2

    benchmark, _ = trusted_agent([EMPTY, EMPTY_AGAIN, GOOD], tmp_path)
    assert benchmark.predict("Who lives in Paris?", shop_db).attempts == 3  # unchanged

    # The model reviewer, which may still want the filter loosened, does not reopen it.
    reviewed, model, reviewer = make_agent(
        [EMPTY, EMPTY_AGAIN, GOOD], rejecting(3), accept_repeated_empty=True
    )
    prediction = reviewed.predict("Who lives in Paris?", shop_db)
    assert prediction.attempts == 2 and prediction.error is None
    assert len(model.seen) == 2 and reviewer.calls == 0

    class Structured(RecordingModel):
        def with_structured_output(self, schema: Any, **kwargs: Any) -> Any:
            from langchain_core.runnables import RunnableLambda

            return RunnableLambda(lambda value: None)

    fake = LLM(Structured(responses=["unused"]))
    assert build_system("agent", fake, explain=True).config.accept_repeated_empty
    assert not build_system("agent", fake).config.accept_repeated_empty


def test_the_explanation_can_be_left_for_later(shop_db: Path, tmp_path: Path) -> None:
    from querymind.explain import ExplanationModel
    from querymind.sandbox import QueryResult

    explainer = Scripted(ExplanationModel(summary="Ada lives in Leeds.", steps=["Filter."]))
    agent, _ = trusted_agent([GOOD], tmp_path, explainer=explainer)
    prediction = agent.predict("Who lives in Leeds?", shop_db, defer_explanation=True)
    assert prediction.sql is not None and prediction.explanation is None
    assert explainer.calls == 0
    result = QueryResult(("name",), [("Ada",)], False, 0.0)
    later = agent.explain("Who lives in Leeds?", shop_db, prediction.sql, result)
    assert later is not None and later.summary == "Ada lives in Leeds."


def test_filter_out_is_asked_about_instead_of_guessed(shop_db: Path, tmp_path: Path) -> None:
    """ "Filter out the ones who …" can mean keep only them or remove them: ask which."""
    from querymind.conversation import HistoryTurn, Rewrite

    # The earlier answer carries a choice of its own, which is passed on to follow-ups: it does
    # not answer the new question.
    earlier = HistoryTurn(
        "Which customers ordered in 2025?",
        sql="SELECT name FROM customers",
        clarifications=("first-time buyers",),
    )
    message = "filter out the ones who live in Leeds"
    rewriter = Scripted(
        Rewrite(
            question="Which customers ordered in 2025 and live in Leeds?", depends_on_history=True
        )
    )
    agent, model = trusted_agent(
        [GOOD], tmp_path, triager=Scripted(Triage(decision="answer")), rewriter=rewriter
    )
    asked = agent.predict(message, shop_db, history=[earlier])
    assert asked.clarification is not None and asked.sql is None
    assert [o.label for o in asked.clarification.options] == [
        "Keep only the ones who live in Leeds",
        "Remove the ones who live in Leeds",
    ]
    assert model.seen == []  # no query was written on a guess

    # The answer reaches the rewriter, which turns it into the right question.
    rewriter.answers.append(
        Rewrite(
            question="Which customers who ordered in 2025 live in Leeds?", depends_on_history=True
        )
    )
    keep = ["Keep only the ones who live in Leeds"]
    answered = agent.predict(message, shop_db, history=[earlier], clarifications=keep)
    assert answered.clarification is None and answered.sql is not None
    assert keep[0] in rewriter.seen[-1][-1].content


def test_other_filters_are_not_asked_about(shop_db: Path, tmp_path: Path) -> None:
    from querymind.clarify import direction_clarification

    assert direction_clarification("Filter out the ones who shopped again") is not None
    assert direction_clarification("filter out customers who returned something") is not None
    assert direction_clarification("filter out those") is not None
    # As typed in the chat that went wrong, apostrophe included; the choices name the group.
    asked = direction_clarification("filter out the one's who shopped again")
    assert asked is not None
    assert [o.label for o in asked.options] == [
        "Keep only the ones who shopped again",
        "Remove the ones who shopped again",
    ]
    customers = direction_clarification("Filter out customers who returned something?")
    assert customers is not None
    assert customers.options[1].label == "Remove customers who returned something"
    # Plain "remove these" uses are left alone.
    assert direction_clarification("filtering out cancelled orders, what was revenue?") is None
    assert direction_clarification("Filter by region") is None
    assert direction_clarification("Show orders without returns") is None


FANOUT = 'SELECT SUM(LENGTH(c.name)) FROM customers c JOIN "order lines" o ON o.customer_id = c.id'
FIXED = (
    "SELECT SUM(LENGTH(c.name)) FROM customers c WHERE EXISTS "
    '(SELECT 1 FROM "order lines" o WHERE o.customer_id = c.id)'
)


def test_a_join_that_repeats_rows_is_sent_back_and_fixed(shop_db: Path, tmp_path: Path) -> None:
    agent, model = trusted_agent([f"```sql\n{FANOUT}\n```", f"```sql\n{FIXED}\n```"], tmp_path)
    prediction = agent.predict("How long are the names of customers who ordered?", shop_db)
    assert [s["stage"] for s in prediction.steps] == ["result", "passed"]
    feedback = model.seen[1][-1].text
    assert "The join to order lines repeats customers rows" in feedback
    assert "3 joined rows hold only 2 distinct customers rows" in feedback
    assert "Counting each customers row once gives 8." in feedback
    assert prediction.sql == FIXED and prediction.error is None


def test_a_repeating_join_that_survives_every_attempt_is_reported(
    shop_db: Path, tmp_path: Path
) -> None:
    agent, _ = trusted_agent([f"```sql\n{FANOUT}\n```"] * 3, tmp_path)
    prediction = agent.predict("How long are the names of customers who ordered?", shop_db)
    assert prediction.attempts == 3 and prediction.sql == FANOUT
    assert prediction.error and "repeats customers rows" in prediction.error


def test_the_join_check_can_be_switched_off(shop_db: Path, tmp_path: Path) -> None:
    model = RecordingModel(responses=[f"```sql\n{FANOUT}\n```"])
    config = AgentConfig(use_retrieval=False, use_llm_critic=False, use_join_check=False)
    agent = AgentPipeline(LLM(model), config)
    prediction = agent.predict("How long are the names of customers who ordered?", shop_db)
    assert prediction.error is None and prediction.attempts == 1


def test_people_get_a_receipt_and_benchmarks_do_not(shop_db: Path, tmp_path: Path) -> None:
    sql = "SELECT name FROM customers WHERE city = 'Leeds'"
    model = RecordingModel(responses=[f"```sql\n{sql}\n```"] * 2)
    people = AgentPipeline(
        LLM(model), AgentConfig(use_retrieval=False, use_llm_critic=False, receipt=True)
    )
    prediction = people.predict("Who lives in Leeds?", shop_db)
    assert prediction.receipt is not None
    [line] = [line for line in prediction.receipt.lines if line.kind == "filter"]
    assert (line.text, line.source) == ("customers.city is 'Leeds'", "question")
    benchmark = AgentPipeline(LLM(model), AgentConfig(use_retrieval=False, use_llm_critic=False))
    assert benchmark.predict("Who lives in Leeds?", shop_db).receipt is None


def test_an_answer_that_kept_its_repeating_join_gets_a_warning_in_its_receipt(
    shop_db: Path,
) -> None:
    model = RecordingModel(responses=[f"```sql\n{FANOUT}\n```"] * 3)
    config = AgentConfig(use_retrieval=False, use_llm_critic=False, receipt=True)
    prediction = AgentPipeline(LLM(model), config).predict("Name lengths?", shop_db)
    assert prediction.error and prediction.receipt is not None
    [join] = [line for line in prediction.receipt.lines if line.kind == "join"]
    assert join.status == "warn"


def test_build_system_gives_receipts_only_to_people(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("querymind.agent._structured", lambda llm, schema: lambda m: None)
    llm = LLM(RecordingModel(responses=["unused"]))
    assert build_system("agent", llm, tmp_path, explain=True).config.receipt
    assert not build_system("agent", llm, tmp_path).config.receipt


TWO_TERMS_DOCS = REVENUE_DOCS + (
    '[[glossary]]\nterm = "sign-ups"\ndefinition = "New accounts."\n'
    '[[glossary]]\nterm = "first-time buyers"\ndefinition = "First orders."\n'
    '[[glossary]]\nterm = "new customers"\ndefinition = "Either."\n'
    'options = ["sign-ups", "first-time buyers"]\n'
)


def test_a_saved_choice_is_used_instead_of_asking(shop_db: Path, tmp_path: Path) -> None:
    from querymind.choices import SavedChoice
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    agent, model = trusted_agent([SUM_SQL], tmp_path, triager=Scripted(Triage(decision="answer")))
    saved = [SavedChoice("revenue", "net revenue", id=3)]
    prediction = agent.predict("What was revenue?", shop_db, saved=saved)
    assert prediction.clarification is None and prediction.sql is not None
    assert prediction.saved_choices == (SavedChoice("revenue", "net revenue", id=3),)
    assert prediction.clarifications == ()  # the chat's own answers are unchanged
    prompt = model.seen[0][1].text
    assert '"revenue" means net revenue (a choice the user saved earlier)' in prompt
    assert f"{DEFINITIONS_HEADING}:\n- net revenue: After discounts." in prompt


def test_the_question_overrides_a_saved_choice(shop_db: Path, tmp_path: Path) -> None:
    from querymind.choices import SavedChoice
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    agent, model = trusted_agent([SUM_SQL], tmp_path, triager=Scripted(Triage(decision="answer")))
    saved = [SavedChoice("revenue", "net revenue")]
    prediction = agent.predict("What was gross revenue?", shop_db, saved=saved)
    assert prediction.saved_choices == ()
    assert "saved earlier" not in model.seen[0][1].text


def test_another_ambiguous_term_is_still_asked_about(shop_db: Path, tmp_path: Path) -> None:
    from querymind.choices import SavedChoice
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(TWO_TERMS_DOCS)
    agent, model = trusted_agent([], tmp_path, triager=Scripted(Triage(decision="answer")))
    saved = [SavedChoice("revenue", "net revenue")]
    prediction = agent.predict("Revenue from new customers?", shop_db, saved=saved)
    assert prediction.clarification is not None
    assert prediction.clarification.term == "new customers"
    assert prediction.saved_choices == (SavedChoice("revenue", "net revenue"),)
    assert model.seen == []


# --- rows that did not go through ---------------------------------------------------------

UNFILTERED = "SELECT SUM(total) AS revenue FROM orders"
FILTERED = "SELECT SUM(total) AS revenue FROM orders WHERE status <> 'Cancelled'"


@pytest.fixture
def orders_db(tmp_path: Path) -> Path:
    import sqlite3
    from contextlib import closing

    path = tmp_path / "orders.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE orders (id INTEGER PRIMARY KEY, status TEXT, total REAL);
            INSERT INTO orders VALUES (1, 'Delivered', 10), (2, 'Cancelled', 5), (3, 'Shipped', 2);
            """
        )
    return path


def status_agent(replies: list[str], **config: Any) -> tuple[AgentPipeline, RecordingModel]:
    model = RecordingModel(responses=replies)
    options = {"use_retrieval": False, "use_llm_critic": False, "use_status_check": True}
    return AgentPipeline(LLM(model), AgentConfig(**{**options, **config})), model


def test_a_total_that_keeps_cancelled_rows_is_sent_back_and_fixed(orders_db: Path) -> None:
    from querymind.status_check import STATUS_ISSUE

    agent, model = status_agent([f"```sql\n{UNFILTERED}\n```", f"```sql\n{FILTERED}\n```"])
    prediction = agent.predict("What is our revenue?", orders_db)
    assert [s["stage"] for s in prediction.steps] == ["result", "passed"]
    feedback = model.seen[1][-1].text
    assert STATUS_ISSUE in feedback and "orders.status" in feedback and "'Cancelled'" in feedback
    assert prediction.sql == FILTERED and prediction.error is None
    assert not any("Cancelled" in w for w in prediction.warnings)


def test_a_total_that_keeps_them_after_one_retry_is_answered_with_a_warning(
    orders_db: Path,
) -> None:
    agent, _ = status_agent([f"```sql\n{UNFILTERED}\n```"] * 2)
    prediction = agent.predict("Revenue including cancelled orders?", orders_db)
    assert [s["stage"] for s in prediction.steps] == ["result", "passed"]
    assert prediction.sql == UNFILTERED and prediction.error is None
    assert "This total includes orders rows marked 'Cancelled' (orders.status)." in (
        prediction.warnings
    )


def test_the_status_check_is_only_for_people(
    orders_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    agent, _ = status_agent([f"```sql\n{UNFILTERED}\n```"], use_status_check=False)
    prediction = agent.predict("What is our revenue?", orders_db)
    assert prediction.attempts == 1 and prediction.warnings == ()
    monkeypatch.setattr("querymind.agent._structured", lambda llm, schema: lambda m: None)
    llm = LLM(RecordingModel(responses=["unused"]))
    assert build_system("agent", llm, explain=True).config.use_status_check
    assert not build_system("agent", llm).config.use_status_check


def test_answers_name_the_business_definitions_they_used(shop_db: Path, tmp_path: Path) -> None:
    from querymind.docs import docs_path_for
    from querymind.explain import ExplanationModel

    docs_path_for(shop_db).write_text(
        '[[glossary]]\nterm = "spend"\naliases = ["spent"]\n'
        'definition = "Line amounts, refunds not subtracted."\nsql = "SUM(amount)"\n'
        '[[glossary]]\nterm = "revenue"\ndefinition = "Either."\n'
        'options = ["spend"]\n'
    )
    explainer = Scripted(
        ExplanationModel(summary="Ada spent 15.", assumptions=["Every order line counts."])
    )
    agent, _ = trusted_agent(
        ['```sql\nSELECT SUM(amount) FROM "order lines"\n```'], tmp_path, explainer=explainer
    )
    prediction = agent.predict("How much has Ada spent?", shop_db)
    assert prediction.explanation is not None
    assert prediction.explanation.assumptions == (
        'Definition used for "spend": Line amounts, refunds not subtracted.',
        "Every order line counts.",
    )


def test_triage_is_shown_how_the_tables_connect(shop_db: Path, tmp_path: Path) -> None:
    triager = Scripted(Triage(decision="answer"))
    agent, _ = trusted_agent([GOOD], tmp_path, triager=triager)
    agent.predict("Who lives in Leeds?", shop_db)
    shown = triager.seen[0][-1].text
    assert "How the tables connect:\n" in shown and "customers.id" in shown


def test_waiting_for_a_busy_model_shows_as_a_step(shop_db: Path, tmp_path: Path) -> None:
    class BusyOnce(RecordingModel):
        calls: int = 0

        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            self.calls += 1
            if self.calls == 1:
                raise RuntimeError("429 Too Many Requests")
            return super()._call(messages, *args, **kwargs)

    config = AgentConfig(use_retrieval=False, use_llm_critic=False, clarify=False, explain=False)
    agent = AgentPipeline(LLM(BusyOnce(responses=[GOOD])), config)
    steps: list[dict[str, Any]] = []
    prediction = agent.predict("Who lives in Leeds?", shop_db, on_step=steps.append)
    assert prediction.error is None
    busy = [s for s in steps if s["step"] == "busy"]
    assert busy == [
        {"step": "busy", "label": "The model is busy; trying again in 2 s", "wait": 2.0}
    ]
    assert [s["step"] for s in steps][:3] == ["retrieve", "generate", "busy"]
