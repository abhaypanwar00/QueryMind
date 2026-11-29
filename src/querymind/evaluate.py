"""Execution-accuracy evaluation on BIRD questions.

A prediction is correct when its result rows equal the reference query's rows, compared as sets
(row order and duplicates are ignored), the same rule BIRD's official evaluation script uses.

Besides accuracy, a reliability score in the style of TrustSQL rewards knowing when not to answer:
+1 for a correct answer, 0 for abstaining, and -penalty for a wrong answer or a query that fails.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from querymind.bird import BirdError, BirdQuestion, database_path
from querymind.critic import referenced_tables
from querymind.pipeline import TextToSQL
from querymind.sandbox import DEFAULT_TIMEOUT_S, SQLExecutionError, execute_readonly

Status = Literal["correct", "wrong_result", "sql_error", "abstained"]
DIFFICULTIES = ("simple", "moderate", "challenging")


@dataclass(frozen=True)
class QuestionResult:
    question_id: int
    db_id: str
    difficulty: str
    question: str
    gold_sql: str
    predicted_sql: str | None
    status: Status
    error: str | None
    attempts: int
    latency_s: float
    tables: list[str] | None = None  # tables shown to the model on its first attempt
    tables_recalled: bool | None = None  # did those include every table the reference uses?
    steps: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class EvalReport:
    system: str
    model: str
    started_at: str
    results: list[QuestionResult] = field(default_factory=list)

    def summary(self, penalty: float = 1.0) -> dict[str, Any]:
        total = len(self.results)
        counts = Counter(r.status for r in self.results)
        wrong = counts["wrong_result"] + counts["sql_error"]

        def rate(n: float) -> float:
            return n / total if total else 0.0

        known = [r for r in self.results if r.tables_recalled is not None]
        by_difficulty = {}
        for level in (
            *DIFFICULTIES,
            *sorted({r.difficulty for r in self.results} - {*DIFFICULTIES}),
        ):
            group = [r for r in self.results if r.difficulty == level]
            if group:
                correct = sum(r.status == "correct" for r in group)
                by_difficulty[level] = {"correct": correct, "total": len(group)}
        return {
            "total": total,
            "correct": counts["correct"],
            "wrong_result": counts["wrong_result"],
            "sql_error": counts["sql_error"],
            "abstained": counts["abstained"],
            "execution_accuracy": rate(counts["correct"]),
            "valid_sql_rate": rate(counts["correct"] + counts["wrong_result"]),
            "abstention_rate": rate(counts["abstained"]),
            "reliability_penalty": penalty,
            "reliability_score": rate(counts["correct"] - penalty * wrong),
            "avg_attempts": rate(sum(r.attempts for r in self.results)),
            "retried_rate": rate(sum(r.attempts > 1 for r in self.results)),
            "table_recall": (
                sum(bool(r.tables_recalled) for r in known) / len(known) if known else None
            ),
            "avg_latency_s": rate(sum(r.latency_s for r in self.results)),
            "by_difficulty": by_difficulty,
        }

    def to_json(self, penalty: float = 1.0) -> dict[str, Any]:
        return {
            "system": self.system,
            "model": self.model,
            "started_at": self.started_at,
            "summary": self.summary(penalty),
            "results": [asdict(r) for r in self.results],
        }


def results_match(predicted: Sequence[tuple], gold: Sequence[tuple]) -> bool:
    return set(predicted) == set(gold)


def evaluate_question(
    system: TextToSQL, q: BirdQuestion, db_path: Path, timeout_s: float = DEFAULT_TIMEOUT_S
) -> QuestionResult:
    try:
        gold = execute_readonly(db_path, q.gold_sql, timeout_s=timeout_s, max_rows=None)
    except SQLExecutionError as exc:
        raise BirdError(
            f"Reference SQL for question {q.question_id} failed ({exc}). "
            "Run `querymind bird verify` to check the databases."
        ) from exc

    prediction = system.predict(q.question, db_path, q.evidence)
    status: Status
    error = prediction.error
    if prediction.abstained or prediction.clarification is not None:
        status = "abstained"  # asking a clarifying question is also declining to answer
    elif prediction.sql is None:
        status = "sql_error"
    else:
        try:
            predicted = execute_readonly(
                db_path, prediction.sql, timeout_s=timeout_s, max_rows=None
            )
            status = "correct" if results_match(predicted.rows, gold.rows) else "wrong_result"
        except SQLExecutionError as exc:
            status, error = "sql_error", str(exc)
    recalled = None
    if prediction.tables is not None:
        provided = {t.lower() for t in prediction.tables}
        recalled = referenced_tables(q.gold_sql) <= provided
    return QuestionResult(
        question_id=q.question_id,
        db_id=q.db_id,
        difficulty=q.difficulty,
        question=q.question,
        gold_sql=q.gold_sql,
        predicted_sql=prediction.sql,
        status=status,
        error=error,
        attempts=prediction.attempts,
        latency_s=round(prediction.latency_s, 3),
        tables=list(prediction.tables) if prediction.tables is not None else None,
        tables_recalled=recalled,
        steps=list(prediction.steps),
    )


def evaluate(
    system: TextToSQL,
    questions: Iterable[BirdQuestion],
    data_dir: Path,
    model: str = "",
    on_result: Callable[[QuestionResult], None] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> EvalReport:
    """Run `system` on every question and score its SQL by execution against the reference."""
    report = EvalReport(system.name, model, datetime.now(UTC).isoformat(timespec="seconds"))
    for q in questions:
        db_path = database_path(data_dir, q.db_id)
        if not db_path.is_file():
            raise BirdError(f"Database {q.db_id} is missing. Run `querymind bird download` first.")
        result = evaluate_question(system, q, db_path, timeout_s)
        report.results.append(result)
        if on_result:
            on_result(result)
    return report


def save_report(report: EvalReport, path: Path, penalty: float = 1.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report.to_json(penalty), indent=2, default=str) + "\n")
    return path


def format_summary(summary: dict[str, Any]) -> str:
    def pct(x: float) -> str:
        return f"{100 * x:5.1f}%"

    lines = [
        f"Execution accuracy   {pct(summary['execution_accuracy'])}"
        f"  ({summary['correct']}/{summary['total']})",
        f"Valid SQL            {pct(summary['valid_sql_rate'])}",
        f"Abstained            {pct(summary['abstention_rate'])}",
        f"Reliability score    {summary['reliability_score']:+.2f}"
        f"  (correct +1, abstain 0, wrong -{summary['reliability_penalty']:g})",
        f"Average attempts     {summary['avg_attempts']:.2f}"
        f"  ({100 * summary['retried_rate']:.0f}% of questions retried)",
        f"Average latency      {summary['avg_latency_s']:.1f}s",
    ]
    if summary["table_recall"] is not None:
        lines.append(
            f"Table recall         {pct(summary['table_recall'])}"
            "  (questions where the model saw every table it needed)"
        )
    for level, group in summary["by_difficulty"].items():
        lines.append(
            f"  {level:<18} {pct(group['correct'] / group['total'])}"
            f"  ({group['correct']}/{group['total']})"
        )
    return "\n".join(lines)
