import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from querymind.cli import main


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run every CLI test in an empty folder with no keys, so the real .env is never read."""
    monkeypatch.chdir(tmp_path)
    for var in ("GOOGLE_API_KEY", "GROQ_API_KEY", "QUERYMIND_DATA_DIR", "QUERYMIND_CACHE_DIR"):
        monkeypatch.delenv(var, raising=False)
    return tmp_path


def test_demo_db_builds_database(isolated: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["demo-db", "--scale", "0.02"]) == 0
    path = isolated / "data" / "retail.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] > 0
    assert "orders" in capsys.readouterr().out


def test_llm_check_without_key_gives_actionable_error(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["llm", "check"]) == 2
    err = capsys.readouterr().err
    assert "GOOGLE_API_KEY is not set" in err
    assert "keys.example.env" in err


def test_bird_verify_without_download_explains_fix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["bird", "verify"]) == 2
    assert "querymind bird download" in capsys.readouterr().err


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "querymind" in capsys.readouterr().out


def test_eval_without_download_explains_fix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "--limit", "1"]) == 2
    assert "querymind bird download" in capsys.readouterr().err


def test_ask_without_demo_db_explains_fix(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    assert main(["ask", "How many orders?"]) == 2
    assert "querymind demo-db" in capsys.readouterr().err


def test_ask_prints_sql_and_results(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from langchain_core.language_models.fake_chat_models import FakeListChatModel

    from querymind import cli
    from querymind.llm import LLM
    from querymind.pipeline import BaselinePipeline

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    assert main(["demo-db", "--scale", "0.02"]) == 0
    fake = LLM(FakeListChatModel(responses=["```sql\nSELECT COUNT(*) AS n FROM campaigns\n```"]))
    monkeypatch.setattr(
        cli,
        "_build_system",
        lambda name, abstain=False: (BaselinePipeline(fake), cli.load_settings()),
    )
    capsys.readouterr()
    assert main(["ask", "How many campaigns?"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("SELECT COUNT(*) AS n FROM campaigns")
    assert "n\n--\n14" in out
