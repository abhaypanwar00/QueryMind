"""A behaviour test on the demo database: answer, clarify, or decline, as each question needs.

BIRD only has answerable questions, so this hand-written set checks the trust features: each
item says whether QueryMind should answer (and with which result), ask a clarifying question
(and, given the answer, return the right result), or decline because the data does not exist.

Results are compared leniently here (numbers rounded to two decimals, a fraction equal to the same
percentage, extra columns allowed) because the point is behaviour, not output format; BIRD keeps
the strict official comparison.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from importlib import resources
from itertools import permutations
from pathlib import Path
from typing import Any, Literal

from querymind.conversation import PREVIEW_ROWS, HistoryTurn
from querymind.sandbox import SQLExecutionError, execute_readonly

Expect = Literal["answer", "clarify", "abstain", "explain"]
_NUMERIC = re.compile(r"-?\d+(\.\d+)?")


@dataclass(frozen=True)
class SmokeItem:
    id: str
    question: str
    expect: Expect
    gold_sql: str | None = None
    clarification: str | None = None  # the answer to give when QueryMind asks
    earlier: tuple[str, ...] = ()  # questions asked first in the same conversation


@dataclass(frozen=True)
class SmokeResult:
    id: str
    expect: Expect
    passed: bool
    outcome: str  # what QueryMind did
    detail: str = ""
    sql: str | None = None


def load_smoke_items() -> list[SmokeItem]:
    data = json.loads(resources.files("querymind.data").joinpath("smoke_retail.json").read_text())
    return [SmokeItem(**{**item, "earlier": tuple(item.get("earlier", ()))}) for item in data]


def _numeric_text(value: Any) -> Any:
    """'2025' -> 2025.0: SQLite date functions return years and months as text."""
    if isinstance(value, str) and _NUMERIC.fullmatch(value.strip()):
        return float(value)
    return value


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _same(a: Any, b: Any) -> bool:
    x, y = _number(_numeric_text(a)), _number(_numeric_text(b))
    if x is None or y is None:
        return a == b
    return any(round(x * k, 2) == round(y, 2) for k in (1, 100, 0.01))


def _rows_match(predicted: Sequence[tuple], gold: Sequence[tuple]) -> bool:
    """Every distinct gold row has a matching predicted row, and vice versa."""
    predicted, gold = list(dict.fromkeys(predicted)), list(dict.fromkeys(gold))

    def covered(rows: Sequence[tuple], by: Sequence[tuple]) -> bool:
        return all(any(all(map(_same, row, other)) for other in by) for row in rows)

    return covered(gold, predicted) and covered(predicted, gold)


def lenient_match(predicted: Sequence[tuple], gold: Sequence[tuple]) -> bool:
    """Same rows, allowing format differences and extra predicted columns."""
    if not predicted or not gold:
        return not predicted and not gold
    width, available = len(gold[0]), len(predicted[0])
    if available < width:
        return False
    for columns in permutations(range(available), width):  # results have few columns
        projected = [tuple(row[i] for i in columns) for row in predicted]
        if _rows_match(projected, gold):
            return True
    return False


# predict(question, clarifications, history) -> Prediction
Predict = Callable[[str, Sequence[str], Sequence[HistoryTurn]], Any]


def _check_answer(db_path: Path, prediction: Any, gold_sql: str) -> tuple[bool, str, str]:
    if prediction.clarification is not None:
        return False, "asked", prediction.clarification.question
    if prediction.abstained or prediction.sql is None:
        return False, "declined", prediction.error or ""
    try:
        got = execute_readonly(db_path, prediction.sql, max_rows=None).rows
    except SQLExecutionError as exc:
        return False, "answered", f"query failed: {exc}"
    gold = execute_readonly(db_path, gold_sql, max_rows=None).rows
    if lenient_match(got, gold):
        return True, "answered", ""
    return False, "answered", f"got {got[:3]}, expected {gold[:3]}"


def _as_history(db_path: Path, message: str, prediction: Any) -> HistoryTurn:
    """What a client would remember about an answered question."""
    question = prediction.interpreted_question or message
    explanation = getattr(prediction, "explanation", None)
    assumptions = tuple(explanation.assumptions) if explanation else ()
    if prediction.sql is None:
        asked = prediction.clarification.question if prediction.clarification else ""
        return HistoryTurn(question, asked=asked)
    try:
        result = execute_readonly(db_path, prediction.sql, max_rows=PREVIEW_ROWS)
    except SQLExecutionError:
        return HistoryTurn(question, prediction.sql, assumptions=assumptions)
    rows = tuple(tuple(row) for row in result.rows)
    return HistoryTurn(
        question, prediction.sql, result.columns, rows, len(rows), assumptions=assumptions
    )


def run_item(item: SmokeItem, db_path: Path, predict: Predict) -> SmokeResult:
    history: list[HistoryTurn] = []
    for message in item.earlier:  # the conversation before the question being checked
        history.append(_as_history(db_path, message, predict(message, (), tuple(history))))

    def ask(clarifications: Sequence[str]) -> Any:
        return predict(item.question, clarifications, tuple(history))

    first = ask(())
    if item.expect == "explain":  # a question about the earlier answer, not for the data
        discussion = getattr(first, "discussion", None)
        if discussion is not None:
            return SmokeResult(item.id, item.expect, True, "explained", discussion.answer)
        outcome = "declined" if first.abstained else "asked" if first.clarification else "answered"
        return SmokeResult(item.id, item.expect, False, outcome, sql=first.sql)
    if item.expect == "abstain":
        if first.abstained and first.clarification is None:
            return SmokeResult(item.id, item.expect, True, "declined", first.error or "")
        outcome = "asked" if first.clarification else "answered"
        return SmokeResult(item.id, item.expect, False, outcome, sql=first.sql)
    if item.expect == "answer":
        assert item.gold_sql is not None
        passed, outcome, detail = _check_answer(db_path, first, item.gold_sql)
        return SmokeResult(item.id, item.expect, passed, outcome, detail, first.sql)

    if first.clarification is None:
        outcome = "declined" if first.abstained else "answered"
        return SmokeResult(item.id, item.expect, False, outcome, sql=first.sql)
    asked = first.clarification.question
    if item.clarification is None or item.gold_sql is None:
        return SmokeResult(item.id, item.expect, True, "asked", asked)
    second = ask((item.clarification,))
    passed, outcome, detail = _check_answer(db_path, second, item.gold_sql)
    detail = f"asked {asked!r}; after {item.clarification!r}: {outcome}" + (
        f" ({detail})" if detail else ""
    )
    return SmokeResult(item.id, item.expect, passed, "asked", detail, second.sql)


def run_smoke(
    items: Sequence[SmokeItem],
    db_path: Path,
    predict: Predict,
    on_result: Callable[[SmokeResult], None] | None = None,
) -> list[SmokeResult]:
    results = []
    for item in items:
        result = run_item(item, db_path, predict)
        results.append(result)
        if on_result:
            on_result(result)
    return results


def summarise(results: Sequence[SmokeResult]) -> dict[str, dict[str, int]]:
    totals: Counter[str] = Counter(r.expect for r in results)
    passed: Counter[str] = Counter(r.expect for r in results if r.passed)
    return {kind: {"passed": passed[kind], "total": totals[kind]} for kind in totals}
