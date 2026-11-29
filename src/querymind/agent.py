"""The QueryMind agent: a LangGraph state graph with retrieval, a Critic and a retry loop.

    retrieve -> generate -> static check -> execute -> LLM review -> done
                   ^             |             |           |
                   +------ problems found, attempts left --+

Every check that finds a problem sends the query back to the generator with the reason. After
`max_attempts` generations the agent either answers with its best query or abstains.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from querymind.critic import (
    Review,
    ReviewResult,
    build_review_messages,
    parse_review,
    static_issues,
)
from querymind.pipeline import SYSTEMS, ChatModel, Prediction, build_messages, extract_sql
from querymind.retrieval import SchemaRetriever
from querymind.sandbox import QueryResult, SQLExecutionError, execute_readonly
from querymind.schema import Schema, load_schema, render_schema
from querymind.values import render_matches

Stage = Literal["format", "static", "execution", "review", "passed"]
OnFailure = Literal["answer", "abstain"]
Reviewer = Callable[[list[BaseMessage]], Any]

DEFAULT_MAX_ATTEMPTS = 3
REVIEW_ROWS = 50


@dataclass(frozen=True)
class AgentConfig:
    use_retrieval: bool = True
    use_llm_critic: bool = True
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    on_failure: OnFailure = "answer"
    full_schema_on_retry: bool = True  # a retry sees every table, in case retrieval missed one


class _Inputs(TypedDict):
    question: str
    evidence: str
    db_path: Path


class AgentState(_Inputs, total=False):
    tables: list[str]  # tables shown to the model on the first attempt
    schema_text: str
    values_text: str  # database values the question mentions
    turns: list[tuple[str, str]]  # (model reply, feedback) for each failed attempt
    reply: str
    sql: str | None
    result: QueryResult | None
    issues: list[str]
    stage: Stage
    steps: list[dict[str, Any]]


def _feedback(issues: list[str]) -> str:
    listed = "\n".join(f"- {issue}" for issue in issues)
    return (
        f"That query has problems:\n{listed}\n\n"
        "Write a corrected query. Reply with the query in a ```sql code block and nothing else."
    )


class AgentPipeline:
    """Schema retrieval, SQL generation, static and LLM critique, sandboxed execution, retries."""

    def __init__(
        self,
        llm: ChatModel,
        config: AgentConfig | None = None,
        retriever: SchemaRetriever | None = None,
        reviewer: Reviewer | None = None,
        name: str = "agent",
    ) -> None:
        self.llm = llm
        self.config = config or AgentConfig()
        self.name = name
        if self.config.use_retrieval and retriever is None:
            retriever = SchemaRetriever()
        self.retriever = retriever
        if reviewer is None and self.config.use_llm_critic:
            structured = llm.with_structured_output(Review)  # type: ignore[attr-defined]
            reviewer = structured.invoke
        self.reviewer = reviewer
        self._schemas: dict[Path, Schema] = {}
        self.graph = self._build_graph()

    def schema_for(self, db_path: Path) -> Schema:
        key = db_path.resolve()
        if key not in self._schemas:
            self._schemas[key] = load_schema(db_path)
        return self._schemas[key]

    # --- nodes ------------------------------------------------------------------------------

    def _retrieve(self, state: AgentState) -> AgentState:
        schema = self.schema_for(state["db_path"])
        values_text = ""
        if self.retriever is not None and self.config.use_retrieval:
            context = self.retriever.retrieve(
                schema, state["db_path"], state["question"], state["evidence"]
            )
            tables, values_text = context.tables, render_matches(context.values)
        else:
            tables = [t.name for t in schema.tables]
        return {
            "tables": tables,
            "schema_text": render_schema(schema, tables),
            "values_text": values_text,
            "turns": [],
            "steps": [],
        }

    def _generate(self, state: AgentState) -> AgentState:
        schema_text = state["schema_text"]
        turns = list(state["turns"])
        if turns and self.config.full_schema_on_retry and self.config.use_retrieval:
            schema_text = render_schema(self.schema_for(state["db_path"]))
        messages: list[BaseMessage] = list(
            build_messages(state["question"], schema_text, state["evidence"], state["values_text"])
        )
        for reply, feedback in turns:
            messages += [AIMessage(reply), HumanMessage(feedback)]
        reply = self.llm.invoke(messages).text
        sql = extract_sql(reply)
        issues = [] if sql else ["Reply with one SQL query in a ```sql code block."]
        return {
            "reply": reply,
            "sql": sql,
            "result": None,
            "issues": issues,
            "stage": "format",
            "schema_text": schema_text,
        }

    def _static_check(self, state: AgentState) -> AgentState:
        assert state["sql"] is not None
        issues = static_issues(state["sql"], self.schema_for(state["db_path"]))
        return {"issues": issues, "stage": "static"}

    def _execute(self, state: AgentState) -> AgentState:
        assert state["sql"] is not None
        try:
            result = execute_readonly(state["db_path"], state["sql"], max_rows=REVIEW_ROWS)
        except SQLExecutionError as exc:
            return {"issues": [f"SQLite error: {exc}"], "stage": "execution"}
        return {"result": result, "issues": [], "stage": "execution"}

    def _review(self, state: AgentState) -> AgentState:
        assert state["sql"] is not None and state["result"] is not None and self.reviewer
        messages = build_review_messages(
            state["question"],
            state["evidence"],
            state["schema_text"],
            state["sql"],
            state["result"],
            state["values_text"],
        )
        review: ReviewResult = parse_review(self.reviewer(messages))
        return {"issues": list(review.issues), "stage": "review"}

    def _record(self, state: AgentState, passed: bool) -> AgentState:
        step = {
            "sql": state.get("sql"),
            "stage": "passed" if passed else state["stage"],
            "issues": list(state.get("issues", [])),
            "executed": state.get("result") is not None,
        }
        steps = [*state["steps"], step]
        update: AgentState = {"steps": steps}
        if not passed:
            update["turns"] = [*state["turns"], (state["reply"], _feedback(state["issues"]))]
        return update

    def _retry(self, state: AgentState) -> AgentState:
        return self._record(state, passed=False)

    def _accept(self, state: AgentState) -> AgentState:
        return self._record(state, passed=True)

    def _give_up(self, state: AgentState) -> AgentState:
        update = self._record(state, passed=False)
        update.pop("turns", None)
        return update

    # --- routing ----------------------------------------------------------------------------

    def _route(self, next_node: str) -> Callable[[AgentState], str]:
        def route(state: AgentState) -> str:
            if not state["issues"]:
                return next_node
            return "retry" if len(state["steps"]) + 1 < self.config.max_attempts else "give_up"

        return route

    def _build_graph(self) -> Any:
        graph = StateGraph(AgentState)
        graph.add_node("retrieve", self._retrieve)
        graph.add_node("generate", self._generate)
        graph.add_node("static_check", self._static_check)
        graph.add_node("execute", self._execute)
        graph.add_node("retry", self._retry)
        graph.add_node("accept", self._accept)
        graph.add_node("give_up", self._give_up)

        after_execute = "review" if self.config.use_llm_critic else "accept"
        if self.config.use_llm_critic:
            graph.add_node("review", self._review)
            graph.add_conditional_edges("review", self._route("accept"))

        graph.add_edge(START, "retrieve")
        graph.add_edge("retrieve", "generate")
        graph.add_conditional_edges("generate", self._route("static_check"))
        graph.add_conditional_edges("static_check", self._route("execute"))
        graph.add_conditional_edges("execute", self._route(after_execute))
        graph.add_edge("retry", "generate")
        graph.add_edge("accept", END)
        graph.add_edge("give_up", END)
        return graph.compile()

    # --- entry point ------------------------------------------------------------------------

    def run(self, question: str, db_path: Path, evidence: str = "") -> AgentState:
        state = AgentState(question=question, evidence=evidence, db_path=db_path)
        limit = 4 * self.config.max_attempts + 10
        return self.graph.invoke(state, config={"recursion_limit": limit})

    def predict(self, question: str, db_path: Path, evidence: str = "") -> Prediction:
        started = time.perf_counter()
        final = self.run(question, db_path, evidence)
        steps = final["steps"]
        passed = steps[-1]["stage"] == "passed"
        executed = [s for s in steps if s["executed"]]
        best = steps[-1] if passed else (executed[-1] if executed else steps[-1])
        abstain = not passed and self.config.on_failure == "abstain"
        error = None
        if not passed:
            error = "; ".join(steps[-1]["issues"]) or "no query passed the checks"
        return Prediction(
            sql=best["sql"],
            abstained=abstain,
            attempts=len(steps),
            error=error,
            latency_s=time.perf_counter() - started,
            tables=tuple(final["tables"]),
            steps=tuple(steps),
        )


def build_system(
    name: str, llm: Any, index_dir: Path | None = None, on_failure: OnFailure = "answer"
) -> Any:
    """Build one of the evaluated configurations (they differ only in which parts are on)."""
    from querymind.pipeline import BaselinePipeline

    if name == "baseline":
        return BaselinePipeline(llm)
    configs = {
        "rag": AgentConfig(use_retrieval=True, use_llm_critic=False, max_attempts=1),
        "critic": AgentConfig(use_retrieval=False, use_llm_critic=True),
        "agent": AgentConfig(use_retrieval=True, use_llm_critic=True),
    }
    if name not in configs:
        raise ValueError(f"unknown system {name!r}; choose from {', '.join(SYSTEMS)}")
    config = replace(configs[name], on_failure=on_failure)
    retriever = SchemaRetriever(index_dir) if config.use_retrieval else None
    return AgentPipeline(llm, config, retriever=retriever, name=name)
