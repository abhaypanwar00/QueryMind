import json
import sqlite3
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path

import pytest

from querymind.bird import (
    DATABASES_PREFIX,
    BirdError,
    BirdQuestion,
    database_path,
    download_questions,
    extract_databases,
    load_questions,
    load_subset_ids,
    select_subset,
    verify_databases,
)


def make_questions() -> list[BirdQuestion]:
    """500 questions with BIRD Mini-Dev's skewed difficulty mix across 11 databases."""
    mix = ["challenging"] * 460 + ["moderate"] * 32 + ["simple"] * 8
    return [
        BirdQuestion(i, f"db{i % 11}", f"q{i}", "", "SELECT 1", difficulty)
        for i, difficulty in enumerate(mix)
    ]


def test_subset_is_proportional_by_difficulty() -> None:
    questions = make_questions()
    ids = set(select_subset(questions, size=50))
    counts = Counter(q.difficulty for q in questions if q.question_id in ids)
    assert counts == {"challenging": 46, "moderate": 3, "simple": 1}


def test_subset_covers_every_database_and_has_no_duplicates() -> None:
    questions = make_questions()
    ids = select_subset(questions, size=50)
    assert len(ids) == len(set(ids)) == 50
    assert {q.db_id for q in questions if q.question_id in set(ids)} == {
        f"db{i}" for i in range(11)
    }


def test_subset_is_reproducible_and_seed_dependent() -> None:
    questions = make_questions()
    assert select_subset(questions, seed=1) == select_subset(questions, seed=1)
    assert select_subset(questions, seed=1) != select_subset(questions, seed=2)


def test_subset_keeps_tiny_strata() -> None:
    questions = make_questions()
    ids = set(select_subset(questions, size=10))
    assert {q.difficulty for q in questions if q.question_id in ids} == {
        "challenging",
        "moderate",
        "simple",
    }
    assert len(ids) == 10


def test_subset_rejects_oversized_request() -> None:
    with pytest.raises(ValueError):
        select_subset(make_questions()[:5], size=6)


def test_committed_subset_has_50_unique_ids() -> None:
    ids = load_subset_ids()
    assert len(ids) == len(set(ids)) == 50
    assert all(0 <= i < 500 for i in ids)


def write_jsonl(path: Path, rows: list[dict]) -> bytes:
    payload = "\n".join(json.dumps(r) for r in rows).encode()
    path.write_bytes(payload)
    return payload


def test_download_questions_verifies_checksum(tmp_path: Path) -> None:
    import hashlib

    source = tmp_path / "src.jsonl"
    payload = write_jsonl(source, [{"question_id": "0"}])
    good = hashlib.sha256(payload).hexdigest()

    dest = download_questions(tmp_path / "data", url=source.as_uri(), sha256=good)
    assert dest.read_bytes() == payload

    with pytest.raises(BirdError, match="Checksum mismatch"):
        download_questions(tmp_path / "other", url=source.as_uri(), sha256="0" * 64)
    assert not (tmp_path / "other").exists()


def test_load_questions_parses_rows(tmp_path: Path) -> None:
    path = tmp_path / "q.jsonl"
    write_jsonl(
        path,
        [
            {
                "question_id": "7",
                "db_id": "shop",
                "question": "How many?",
                "evidence": None,
                "SQL": "SELECT 1",
                "difficulty": "simple",
            }
        ],
    )
    assert load_questions(path) == [BirdQuestion(7, "shop", "How many?", "", "SELECT 1", "simple")]


def test_load_questions_missing_file_explains_fix(tmp_path: Path) -> None:
    with pytest.raises(BirdError, match="querymind bird download"):
        load_questions(tmp_path / "nope.jsonl")


def make_sqlite_bytes(tmp_path: Path, rows: int) -> bytes:
    path = tmp_path / "tmp.sqlite"
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])
    data = path.read_bytes()
    path.unlink()
    return data


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    path = tmp_path / "minidev.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(f"{DATABASES_PREFIX}shop/shop.sqlite", make_sqlite_bytes(tmp_path, 3))
        zf.writestr(f"{DATABASES_PREFIX}empty/empty.sqlite", make_sqlite_bytes(tmp_path, 0))
        zf.writestr(f"{DATABASES_PREFIX}shop/notes.txt", "ignored")
        zf.writestr(f"{DATABASES_PREFIX}../../../escape/escape.sqlite", "malicious")
        zf.writestr("minidev/MINIDEV_mysql/BIRD_dev.sql", "ignored")
    return path


def test_extract_only_requested_databases(tmp_path: Path, archive: Path) -> None:
    data = tmp_path / "data"
    written = extract_databases(data, ["shop"], source=archive, progress=lambda _: None)
    assert written == [database_path(data, "shop")]
    assert not database_path(data, "empty").exists()
    assert not list(tmp_path.rglob("escape*"))


def test_extract_skips_existing_and_reports_missing(tmp_path: Path, archive: Path) -> None:
    data = tmp_path / "data"
    extract_databases(data, ["shop"], source=archive, progress=lambda _: None)
    assert extract_databases(data, ["shop"], source=archive, progress=lambda _: None) == []
    with pytest.raises(BirdError, match="escape"):
        extract_databases(data, ["escape"], source=archive, progress=lambda _: None)


def test_verify_databases_flags_errors_empty_results_and_missing(
    tmp_path: Path, archive: Path
) -> None:
    data = tmp_path / "data"
    extract_databases(data, ["shop", "empty"], source=archive, progress=lambda _: None)
    questions = [
        BirdQuestion(1, "shop", "", "", "SELECT x FROM t", "simple"),
        BirdQuestion(2, "shop", "", "", "SELECT nope FROM t", "simple"),
        BirdQuestion(3, "empty", "", "", "SELECT x FROM t", "simple"),
        BirdQuestion(4, "absent", "", "", "SELECT 1", "simple"),
        BirdQuestion(5, "shop", "", "", "DELETE FROM t", "simple"),
    ]
    failures = {f.question_id: f.reason for f in verify_databases(data, questions)}
    assert set(failures) == {2, 3, 4, 5}
    assert failures[2].startswith("error")
    assert failures[3] == "no rows returned"
    assert failures[4] == "database missing"
    assert "readonly" in failures[5]  # databases are opened read-only
