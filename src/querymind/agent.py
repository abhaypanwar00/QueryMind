"""The QueryMind agent: a LangGraph state graph with retrieval, a Critic and a retry loop.

    retrieve ─┬─ verified query matches ──→ use_verified ─┐
              ├─ triage ─┬─ ambiguous ──→ clarifying question (end)
              │          ├─ no such data → abstain (end)
              │          └─ answerable ─┐
              └─────────────────────────┴→ generate → static check → execute → result check
                                              ^                                     │
                                              │                        LLM review ←─┘
                                              └── problem found, attempts left ──┘  │
                                                                     accept → explain (end)

Every check that finds a problem sends the query back to the generator with the reason. After
`max_attempts` generations the agent either answers with its best query or abstains.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Hashable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any, Literal, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langgraph.graph import END, START, StateGraph

from querymind.choices import SavedChoice, applicable, choice_lines
from querymind.clarify import (
    MAX_CLARIFICATIONS,
    WRITE_REASON,
    Clarification,
    Triage,
    answers_direction,
    asks_to_change_data,
    build_triage_messages,
    direction_clarification,
    glossary_clarification,
    parse_triage,
    with_clarifications,
)
from querymind.config import ConfigError
from querymind.conversation import (
    Discussion,
    HistoryTurn,
    Rewrite,
    build_discussion_messages,
    build_rewrite_messages,
    keep_earlier_choices,
    parse_discussion,
    parse_rewrite,
    previous_query_section,
)
from querymind.coverage import Coverage, compute_coverage, years_outside
from querymind.critic import (
    EMPTY_RESULT,
    Review,
    build_review_messages,
    parse_review,
    result_issues,
    result_warnings,
    static_issues,
)
from querymind.docs import (
    GlossaryTerm,
    SchemaDocs,
    load_docs_file,
    mentioned_terms,
    render_glossary,
)
from querymind.drift import SchemaRegistry, describe_changes, snapshot, structure_fingerprint
from querymind.engines import Database, as_database, count_rows
from querymind.explain import (
    Explanation,
    ExplanationModel,
    build_explain_messages,
    parse_explanation,
    with_definitions,
)
from querymind.fanout import DEFAULT_BUDGET_S, JoinCheck, check_joins
from querymind.llm import is_rate_limit_error, waiting_notice
from querymind.nonevents import NonEventColumn, find_non_event_columns
from querymind.pipeline import SYSTEMS, ChatModel, Prediction, build_messages, extract_sql
from querymind.receipt import DEFAULT_BUDGET_S as RECEIPT_BUDGET_S
from querymind.receipt import Receipt, ReceiptContext, build_receipt
from querymind.retrieval import SchemaRetriever
from querymind.sandbox import QueryResult, SQLExecutionError
from querymind.schema import Schema, render_links, render_schema
from querymind.status_check import STATUS_ISSUE, StatusFinding, unfiltered_statuses
from querymind.store import LOCAL_USER_ID
from querymind.values import ValueMatch, render_matches
from querymind.verified import VerifiedQuery, VerifiedStore, render_examples

Stage = Literal["format", "static", "execution", "result", "review", "verified", "passed"]
OnFailure = Literal["answer", "abstain"]
StructuredCall = Callable[[list[BaseMessage]], Any]

OnStep = Callable[[dict[str, Any]], None]

# What each step is called in progress updates; bookkeeping steps (accept, give_up) are not shown.
STEP_LABELS = {
    "contextualize": "Reading the conversation",
    "discuss": "Looking at the earlier answer",
    "retrieve": "Finding the relevant tables",
    "use_verified": "Using a verified query",
    "verified_failed": "The verified query no longer works; writing a new one",
    "triage": "Understanding the question",
    "generate": "Writing SQL",
    "static_check": "Checking the query",
    "execute": "Running the query",
    "result_check": "Checking the result",
    "review": "Reviewing the answer",
    "retry": "Fixing a problem the checks found",
    "explain": "Explaining the answer",
}

# The progress callback of the current run. A context variable reaches every node without
# threading the callback through the graph state (LangGraph copies the context into its workers).
_ON_STEP: ContextVar[OnStep | None] = ContextVar("querymind_on_step", default=None)

# The model for the current run when it is not the agent's own (a user's own key). Like the progress
# callback, a context variable reaches every step without passing the model through the graph state.
_MODEL: ContextVar[ChatModel | None] = ContextVar("querymind_model", default=None)

# Set for a run whose explanation is written afterwards (see AgentPipeline.explain), so the answer
# can be shown before it.
_DEFER_EXPLANATION: ContextVar[bool] = ContextVar("querymind_defer_explanation", default=False)


def _announced(name: str, node: Callable[[Any], Any]) -> Callable[[Any], Any]:
    label = STEP_LABELS.get(name)
    if label is None:
        return node

    def run_node(state: Any) -> Any:
        on_step = _ON_STEP.get()
        if on_step is not None:
            event: dict[str, Any] = {"step": name, "label": label}
            if name == "generate":
                event["attempt"] = state.get("generations", 0) + 1
            on_step(event)
        return node(state)

    return run_node


def _busy_step(on_step: OnStep | None) -> Callable[[float], None] | None:
    """A wait for a rate-limited model, as a progress step: the person sees why it is slow."""
    if on_step is None:
        return None
    return lambda seconds: on_step(
        {
            "step": "busy",
            "label": f"The model is busy; trying again in {seconds:g} s",
            "wait": seconds,
        }
    )


DEFAULT_MAX_ATTEMPTS = 3
REVIEW_ROWS = 50


@dataclass(frozen=True)
class AgentConfig:
    use_retrieval: bool = True
    use_llm_critic: bool = True
    use_result_checks: bool = True
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    on_failure: OnFailure = "answer"
    full_schema_on_retry: bool = True  # a retry sees every table, in case retrieval missed one
    clarify: bool = False  # triage the question first: answer, ask, or decline
    explain: bool = False  # explain the accepted answer in plain English
    show_values: bool = False  # also return the value behind a ranking (for people, not benchmarks)
    accept_repeated_empty: bool = False  # a second empty result is the answer (for people)
    use_join_check: bool = True  # retry when a join repeats the rows a total adds up
    join_check_s: float = DEFAULT_BUDGET_S  # time for the join check's own small queries
    # Send back, once, a total that keeps rows that did not go through (cancelled orders, failed
    # payments); an answer that keeps them anyway says so. For people, not benchmarks.
    use_status_check: bool = False
    receipt: bool = False  # attach an answer receipt (for people, not benchmarks)
    receipt_s: float = RECEIPT_BUDGET_S  # time for the receipt's counts


@dataclass
class _DatabaseContext:
    signature: Hashable  # changes when the database or its notes change
    schema: Schema
    docs: SchemaDocs
    fingerprint: str  # structure only
    pending_drift: list[str] = field(default_factory=list)
    coverage: Coverage | None = None  # the dates the data covers, read on first use
    coverage_checked: bool = False
    non_events: tuple[NonEventColumn, ...] | None = None  # status columns, read on first use


class _Inputs(TypedDict):
    question: str  # replaced by the standalone version when the message is a follow-up
    evidence: str
    database: Database
    clarifications: list[str]
    history: list[HistoryTurn]  # earlier questions in this conversation, oldest first
    user_id: str  # whose verified queries apply
    saved: list[SavedChoice]  # the person's saved meanings of ambiguous terms for this database


class AgentState(_Inputs, total=False):
    message: str  # what the user typed, before any rewriting
    follow_up: bool  # the message relied on earlier questions
    previous_text: str  # the previous question and SQL, for the generator to build on
    question_text: str  # the question plus the user's clarifications
    tables: list[str]  # tables shown to the model on the first attempt
    schema_text: str
    values_text: str  # database values the question mentions
    value_matches: list[ValueMatch]  # the same values, for the receipt
    terms: list[GlossaryTerm]  # business definitions the question uses
    saved_choices: list[SavedChoice]  # saved choices this question used
    glossary_text: str  # business definitions the question mentions
    examples_text: str  # verified queries for similar questions
    today: date | None
    verified_candidate: VerifiedQuery | None
    from_verified: bool
    decision: str  # triage outcome: answer, clarify or unanswerable
    reason: str
    clarification: Clarification | None
    turns: list[tuple[str, str]]  # (model reply, feedback) for each failed attempt
    generations: int
    reply: str
    sql: str | None
    result: QueryResult | None
    issues: list[str]
    join_check: JoinCheck | None  # the join check of the latest executed query
    stage: Stage
    steps: list[dict[str, Any]]
    warnings: list[str]
    explanation: Explanation | None
    about_previous: bool  # the message asks how an earlier answer was worked out
    discussion: Discussion | None  # the reply to such a message


def _feedback(issues: list[str]) -> str:
    listed = "\n".join(f"- {issue}" for issue in issues)
    return (
        f"That query has problems:\n{listed}\n\n"
        "Write a corrected query. Reply with the query in a ```sql code block and nothing else."
    )


FAILED = object()  # the result of a side step whose model reply could not be used


def _attempt(call: StructuredCall, messages: list[BaseMessage]) -> Any:
    """Run a side step (triage, review, explanation, follow-up rewriting) that may fail softly.

    Some models occasionally ignore the requested reply format (Groq reports this as
    `tool_use_failed`). Losing one side step should not lose the whole answer, so any error except
    a configuration problem or a quota/rate limit returns FAILED and the step falls back to a safe
    default.
    """
    try:
        return call(messages)
    except ConfigError:
        raise
    except Exception as exc:
        if is_rate_limit_error(exc):
            raise
        return FAILED


def _structured(llm: ChatModel, schema: type) -> StructuredCall:
    return llm.with_structured_output(schema).invoke  # type: ignore[attr-defined]


class AgentPipeline:
    """Schema retrieval, SQL generation, static and LLM critique, sandboxed execution, retries."""

    def __init__(
        self,
        llm: ChatModel,
        config: AgentConfig | None = None,
        retriever: SchemaRetriever | None = None,
        reviewer: StructuredCall | None = None,
        name: str = "agent",
        *,
        verified: VerifiedStore | None = None,
        registry: SchemaRegistry | None = None,
        triager: StructuredCall | None = None,
        explainer: StructuredCall | None = None,
        rewriter: StructuredCall | None = None,
        discusser: StructuredCall | None = None,
    ) -> None:
        self.llm = llm
        self.config = config or AgentConfig()
        self.name = name
        if self.config.use_retrieval and retriever is None:
            retriever = SchemaRetriever()
        self.retriever = retriever
        self.verified = verified
        self.registry = registry
        cfg = self.config
        self.reviewer = reviewer or (_structured(llm, Review) if cfg.use_llm_critic else None)
        self.triager = triager or (_structured(llm, Triage) if cfg.clarify else None)
        self.explainer = explainer or (_structured(llm, ExplanationModel) if cfg.explain else None)
        self._rewriter = rewriter  # created on first use: most runs have no conversation
        self._discusser = discusser  # likewise
        self._contexts: dict[str, _DatabaseContext] = {}  # by database key
        self.graph = self._build_graph()

    # --- database context and drift detection -----------------------------------------------

    def context_for(self, database: Database | Path) -> _DatabaseContext:
        """Schema and docs for `database`, reloaded when it changes (drift detection)."""
        database = as_database(database)
        signature = database.signature()
        cached = self._contexts.get(database.key)
        if cached is not None and cached.signature == signature:
            return cached
        schema = database.load_schema()
        context = _DatabaseContext(
            signature, schema, load_docs_file(database.docs_path), structure_fingerprint(schema)
        )
        if self.registry is not None:
            context.pending_drift = self.registry.check(database, schema)
        elif cached is not None:
            context.pending_drift = describe_changes(snapshot(cached.schema), snapshot(schema))
        if cached is not None and self.retriever is not None:
            self.retriever.forget(database)
        self._contexts[database.key] = context
        return context

    def forget(self, database: Database | Path) -> None:
        """Drop everything kept about a database that was deleted."""
        database = as_database(database)
        self._contexts.pop(database.key, None)
        if self.retriever is not None:
            self.retriever.drop(database)
        if self.registry is not None:
            self.registry.forget(database)

    def coverage_for(self, database: Database | Path) -> Coverage | None:
        """Which dates the data covers (worked out once per version of the database)."""
        context = self.context_for(database)
        if not context.coverage_checked:
            context.coverage = compute_coverage(as_database(database), context.schema)
            context.coverage_checked = True
        return context.coverage

    def schema_for(self, database: Database | Path) -> Schema:
        return self.context_for(database).schema

    def non_events_for(self, database: Database | Path) -> tuple[NonEventColumn, ...]:
        """Status columns whose rows did not go through (read once per version of the data)."""
        context = self.context_for(database)
        if context.non_events is None:
            try:
                found = find_non_event_columns(as_database(database), context.schema)
            except Exception:  # a guard, not a requirement: without it the answer still stands
                found = []
            context.non_events = tuple(found)
        return context.non_events

    def _status_findings(self, state: AgentState) -> list[StatusFinding]:
        if not self.config.use_status_check or state.get("from_verified") or not state["sql"]:
            return []
        database = state["database"]
        return unfiltered_statuses(
            state["sql"], self.schema_for(database), self.non_events_for(database), database.dialect
        )

    # --- nodes ------------------------------------------------------------------------------

    def _model(self) -> ChatModel:
        return _MODEL.get() or self.llm

    def _side(self, attr: str, schema: type) -> StructuredCall:
        """The structured call for a side step, on this run's model."""
        override = _MODEL.get()
        if override is not None:
            # Built inside the call, so a model without structured output fails softly too.
            return lambda messages: _structured(override, schema)(messages)
        if attr == "_rewriter" and self._rewriter is None:
            self._rewriter = _structured(self.llm, Rewrite)
        if attr == "_discusser" and self._discusser is None:
            self._discusser = _structured(self.llm, Discussion)
        return getattr(self, attr)

    def _contextualize(self, state: AgentState) -> AgentState:
        today = self.context_for(state["database"]).docs.today
        # The user's answers go with the message, so "Keep only those" decides what it means.
        message = with_clarifications(state["question"], state["clarifications"])
        messages = build_rewrite_messages(message, state["history"], today)
        raw = _attempt(self._side("_rewriter", Rewrite), messages)
        rewritten = parse_rewrite(None if raw is FAILED else raw, state["question"])
        previous = previous_query_section(state["history"]) if rewritten.follow_up else ""
        update: AgentState = {
            "message": state["question"],
            "question": rewritten.question,
            "follow_up": rewritten.follow_up,
            "previous_text": previous,
            # Only an earlier query can be explained; without one, answer from the data.
            "about_previous": rewritten.about_previous_answer
            and any(turn.sql for turn in state["history"]),
        }
        if rewritten.follow_up:
            # A follow-up keeps what the user already chose ("gross revenue") for the answer it
            # builds on, so the same clarifying question is not asked again.
            earlier = next((turn for turn in reversed(state["history"]) if turn.sql), None)
            inherited = [
                c
                for c in (earlier.clarifications if earlier else ())
                if c.strip() and c not in state["clarifications"]
            ]
            if inherited:
                update["clarifications"] = [*inherited, *state["clarifications"]]
        if raw is FAILED:
            update["warnings"] = [
                "This message could not be linked to the earlier questions, so it was answered on "
                "its own. Rephrase it as a complete question if the answer is not what you meant."
            ]
        return update

    def _discuss(self, state: AgentState) -> AgentState:
        """Explain how an earlier answer was worked out, from its query and assumptions."""
        docs = self.context_for(state["database"]).docs
        terms = mentioned_terms(docs, f"{state['message']}\n{state['question']}")
        messages = build_discussion_messages(
            state["message"], state["question"], state["history"], render_glossary(terms)
        )
        raw = _attempt(self._side("_discusser", Discussion), messages)
        discussion = None if raw is FAILED else parse_discussion(raw)
        if discussion is not None:
            discussion = keep_earlier_choices(discussion, state["history"])
        return {"discussion": discussion}

    def _retrieve(self, state: AgentState) -> AgentState:
        database = state["database"]
        context = self.context_for(database)
        schema, docs = context.schema, context.docs
        question = with_clarifications(state["question"], state["clarifications"])
        # A saved choice answers an ambiguity the question leaves open. It joins the text the later
        # steps read, but not `clarifications`: those mean "already asked", which would stop a
        # question about a second ambiguous term.
        applied = applicable(docs, f"{question}\n{state['evidence']}", state.get("saved", []))
        if applied:
            question = with_clarifications(
                state["question"], [*state["clarifications"], *choice_lines(applied)]
            )
        warnings = list(state.get("warnings", []))  # e.g. from reading the conversation
        if context.pending_drift:
            warnings.append(
                "The database schema changed: " + "; ".join(context.pending_drift) + "."
            )
            context.pending_drift = []

        values_text = ""
        value_matches: list[ValueMatch] = []
        if self.retriever is not None and self.config.use_retrieval:
            found = self.retriever.retrieve(schema, database, question, state["evidence"])
            tables = found.tables
            values_text = render_matches(found.values, database.dialect)
            value_matches = list(found.values)
        else:
            tables = [t.name for t in schema.tables]

        candidate, examples = None, []
        if self.verified is not None:
            for match in self.verified.find(database, question, user_id=state["user_id"]):
                if match.reusable and candidate is None:
                    candidate = match.query
                elif not match.reusable:
                    examples.append(match)

        terms = mentioned_terms(docs, f"{question}\n{state['evidence']}")
        return {
            "question_text": question,
            "tables": tables,
            "schema_text": render_schema(schema, tables, docs, question),
            "values_text": values_text,
            "value_matches": value_matches,
            "terms": terms,
            "saved_choices": applied,
            "glossary_text": render_glossary(terms),
            "examples_text": render_examples(examples),
            "today": docs.today,
            "verified_candidate": candidate,
            "from_verified": False,
            "decision": "answer",
            "turns": [],
            "steps": [],
            "generations": 0,
            "warnings": warnings,
        }

    def _use_verified(self, state: AgentState) -> AgentState:
        candidate = state["verified_candidate"]
        assert candidate is not None
        return {
            "sql": candidate.sql,
            "reply": "",
            "result": None,
            "issues": [],
            "stage": "verified",
            "from_verified": True,
        }

    def _verified_failed(self, state: AgentState) -> AgentState:
        update = self._record(state, passed=False, keep_turn=False)
        update["warnings"] = [
            *state["warnings"],
            "A verified query for this question no longer passes the checks (the schema may have "
            "changed), so a new query was written.",
        ]
        update["from_verified"] = False
        update["verified_candidate"] = None
        return update

    def _triage(self, state: AgentState) -> AgentState:
        context = self.context_for(state["database"])
        allow = len(state["clarifications"]) < MAX_CLARIFICATIONS
        text = f"{state['question_text']}\n{state['evidence']}"
        if asks_to_change_data(state["question"]):
            return {"decision": "unanswerable", "reason": WRITE_REASON, "clarification": None}
        coverage = self.coverage_for(state["database"])
        if coverage and (years := years_outside(text, coverage.first, coverage.last)):
            listed = " and ".join(str(year) for year in years)
            reason = f"The data covers {coverage.describe()}, so there is nothing for {listed}."
            return {"decision": "unanswerable", "reason": reason, "clarification": None}
        # Once the user has answered a clarifying question, even in their own words ("same as
        # before"), the answer stands: the glossary check does not ask it again.
        answered = bool(state["clarifications"])
        message = state.get("message") or state["question"]
        # Asked until answered: choices carried over from an earlier question do not count.
        direction = not answers_direction(state["clarifications"])
        if allow and direction and (clarification := direction_clarification(message)):
            return {
                "decision": "clarify",
                "clarification": clarification,
            }  # never guess a direction
        if allow and not answered and (clarification := glossary_clarification(context.docs, text)):
            return {"decision": "clarify", "clarification": clarification}
        assert self.triager is not None
        messages = build_triage_messages(
            state["question_text"],
            render_schema(context.schema, None, context.docs),
            state["evidence"],
            state["glossary_text"],
            state["today"],
            allow_clarify=allow,
            links=render_links(context.schema),
            coverage=coverage.text() if coverage else "",
        )
        raw = _attempt(self._side("triager", Triage), messages)
        triage = parse_triage(None if raw is FAILED else raw, allow_clarify=allow)
        return {
            "decision": triage.decision,
            "reason": triage.reason,
            "clarification": triage.clarification,
        }

    def _generate(self, state: AgentState) -> AgentState:
        schema_text = state["schema_text"]
        turns = list(state["turns"])
        if turns and self.config.full_schema_on_retry and self.config.use_retrieval:
            context = self.context_for(state["database"])
            schema_text = render_schema(context.schema, None, context.docs, state["question_text"])
        messages: list[BaseMessage] = list(
            build_messages(
                state["question_text"],
                schema_text,
                state["evidence"],
                state["values_text"],
                state["glossary_text"],
                state["today"],
                state["examples_text"],
                state.get("previous_text", ""),
                dialect=state["database"].dialect,
                show_values=self.config.show_values,
            )
        )
        for reply, feedback in turns:
            messages += [AIMessage(reply), HumanMessage(feedback)]
        reply = self._model().invoke(messages).text
        sql = extract_sql(reply)
        issues = [] if sql else ["Reply with one SQL query in a ```sql code block."]
        return {
            "reply": reply,
            "sql": sql,
            "result": None,
            "issues": issues,
            "stage": "format",
            "schema_text": schema_text,
            "generations": state["generations"] + 1,
        }

    def _static_check(self, state: AgentState) -> AgentState:
        assert state["sql"] is not None
        database = state["database"]
        issues = static_issues(state["sql"], self.schema_for(database), database.dialect)
        return {"issues": issues, "stage": "static"}

    def _execute(self, state: AgentState) -> AgentState:
        assert state["sql"] is not None
        database = state["database"]
        try:
            result = database.execute(state["sql"], max_rows=REVIEW_ROWS)
        except SQLExecutionError as exc:
            return {"issues": [f"{database.engine} error: {exc}"], "stage": "execution"}
        return {"result": result, "issues": [], "stage": "execution"}

    def _result_check(self, state: AgentState) -> AgentState:
        result = state["result"]
        assert result is not None and state["sql"] is not None
        if not self.config.use_result_checks:
            return {"issues": [], "stage": "result", "join_check": None}
        issues = result_issues(result)
        if self._accepted_empty(state):
            issues = []  # two attempts found nothing: "no matching rows" is the answer
        update: AgentState = {"issues": issues, "stage": "result", "join_check": None}
        if not issues and result.rows and self.config.use_join_check:
            database = state["database"]
            check = check_joins(
                state["sql"], database, self.schema_for(database), self.config.join_check_s
            )
            update["issues"] = check.issues()
            update["join_check"] = check
        if not update["issues"] and result.rows and not self._status_sent_back(state):
            update["issues"] = [f.issue() for f in self._status_findings(state)]
        return update

    @staticmethod
    def _status_sent_back(state: AgentState) -> bool:
        """The status check already sent a query back: a second time it only warns."""
        return any(
            issue.startswith(STATUS_ISSUE) for step in state["steps"] for issue in step["issues"]
        )

    @staticmethod
    def _empty_before(state: AgentState) -> bool:
        return any(
            step["stage"] == "result" and any(i.startswith(EMPTY_RESULT) for i in step["issues"])
            for step in state["steps"]
        )

    def _review(self, state: AgentState) -> AgentState:
        assert state["sql"] is not None and state["result"] is not None and self.reviewer
        messages = build_review_messages(
            state["question_text"],
            state["evidence"],
            state["schema_text"],
            state["sql"],
            state["result"],
            state["values_text"],
            state["glossary_text"],
            state["today"],
            dialect=state["database"].dialect,
            show_values=self.config.show_values,
        )
        raw = _attempt(self._side("reviewer", Review), messages)
        if raw is FAILED:
            note = "The answer was not reviewed by the model this time; the other checks passed."
            return {"issues": [], "stage": "review", "warnings": [*state["warnings"], note]}
        review = parse_review(raw)
        return {"issues": list(review.issues), "stage": "review"}

    def _record(self, state: AgentState, passed: bool, keep_turn: bool = True) -> AgentState:
        step = {
            "sql": state.get("sql"),
            "stage": "passed" if passed else state["stage"],
            "issues": list(state.get("issues", [])),
            "executed": state.get("result") is not None,
            "verified": bool(state.get("from_verified")),
        }
        update: AgentState = {"steps": [*state["steps"], step]}
        if not passed and keep_turn:
            update["turns"] = [*state["turns"], (state["reply"], _feedback(state["issues"]))]
        return update

    def _retry(self, state: AgentState) -> AgentState:
        return self._record(state, passed=False)

    def _accept(self, state: AgentState) -> AgentState:
        update = self._record(state, passed=True)
        result = state["result"]
        if result is not None and state["sql"] is not None and self.config.use_result_checks:
            update["warnings"] = [
                *state["warnings"],
                *result_warnings(state["sql"], result, state["database"].dialect),
                *(f.warning() for f in self._status_findings(state)),
            ]
        return update

    def _give_up(self, state: AgentState) -> AgentState:
        return self._record(state, passed=False, keep_turn=False)

    def _explain(self, state: AgentState) -> AgentState:
        assert self.explainer and state["sql"] is not None and state["result"] is not None
        explanation = self._explanation(
            state["question_text"], state["database"], state["sql"], state["result"]
        )
        return {"explanation": explanation}

    def _explanation(
        self,
        question: str,
        database: Database,
        sql: str,
        result: QueryResult,
        total_rows: int | None = None,
    ) -> Explanation | None:
        docs = self.context_for(database).docs
        coverage = self.coverage_for(database)
        if result.truncated and total_rows is None:
            total_rows = count_rows(database, sql)  # so a summary can say how many rows there are
        messages = build_explain_messages(
            question,
            sql,
            result,
            render_glossary(mentioned_terms(docs, question)),
            docs.today,
            coverage.text() if coverage else "",
            total_rows,
            docs.currency,
        )
        raw = _attempt(self._side("explainer", ExplanationModel), messages)
        explanation = None if raw is FAILED else parse_explanation(raw)
        if explanation is None:
            return None
        return with_definitions(explanation, mentioned_terms(docs, question))

    def explain(
        self,
        question: str,
        database: Database | Path,
        sql: str,
        result: QueryResult,
        llm: ChatModel | None = None,
        total_rows: int | None = None,
    ) -> Explanation | None:
        """Explain an answer after it was shown (for runs with `defer_explanation`)."""
        if not self.config.explain:
            return None
        token = _MODEL.set(llm)
        try:
            return self._explanation(question, as_database(database), sql, result, total_rows)
        finally:
            _MODEL.reset(token)

    # --- routing ----------------------------------------------------------------------------

    def _on_issues(self, state: AgentState) -> str:
        if state.get("from_verified"):
            return "verified_failed"
        return "retry" if state["generations"] < self.config.max_attempts else "give_up"

    def _route(self, next_node: str) -> Callable[[AgentState], str]:
        def route(state: AgentState) -> str:
            return self._on_issues(state) if state["issues"] else next_node

        return route

    def _after_retrieve(self, state: AgentState) -> str:
        if state["verified_candidate"] is not None:
            return "use_verified"
        return self._after_verified(state)

    def _after_verified(self, state: AgentState) -> str:
        return "triage" if self.config.clarify else "generate"

    def _after_triage(self, state: AgentState) -> str:
        return "generate" if state["decision"] == "answer" else END

    def _after_result(self, state: AgentState) -> str:
        if state["issues"]:
            return self._on_issues(state)
        if state.get("from_verified") or not self.config.use_llm_critic:
            return "accept"
        if self._accepted_empty(state):
            return "accept"  # the reviewer would only ask to loosen the filter a third time
        return "review"

    def _accepted_empty(self, state: AgentState) -> bool:
        result = state["result"]
        return (
            self.config.accept_repeated_empty
            and result is not None
            and not result.rows
            and self._empty_before(state)
        )

    def _build_graph(self) -> Any:
        graph = StateGraph(AgentState)
        for name, node in [
            ("contextualize", self._contextualize),
            ("discuss", self._discuss),
            ("retrieve", self._retrieve),
            ("use_verified", self._use_verified),
            ("verified_failed", self._verified_failed),
            ("triage", self._triage),
            ("generate", self._generate),
            ("static_check", self._static_check),
            ("execute", self._execute),
            ("result_check", self._result_check),
            ("review", self._review),
            ("retry", self._retry),
            ("accept", self._accept),
            ("give_up", self._give_up),
            ("explain", self._explain),
        ]:
            graph.add_node(name, _announced(name, node))

        graph.add_conditional_edges(
            START, lambda state: "contextualize" if state["history"] else "retrieve"
        )
        graph.add_conditional_edges(
            "contextualize",
            lambda state: "discuss" if state.get("about_previous") else "retrieve",
        )
        # A failed explanation falls back to answering the message from the data.
        graph.add_conditional_edges(
            "discuss", lambda state: END if state.get("discussion") else "retrieve"
        )
        graph.add_conditional_edges("retrieve", self._after_retrieve)
        graph.add_edge("use_verified", "static_check")
        graph.add_conditional_edges("verified_failed", self._after_verified)
        graph.add_conditional_edges("triage", self._after_triage)
        graph.add_conditional_edges("generate", self._route("static_check"))
        graph.add_conditional_edges("static_check", self._route("execute"))
        graph.add_conditional_edges("execute", self._route("result_check"))
        graph.add_conditional_edges("result_check", self._after_result)
        graph.add_conditional_edges("review", self._route("accept"))
        graph.add_edge("retry", "generate")
        graph.add_conditional_edges(
            "accept",
            lambda state: (
                "explain" if self.config.explain and not _DEFER_EXPLANATION.get() else END
            ),
        )
        graph.add_edge("give_up", END)
        graph.add_edge("explain", END)
        return graph.compile()

    # --- entry point ------------------------------------------------------------------------

    def run(
        self,
        question: str,
        database: Database | Path,
        evidence: str = "",
        clarifications: Sequence[str] = (),
        on_step: OnStep | None = None,
        history: Sequence[HistoryTurn] = (),
        user_id: str = LOCAL_USER_ID,
        llm: ChatModel | None = None,
        defer_explanation: bool = False,
        saved: Sequence[SavedChoice] = (),
    ) -> AgentState:
        state = AgentState(
            question=question,
            evidence=evidence,
            database=as_database(database),
            clarifications=list(clarifications),
            history=list(history),
            user_id=user_id,
            saved=list(saved),
        )
        limit = 10 * self.config.max_attempts + 20
        token, model_token = _ON_STEP.set(on_step), _MODEL.set(llm)
        defer_token = _DEFER_EXPLANATION.set(defer_explanation)
        try:
            with waiting_notice(_busy_step(on_step)):
                return self.graph.invoke(state, config={"recursion_limit": limit})
        finally:
            _ON_STEP.reset(token)
            _MODEL.reset(model_token)
            _DEFER_EXPLANATION.reset(defer_token)

    def predict(
        self,
        question: str,
        database: Database | Path,
        evidence: str = "",
        clarifications: Sequence[str] = (),
        on_step: OnStep | None = None,
        history: Sequence[HistoryTurn] = (),
        user_id: str = LOCAL_USER_ID,
        llm: ChatModel | None = None,
        defer_explanation: bool = False,
        saved: Sequence[SavedChoice] = (),
    ) -> Prediction:
        """Answer `question`.

        `history` holds the earlier questions of the conversation, so a follow-up such as "and in
        2026?" is understood; `on_step` is called with each step as it starts (for progress UIs);
        `saved` holds the person's saved choices for ambiguous terms in this database.
        """
        started = time.perf_counter()
        final = self.run(
            question,
            database,
            evidence,
            clarifications,
            on_step,
            history,
            user_id,
            llm,
            defer_explanation,
            saved,
        )
        common = {
            "latency_s": time.perf_counter() - started,
            "tables": tuple(final.get("tables", ())),
            "warnings": tuple(final.get("warnings", ())),
            "interpreted_question": final["question"] if final.get("follow_up") else None,
            "clarifications": tuple(final.get("clarifications", ())),
            "saved_choices": tuple(final.get("saved_choices", ())),
        }
        if final.get("discussion") is not None:
            return Prediction(None, attempts=0, discussion=final["discussion"], **common)
        if final["decision"] == "clarify":
            return Prediction(None, attempts=0, clarification=final["clarification"], **common)
        if final["decision"] == "unanswerable":
            return Prediction(None, abstained=True, attempts=0, error=final["reason"], **common)

        steps = final["steps"]
        passed = steps[-1]["stage"] == "passed"
        executed = [s for s in steps if s["executed"]]
        best = steps[-1] if passed else (executed[-1] if executed else steps[-1])
        error = None
        if not passed:
            error = "; ".join(steps[-1]["issues"]) or "no query passed the checks"
        receipt = None
        if self.config.receipt and best["sql"] and best["executed"]:
            receipt = self._receipt(final, best["sql"])
        return Prediction(
            sql=best["sql"],
            abstained=not passed and self.config.on_failure == "abstain",
            attempts=final["generations"],
            error=error,
            steps=tuple(steps),
            verified=passed and bool(steps[-1]["verified"]),
            explanation=final.get("explanation"),
            receipt=receipt,
            **common,
        )

    def _receipt(self, final: AgentState, sql: str) -> Receipt | None:
        """The receipt for the answered query (its join check is reused when it is current)."""
        database = final["database"]
        schema = self.schema_for(database)
        check = final.get("join_check")
        if check is None or check.sql != sql:
            check = check_joins(sql, database, schema, self.config.join_check_s)
        context = ReceiptContext(
            question=final["question"],
            clarifications=tuple(final.get("clarifications", ())),
            values=tuple(final.get("value_matches", ())),
            terms=tuple(final.get("terms", ())),
            today=final.get("today"),
            saved=tuple(final.get("saved_choices", ())),
        )
        try:
            return build_receipt(sql, database, schema, context, check, self.config.receipt_s)
        except Exception:
            return None  # a receipt is a courtesy: never lose an answer over it


def build_system(
    name: str,
    llm: Any,
    index_dir: Path | None = None,
    on_failure: OnFailure = "answer",
    *,
    clarify: bool = False,
    explain: bool = False,
    verified: VerifiedStore | None = None,
    registry: SchemaRegistry | None = None,
) -> Any:
    """Build one of the evaluated configurations (they differ only in which parts are on).

    `clarify` (triage: answer, ask or decline) and `explain` only matter to a person asking, so
    benchmark runs leave them off.
    """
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
    # `explain` means a person is asking (the web app, `querymind ask`), who also wants to see the
    # value behind a ranking; benchmark runs keep strict column rules.
    config = replace(
        configs[name],
        on_failure=on_failure,
        clarify=clarify,
        explain=explain,
        show_values=explain,
        accept_repeated_empty=explain,
        receipt=explain,
        use_status_check=explain,
    )
    retriever = SchemaRetriever(index_dir) if config.use_retrieval else None
    return AgentPipeline(
        llm, config, retriever=retriever, name=name, verified=verified, registry=registry
    )
