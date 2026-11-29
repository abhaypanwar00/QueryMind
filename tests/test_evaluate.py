import json
import shutil
from pathlib import Path

import pytest

from querymind.bird import BirdError, BirdQuestion, database_path
from querymind.evaluate import (
    EvalReport,
    QuestionResult,
    evaluate,
    format_summary,
    results_match,
    save_report,
)
from querymind.pipeline import Prediction


class ScriptedSystem:
    """Answers each question with a fixed prediction, keyed by question text."""

    name = "scripted"

    def __init__(self, answers: dict[str, Prediction]) -> None:
        self.answers = answers

    def predict(self, question: str, db_path: Path, evidence: str = "") -> Prediction:
        return self.answers[question]


@pytest.fixture
def data_dir(tmp_path: Path, shop_db: Path) -> Path:
    data = tmp_path / "data"
    target = database_path(data, "shop")
    target.parent.mkdir(parents=True)
    shutil.copy(shop_db, target)
    return data


def q(qid: int, question: str, gold: str, difficulty: str = "simple") -> BirdQuestion:
    return BirdQuestion(qid, "shop", question, "", gold, difficulty)


def test_results_match_ignores_order_and_duplicates() -> None:
    assert results_match([(1,), (2,)], [(2,), (1,), (1,)])
    assert not results_match([(1,)], [(1,), (2,)])
    assert not results_match([(1, "a")], [("a", 1)])  # column order matters


def test_evaluate_scores_every_outcome(data_dir: Path) -> None:
    questions = [
        q(1, "right", "SELECT name FROM customers WHERE city = 'Leeds'"),
        q(2, "reordered", "SELECT id FROM customers", "moderate"),
        q(3, "wrong", "SELECT COUNT(*) FROM customers", "moderate"),
        q(4, "broken", "SELECT 1", "challenging"),
        q(5, "no sql", "SELECT 1", "challenging"),
        q(6, "abstain", "SELECT 1", "challenging"),
    ]
    system = ScriptedSystem(
        {
            "right": Prediction("SELECT name FROM customers WHERE id = 1", latency_s=2.0),
            "reordered": Prediction("SELECT id FROM customers ORDER BY id DESC", latency_s=1.0),
            "wrong": Prediction("SELECT COUNT(*) FROM customers WHERE city IS NULL", attempts=3),
            "broken": Prediction("SELECT nope FROM customers"),
            "no sql": Prediction(None, error="the model reply contained no SQL query"),
            "abstain": Prediction(None, abstained=True, error="ambiguous"),
        }
    )
    seen: list[int] = []
    report = evaluate(
        system, questions, data_dir, model="fake:m", on_result=lambda r: seen.append(r.question_id)
    )

    assert seen == [1, 2, 3, 4, 5, 6]
    assert [r.status for r in report.results] == [
        "correct",
        "correct",
        "wrong_result",
        "sql_error",
        "sql_error",
        "abstained",
    ]
    assert report.results[3].error == "no such column: nope"
    summary = report.summary(penalty=1.0)
    assert summary["execution_accuracy"] == pytest.approx(2 / 6)
    assert summary["valid_sql_rate"] == pytest.approx(3 / 6)
    assert summary["abstention_rate"] == pytest.approx(1 / 6)
    assert summary["reliability_score"] == pytest.approx((2 - 3) / 6)
    assert report.summary(penalty=10)["reliability_score"] == pytest.approx((2 - 30) / 6)
    assert summary["avg_attempts"] == pytest.approx(8 / 6)
    assert summary["avg_latency_s"] == pytest.approx(0.5)
    assert summary["by_difficulty"] == {
        "simple": {"correct": 1, "total": 1},
        "moderate": {"correct": 1, "total": 2},
        "challenging": {"correct": 0, "total": 3},
    }
    assert "33.3%  (2/6)" in format_summary(summary)


def test_evaluate_requires_databases_and_working_reference_sql(data_dir: Path) -> None:
    system = ScriptedSystem({"x": Prediction("SELECT 1")})
    missing = BirdQuestion(1, "absent", "x", "", "SELECT 1", "simple")
    with pytest.raises(BirdError, match="querymind bird download"):
        evaluate(system, [missing], data_dir)
    with pytest.raises(BirdError, match="querymind bird verify"):
        evaluate(system, [q(2, "x", "SELECT nope FROM customers")], data_dir)


def test_empty_report_summary_has_no_division_errors() -> None:
    summary = EvalReport("s", "m", "t").summary()
    assert summary["total"] == 0 and summary["execution_accuracy"] == 0.0


def test_save_report_writes_summary_and_results(tmp_path: Path) -> None:
    report = EvalReport("baseline", "fake:m", "2026-01-01T00:00:00+00:00")
    report.results.append(
        QuestionResult(1, "shop", "simple", "q", "SELECT 1", "SELECT 1", "correct", None, 1, 0.1)
    )
    path = save_report(report, tmp_path / "runs" / "r.json", penalty=2)
    saved = json.loads(path.read_text())
    assert saved["system"] == "baseline"
    assert saved["summary"]["reliability_penalty"] == 2
    assert saved["results"][0]["status"] == "correct"


def test_table_recall_and_retries_are_reported(data_dir: Path) -> None:
    gold = 'SELECT SUM(amount) FROM "order lines" o JOIN customers c ON c.id = o.customer_id'
    system = ScriptedSystem(
        {
            "both": Prediction(gold, tables=("customers", "order lines"), attempts=2),
            "one": Prediction(gold, tables=("customers",)),
            "unknown": Prediction(gold),
        }
    )
    questions = [q(1, "both", gold), q(2, "one", gold), q(3, "unknown", gold)]
    report = evaluate(system, questions, data_dir)
    assert [r.tables_recalled for r in report.results] == [True, False, None]
    summary = report.summary()
    assert summary["table_recall"] == pytest.approx(0.5)  # questions without table info skipped
    assert summary["retried_rate"] == pytest.approx(1 / 3)
    assert "Table recall" in format_summary(summary)
    assert "Table recall" not in format_summary(EvalReport("s", "m", "t").summary())
