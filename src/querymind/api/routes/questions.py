"""Questions and answers: asking (plain or streamed), Retry and follow-ups, exports, feedback and
verified queries.

    POST   /api/ask            answer a question (or ask a clarifying question, or decline)
    POST   /api/ask/stream     the same, as server-sent events with each step
    POST   /api/refine         after Retry: what should change about the answer
    POST   /api/follow-ups     questions to ask next
    POST   /api/export         a query's full result as CSV, Excel, JSON or SQLite
    POST   /api/feedback       thumbs up saves a verified query; thumbs down is logged
    GET    /api/verified       list verified queries
    DELETE /api/verified/{id}  remove one
"""

from __future__ import annotations

import logging
import queue
import threading
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response, StreamingResponse

from querymind.agent import STEP_LABELS, OnStep
from querymind.api.deps import OwnKey, OwnKeyHeaders, User, limited
from querymind.api.errors import SERVER_ERROR, model_error_brief, model_failure
from querymind.api.schemas import (
    AnsweredIn,
    AppliedChoiceOut,
    AskRequest,
    AskResponse,
    ChangeOut,
    ChartOut,
    ClarificationOut,
    ExplanationOut,
    ExportRequest,
    FeedbackRequest,
    FeedbackResponse,
    FollowUpsOut,
    ReceiptOut,
    VerifiedOut,
)
from querymind.api.service import Service
from querymind.api.streaming import ClientGone, sse_events, step_sender
from querymind.charts import suggest_chart
from querymind.choices import SavedChoice
from querymind.clarify import with_clarifications
from querymind.config import ConfigError
from querymind.connections import connection_key
from querymind.critic import check_query, static_issues
from querymind.docs import mentioned_terms, render_glossary
from querymind.engines import DatabaseUnavailableError, count_rows
from querymind.exports import export_file, file_name, plain_value
from querymind.refine import Answered, suggest_change, suggest_follow_ups
from querymind.sandbox import QueryResult, SQLExecutionError
from querymind.store import DemoLimitReached
from querymind.titles import generate_title
from querymind.verified import db_key

MAX_RESULT_ROWS = 500
MAX_EXPORT_ROWS = 100_000

logger = logging.getLogger(__name__)


def router(service: Service) -> APIRouter:
    routes = APIRouter()
    uploads, connections = service.uploads, service.connections
    assert uploads is not None and connections is not None, "call service.start() first"

    def use_demo(user: dict[str, Any], own: OwnKey | None) -> int | None:
        """Count a question on the site's key against the free demo allowance; returns how many
        are left today (None when the question does not use the demo)."""
        if own is not None or not service.settings.auth:
            return None
        try:
            return service.store.use_demo(
                user["id"],
                datetime.now(UTC).date(),
                user_limit=service.settings.demo_daily_limit,
                global_limit=service.settings.demo_global_limit,
            )
        except DemoLimitReached as exc:
            raise HTTPException(429, str(exc)) from exc

    def answer(
        request: AskRequest,
        user: dict[str, Any],
        own: OwnKey | None = None,
        on_step: OnStep | None = None,
        defer_explanation: bool = False,
    ) -> AskResponse:
        """Run the agent on the question, then run its query and shape the reply."""
        name, database, private = service.database(request.database, user["id"])
        service.require_key(private, own)
        llm = service.own_llm(own)
        demo_remaining = use_demo(user, own)
        saved = [
            SavedChoice(c["term"], c["choice"], c["id"])
            for c in service.store.list_choices(user["id"], name)
        ]
        try:
            prediction = service.agent.predict(
                request.question,
                database,
                clarifications=request.clarifications,
                on_step=on_step,
                history=[item.to_turn() for item in request.history],
                user_id=user["id"],
                llm=llm,
                defer_explanation=defer_explanation,
                saved=saved,
            )
        except ConfigError:
            raise
        except DatabaseUnavailableError as exc:
            raise HTTPException(503, str(exc)) from exc
        except Exception as exc:
            quota = (
                f"Your {own.label} key has reached its rate limit or quota. Wait a minute, "
                "or check your plan with the provider."
                if own
                else "The language model's request quota is used up. Try again later, or "
                "add your own API key in Settings."
            )
            raise model_failure(
                exc,
                service.settings,
                own,
                quota=quota,
                failed="The language model request failed ({message}). Please try again.",
            ) from exc

        base = {
            "question": request.question,
            "database": name,
            "currency": service.agent.context_for(database).docs.currency or None,
            # Every choice the answer used, including ones carried over from the answer a
            # follow-up builds on, so the web app can pass them on to the next follow-up.
            "clarifications": list(prediction.clarifications) or request.clarifications,
            "warnings": list(prediction.warnings),
            "attempts": prediction.attempts,
            "latency_ms": round(prediction.latency_s * 1000),
            "interpreted_question": prediction.interpreted_question,
            "demo_remaining": demo_remaining,
            "saved_choices": [
                AppliedChoiceOut(id=c.id, term=c.term, choice=c.choice)
                for c in prediction.saved_choices
            ],
        }
        if prediction.discussion is not None:
            return AskResponse(
                status="explained",
                message=prediction.discussion.answer,
                suggested_question=prediction.discussion.suggested_question or None,
                **base,
            )
        if prediction.clarification is not None:
            clarification = ClarificationOut.of(prediction.clarification)
            return AskResponse(status="clarify", clarification=clarification, **base)
        if prediction.abstained or prediction.sql is None:
            message = prediction.error or "This question could not be answered."
            return AskResponse(status="declined", message=message, **base)

        try:
            result = database.execute(prediction.sql, max_rows=MAX_RESULT_ROWS)
        except SQLExecutionError as exc:
            return AskResponse(
                status="declined", sql=prediction.sql, message=f"The query failed: {exc}", **base
            )
        chart = suggest_chart(
            result.columns, result.rows, prediction.interpreted_question or request.question
        )
        total_rows = len(result.rows)
        if result.truncated:
            total_rows = count_rows(database, prediction.sql)
        explanation = prediction.explanation
        return AskResponse(
            status="answered",
            sql=prediction.sql,
            columns=list(result.columns),
            rows=[[plain_value(v) for v in row] for row in result.rows],
            row_count=len(result.rows),
            truncated=result.truncated,
            total_rows=total_rows,
            chart=ChartOut.of(chart) if chart else None,
            explanation=ExplanationOut.of(explanation) if explanation else None,
            receipt=ReceiptOut.of(prediction.receipt) if prediction.receipt else None,
            explanation_pending=defer_explanation and service.agent.config.explain,
            checks_passed=prediction.error is None,
            check_notes=prediction.error,
            verified=prediction.verified,
            **base,
        )

    @routes.post("/api/ask", dependencies=[limited("ask", "questions")])
    def ask(request: AskRequest, user: User, own: OwnKeyHeaders) -> AskResponse:
        return answer(request, user, own)

    def explain_later(
        request: AskRequest, user: dict[str, Any], own: OwnKey | None, response: AskResponse
    ) -> dict[str, Any] | None:
        """The explanation of an answer that was already sent (None when it could not be made)."""
        _, database, _ = service.database(request.database, user["id"])
        question = with_clarifications(
            response.interpreted_question or request.question, response.clarifications
        )
        result = QueryResult(
            tuple(response.columns), [tuple(r) for r in response.rows], response.truncated, 0.0
        )
        try:
            explanation = service.agent.explain(
                question,
                database,
                response.sql or "",
                result,
                service.own_llm(own),
                response.total_rows,
            )
        except Exception:  # the answer is already shown; a missing explanation is not an error
            return None
        return ExplanationOut.of(explanation).model_dump() if explanation else None

    @routes.post("/api/ask/stream", dependencies=[limited("ask", "questions")])
    def ask_stream(request: AskRequest, user: User, own: OwnKeyHeaders) -> StreamingResponse:
        """Like /api/ask, but sends each step as a server-sent event, then the answer.

        Events: `step` ({step, label, attempt?}) while working, then one `result` (the AskResponse)
        or one `error` ({status, detail}); then `explanation` when it was left for later, and
        `title` ({title}) when the request asked for one.
        """
        # An unknown database or a missing key: a plain error response, before streaming.
        service.require_key(service.database(request.database, user["id"]).private, own)
        events: queue.Queue[tuple[str, Any] | None] = queue.Queue()
        gone = threading.Event()  # set when the browser stops listening

        def work() -> None:
            try:
                response = answer(
                    request,
                    user,
                    own,
                    on_step=step_sender(events, gone),
                    defer_explanation=True,
                )
                if gone.is_set():
                    return
                events.put(("result", response.model_dump()))
                if response.explanation_pending:  # the answer is shown; now explain it
                    events.put(("step", {"step": "explain", "label": STEP_LABELS["explain"]}))
                    events.put(("explanation", explain_later(request, user, own, response)))
                # A new chat: name it after its first question.
                if request.title and not gone.is_set():
                    title = generate_title(service.llm_for(own), request.question)
                    events.put(("title", {"title": title}))
            except ClientGone:
                pass  # nobody is listening: stop here
            except HTTPException as exc:
                events.put(("error", {"status": exc.status_code, "detail": exc.detail}))
            except (ConfigError, DatabaseUnavailableError) as exc:
                events.put(("error", {"status": 503, "detail": str(exc)}))
            except Exception:  # reported to the client instead of dropping the stream
                logger.exception("Answering a streamed question failed")
                events.put(("error", {"status": 500, "detail": SERVER_ERROR}))
            finally:
                events.put(None)

        threading.Thread(target=work, daemon=True).start()
        headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
        return StreamingResponse(
            sse_events(events, gone), media_type="text/event-stream", headers=headers
        )

    def answered(request: AnsweredIn, user: dict[str, Any], own: OwnKey | None) -> Answered:
        """The answer to reason about, with the definitions its question mentions (a private
        database needs an own key)."""
        target = service.database(request.database, user["id"])
        service.require_key(target.private, own)
        docs = service.agent.context_for(target.database).docs
        return Answered(
            question=request.question,
            sql=request.sql or "",
            understood=request.understood or "",
            summary=request.summary,
            assumptions=tuple(request.assumptions),
            glossary=render_glossary(mentioned_terms(docs, request.question)),
        )

    @routes.post("/api/refine", dependencies=[limited("suggest", "requests")])
    def refine(request: AnsweredIn, user: User, own: OwnKeyHeaders) -> ChangeOut:
        """After "Retry": one clarifying question whose choices are changes to the answer."""
        change = answered(request, user, own)
        return ChangeOut.of(suggest_change(service.llm_for(own), change))

    @routes.post("/api/follow-ups", dependencies=[limited("suggest", "requests")])
    def follow_ups(request: AnsweredIn, user: User, own: OwnKeyHeaders) -> FollowUpsOut:
        """Up to three questions to ask next about an answer; a model failure says why."""
        about = answered(request, user, own)
        llm = service.llm_for(own)
        try:
            return FollowUpsOut(questions=suggest_follow_ups(llm, about))
        except Exception as exc:
            brief = model_error_brief(exc, service.settings, own)
            logger.warning("Follow-ups: the model failed (%s)", brief)
            raise model_failure(
                exc,
                service.settings,
                own,
                quota="The model's rate limit or quota is used up ({message}).",
                failed="The model could not suggest follow-ups ({message}).",
            ) from exc

    @routes.post("/api/export", dependencies=[limited("query", "exports")])
    def export(request: ExportRequest, user: User) -> Response:
        """The full result of a query as a CSV, Excel, JSON or SQLite file (up to MAX_EXPORT_ROWS
        rows), for downloading."""
        name, database, _ = service.database(request.database, user["id"])
        schema = service.agent.context_for(database).schema
        problems = static_issues(request.sql, schema, database.dialect)
        if problems:
            raise HTTPException(400, "; ".join(problems))
        try:
            result = database.execute(request.sql, max_rows=MAX_EXPORT_ROWS)
        except SQLExecutionError as exc:
            raise HTTPException(400, str(exc)) from exc
        data, media_type = export_file(result.columns, result.rows, request.format)
        filename = file_name(request.title, name, request.format)
        headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
        if result.truncated:
            headers["X-QueryMind-Truncated"] = str(MAX_EXPORT_ROWS)
        return Response(data, media_type=media_type, headers=headers)

    @routes.post("/api/feedback", dependencies=[limited("query", "ratings")])
    def feedback(request: FeedbackRequest, user: User) -> FeedbackResponse:
        name, database, _ = service.database(request.database, user["id"])
        if request.rating == "down":
            service.store.add_feedback(
                user["id"],
                database=name,
                question=request.question,
                clarifications=request.clarifications,
                sql=request.sql,
                rating=request.rating,
                comment=request.comment,
            )
            return FeedbackResponse(saved=True)
        context = service.agent.context_for(database)
        problems = check_query(database, request.sql, context.schema)
        if problems:
            raise HTTPException(400, "Not saved: " + "; ".join(problems))
        question = with_clarifications(request.question, request.clarifications)
        query_id = service.verified.add(
            database, question, request.sql, context.fingerprint, user_id=user["id"]
        )
        return FeedbackResponse(saved=True, verified_id=query_id)

    @routes.get("/api/verified")
    def list_verified(user: User, database: str | None = Query(default=None)) -> list[VerifiedOut]:
        by_key = {db_key(p): n for n, p in service.databases.items()}
        by_key |= {db_key(uploads.path_for(r)): r["id"] for r in uploads.list(user["id"])}
        by_key |= {connection_key(r["id"]): r["id"] for r in connections.list(user["id"])}
        target = service.database(database, user["id"]).database if database else None
        return [
            VerifiedOut(
                id=q.id,
                database=by_key.get(q.db, q.db),
                question=q.question,
                sql=q.sql,
                created_at=q.created_at,
            )
            for q in service.verified.list(target, user_id=user["id"])
            if q.db in by_key
        ]

    @routes.delete("/api/verified/{query_id}", status_code=204)
    def delete_verified(query_id: int, user: User) -> None:
        if not service.verified.remove(query_id, user_id=user["id"]):
            raise HTTPException(404, f"No verified query #{query_id}.")

    return routes
