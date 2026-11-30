from collections.abc import Sequence
from pathlib import Path

import pytest

from querymind.clarify import Clarification, Option
from querymind.pipeline import Prediction
from querymind.smoke import SmokeItem, lenient_match, load_smoke_items, run_item, summarise


@pytest.mark.parametrize(
    ("predicted", "gold", "expected"),
    [
        ([(1,)], [(1,)], True),
        ([(0.12715,)], [(0.127154,)], True),  # rounded to two decimals
        ([(12.72,)], [(0.1272,)], True),  # a percentage equals the fraction
        ([("NY", 25), ("CA", 19)], [("CA",), ("NY",)], True),  # extra column, any order
        ([(25, "NY")], [("NY",)], True),
        ([(1,)], [(2,)], False),
        ([("NY",)], [("NY",), ("CA",)], False),
        ([], [(1,)], False),
        ([(1,)], [(1, 2)], False),
    ],
)
def test_lenient_match(predicted: list[tuple], gold: list[tuple], expected: bool) -> None:
    assert lenient_match(predicted, gold) is expected


def scripted(*predictions: Prediction):
    queue = list(predictions)
    seen: list[Sequence[str]] = []
    histories: list[Sequence] = []

    def predict(question: str, clarifications: Sequence[str], history: Sequence = ()) -> Prediction:
        seen.append(clarifications)
        histories.append(history)
        return queue.pop(0)

    predict.seen = seen  # type: ignore[attr-defined]
    predict.histories = histories  # type: ignore[attr-defined]
    return predict


ASK = Clarification("Gross or net?", (Option("gross revenue"), Option("net revenue")))
COUNT = "SELECT COUNT(*) FROM customers"


def test_answer_items(shop_db: Path) -> None:
    item = SmokeItem("n", "How many?", "answer", gold_sql=COUNT)
    assert run_item(item, shop_db, scripted(Prediction("SELECT 3"))).passed
    wrong = run_item(item, shop_db, scripted(Prediction("SELECT 4")))
    assert not wrong.passed and "expected [(3,)]" in wrong.detail
    asked = run_item(item, shop_db, scripted(Prediction(None, clarification=ASK)))
    assert (asked.passed, asked.outcome) == (False, "asked")


def test_clarify_items_check_the_question_and_the_follow_up(shop_db: Path) -> None:
    item = SmokeItem("r", "Revenue?", "clarify", gold_sql=COUNT, clarification="net revenue")
    predict = scripted(Prediction(None, clarification=ASK), Prediction("SELECT 3"))
    result = run_item(item, shop_db, predict)
    assert result.passed and predict.seen == [(), ("net revenue",)]  # type: ignore[attr-defined]
    answered = run_item(item, shop_db, scripted(Prediction("SELECT 3")))
    assert (answered.passed, answered.outcome) == (False, "answered")
    vague = SmokeItem("v", "Best customers?", "clarify")
    assert run_item(vague, shop_db, scripted(Prediction(None, clarification=ASK))).passed


def test_abstain_items(shop_db: Path) -> None:
    item = SmokeItem("s", "Salaries?", "abstain")
    declined = Prediction(None, abstained=True, error="No salary data.")
    assert run_item(item, shop_db, scripted(declined)).passed
    assert not run_item(item, shop_db, scripted(Prediction("SELECT 1"))).passed


def test_explain_items_pass_only_with_an_explanation(shop_db: Path) -> None:
    from querymind.conversation import Discussion

    item = SmokeItem("e", "Did you subtract refunds?", "explain", earlier=("Top product?",))
    explained = Prediction(None, discussion=Discussion(answer="No, refunds were not used."))
    result = run_item(item, shop_db, scripted(Prediction("SELECT 1"), explained))
    assert (result.passed, result.outcome) == (True, "explained")
    declined = Prediction(None, abstained=True, error="Profit is not defined.")
    result = run_item(item, shop_db, scripted(Prediction("SELECT 1"), declined))
    assert (result.passed, result.outcome) == (False, "declined")


def test_packaged_smoke_set_is_well_formed() -> None:
    items = load_smoke_items()
    assert len(items) == len({i.id for i in items}) >= 15
    assert {i.expect for i in items} == {"answer", "clarify", "abstain", "explain"}
    assert all(i.gold_sql for i in items if i.expect == "answer")
    summary = summarise([])
    assert summary == {}


def test_smoke_reference_queries_run_on_the_demo_database(tmp_path: Path) -> None:
    from querymind.demo_db import build_demo_db
    from querymind.sandbox import execute_readonly

    db = tmp_path / "retail.sqlite"
    build_demo_db(db, scale=0.05)
    for item in load_smoke_items():
        if item.gold_sql:
            assert execute_readonly(db, item.gold_sql).rows, item.id


def test_conversation_items_pass_history_from_earlier_answers(shop_db: Path) -> None:
    item = SmokeItem(
        "f", "and in Leeds?", "answer", gold_sql="SELECT 1", earlier=("How many customers?",)
    )
    earlier = Prediction("SELECT COUNT(*) AS n FROM customers")
    predict = scripted(earlier, Prediction("SELECT 1", interpreted_question="How many in Leeds?"))
    assert run_item(item, shop_db, predict).passed
    first, second = predict.histories  # type: ignore[attr-defined]
    assert first == ()
    [turn] = second
    assert turn.question == "How many customers?"
    assert (turn.columns, turn.rows, turn.row_count) == (("n",), ((3,),), 1)


def test_numbers_written_as_text_match_numbers() -> None:
    assert lenient_match([("2025", 7.0)], [(2025, 7)])
    assert not lenient_match([("2025a",)], [(2025,)])


def test_a_clarifying_question_asked_earlier_is_remembered(shop_db: Path) -> None:
    from querymind.smoke import _as_history

    turn = _as_history(shop_db, "Top product?", Prediction(None, clarification=ASK))
    assert (turn.question, turn.sql, turn.asked) == ("Top product?", None, "Gross or net?")
