from pathlib import Path

import pytest

from querymind.pipeline import Prediction
from querymind.sandbox import execute_readonly
from querymind.traps import (
    OMITS,
    REPEATS,
    Disclosure,
    legacy_flags,
    load_trap_items,
    no_disclosure,
    run_trap,
    score_detector,
    summarise_traps,
)


@pytest.fixture(scope="module")
def retail_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    from querymind.demo_db import build_demo_db

    path = tmp_path_factory.mktemp("traps") / "retail.sqlite"
    build_demo_db(path, scale=0.2)
    return path


def test_trap_items_load_and_cover_every_kind() -> None:
    items = load_trap_items()
    assert len({i.id for i in items}) == len(items)
    assert {i.kind for i in items} == {*REPEATS, *OMITS, "safe"}
    assert all(i.wrong_sql for i in items if i.kind in REPEATS)
    assert all(i.disclose for i in items if i.kind in OMITS)


def test_every_wrong_query_gives_a_different_answer(retail_db: Path) -> None:
    for item in load_trap_items():
        right = execute_readonly(retail_db, item.right_sql).rows
        assert right, item.id
        if item.wrong_sql:
            wrong = execute_readonly(retail_db, item.wrong_sql).rows
            assert sorted(wrong) != sorted(right), item.id


def test_the_duplicate_row_warning_catches_none_of_the_traps(retail_db: Path) -> None:
    score = score_detector(load_trap_items(), legacy_flags(retail_db), no_disclosure)
    assert (score.caught, score.false_alarms, score.disclosed) == (0, 0, 0)
    assert score.repeats == 9 and score.omissions == 8


def test_run_trap_scores_the_answer_and_the_disclosure(retail_db: Path) -> None:
    item = next(i for i in load_trap_items() if i.id == "days-to-ship")
    right = Prediction(item.right_sql)
    result = run_trap(item, retail_db, lambda q: right, lambda p, d: d.column == "shipped_date")
    assert result.correct and result.disclosed and not result.flagged

    wrong = Prediction("SELECT 1", error="not every check passed")
    result = run_trap(item, retail_db, lambda q: wrong, lambda p, d: False)
    assert not result.correct and result.disclosed is False and result.flagged

    summary = summarise_traps([result])
    assert summary["correct"] == 0 and summary["omissions"] == 1
    assert (summary["flagged"], summary["unflagged_wrong"], summary["silent"]) == (1, 0, 0)

    quiet = run_trap(item, retail_db, lambda q: Prediction("SELECT 1"), lambda p, d: False)
    told = run_trap(item, retail_db, lambda q: Prediction("SELECT 1"), lambda p, d: True)
    assert quiet.silent and told.unflagged_wrong and not told.silent


def test_disclosure_names_a_column_or_a_table() -> None:
    assert Disclosure("empty", column="x").table is None


def test_receipts_name_the_rows_every_trap_leaves_out(retail_db: Path) -> None:
    from querymind.engines import SQLiteDatabase
    from querymind.receipt import ReceiptContext, build_receipt, discloses

    db = SQLiteDatabase(retail_db)
    schema = db.load_schema()
    items = load_trap_items()
    questions = {item.trap_sql: item.question for item in items}

    def receipt_discloses(sql: str, disclosure: Disclosure) -> bool:
        receipt = build_receipt(sql, db, schema, ReceiptContext(questions[sql]))
        return discloses(receipt, disclosure.kind, disclosure.table, disclosure.column)

    score = score_detector(items, lambda sql: False, receipt_discloses)
    assert (score.disclosed, score.omissions) == (8, 8)
