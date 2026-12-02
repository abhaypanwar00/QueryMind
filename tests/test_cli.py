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
        lambda name, abstain=False, mode="benchmark": (
            BaselinePipeline(fake),
            cli.load_settings(),
        ),
    )
    capsys.readouterr()
    assert main(["ask", "How many campaigns?"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("SQL\nSELECT COUNT(*) AS n FROM campaigns")
    assert "n\n--\n14" in out


@pytest.fixture
def fake_store(isolated: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verified queries stored with a deterministic embedding, so no model is downloaded."""
    from fakes import HashEmbedding
    from querymind import cli
    from querymind.verified import VerifiedStore

    embed = HashEmbedding()
    monkeypatch.setattr(
        cli,
        "_verified_store",
        lambda settings: VerifiedStore(
            settings.data_dir / "verified_queries.sqlite", embed=lambda t: embed(t)
        ),
    )


def test_verified_add_list_and_remove(
    isolated: Path, fake_store: None, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["demo-db", "--scale", "0.02"]) == 0
    assert main(["verified", "add", "How many campaigns?", "SELECT COUNT(*) FROM campaign"]) == 1
    assert "campaign does not exist" in capsys.readouterr().err
    assert main(["verified", "add", "How many campaigns?", "SELECT COUNT(*) FROM campaigns"]) == 0
    assert "#1" in capsys.readouterr().out
    assert main(["verified", "list"]) == 0
    assert "How many campaigns?" in capsys.readouterr().out
    assert main(["verified", "remove", "1"]) == 0
    assert main(["verified", "remove", "1"]) == 1


def test_ask_prints_clarifying_question_when_not_interactive(
    isolated: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from fakes import RecordingModel
    from querymind import cli
    from querymind.agent import AgentConfig, AgentPipeline
    from querymind.clarify import Triage
    from querymind.llm import LLM

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    assert main(["demo-db", "--scale", "0.02"]) == 0
    triage = Triage(decision="clarify", clarifying_question="Which year?", options=["2025", "2026"])
    model = RecordingModel(responses=["```sql\nSELECT COUNT(*) AS n FROM campaigns\n```"])
    agent = AgentPipeline(
        LLM(model),
        AgentConfig(use_retrieval=False, use_llm_critic=False, clarify=True),
        triager=lambda messages: triage if not model.seen else Triage(decision="answer"),
    )
    monkeypatch.setattr(cli, "_build_system", lambda *a, **k: (agent, cli.load_settings()))
    capsys.readouterr()

    assert main(["ask", "How many campaigns ran?"]) == 3
    out = capsys.readouterr().out
    assert "Which year?\n  1. 2025\n  2. 2026" in out
    assert '--clarify "<your choice>"' in out

    triage = Triage(decision="answer")
    assert main(["ask", "How many campaigns ran?", "--clarify", "2025"]) == 0
    assert "Clarifications from the user:\n- 2025" in model.seen[0][1].text


def test_evaluation_never_falls_back_to_another_model(monkeypatch: pytest.MonkeyPatch) -> None:
    """A fallback model would silently mix models within one benchmark run."""
    from querymind import cli

    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    monkeypatch.setenv("QUERYMIND_FALLBACK_MODEL", "google_genai:gemini-3.1-flash-lite")
    for mode in ("benchmark", "smoke"):
        system, _ = cli._build_system("baseline", mode=mode)
        assert system.llm.fallback is None, mode
    system, _ = cli._build_system("baseline", mode="ask")
    assert system.llm.fallback is not None  # interactive use keeps the fallback


def test_serve_without_demo_db_explains_fix(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["serve"]) == 2
    assert "querymind demo-db" in capsys.readouterr().err


def test_serve_trusts_the_proxy_only_when_asked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shop_db: Path
) -> None:
    import uvicorn

    calls: list[dict[str, object]] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: calls.append(options))
    monkeypatch.setenv("QUERYMIND_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("QUERYMIND_CACHE_DIR", "off")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    assert main(["serve", "--db", str(shop_db), "--port", "9000"]) == 0
    assert calls[-1]["port"] == 9000
    assert calls[-1]["forwarded_allow_ips"] is None  # uvicorn's default: only 127.0.0.1

    # Behind a hosting platform's HTTPS proxy, its X-Forwarded-* headers say the scheme and visitor.
    monkeypatch.setenv("QUERYMIND_TRUST_PROXY", "on")
    assert main(["serve", "--db", str(shop_db)]) == 0
    assert calls[-1]["proxy_headers"] is True and calls[-1]["forwarded_allow_ips"] == "*"


def test_serve_without_sign_in_answers_only_this_machines_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shop_db: Path
) -> None:
    import uvicorn
    from fastapi.testclient import TestClient

    apps: list[object] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: apps.append(app))
    monkeypatch.setenv("QUERYMIND_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("QUERYMIND_CACHE_DIR", "off")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")
    assert main(["serve", "--db", str(shop_db)]) == 0
    local = TestClient(apps[-1], base_url="http://127.0.0.1:8000")
    assert local.get("/api/health").status_code == 200
    rebinding = TestClient(apps[-1], base_url="http://attacker.example")
    assert rebinding.get("/api/health").status_code == 400


def test_trap_checks_are_scored_without_a_model(
    isolated: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["demo-db", "--scale", "0.2"]) == 0
    capsys.readouterr()
    assert main(["eval", "--suite", "traps", "--detector-only"]) == 0
    out = capsys.readouterr().out
    assert "Repeated rows caught         0/9      8/9" in out
    assert "False alarms on right SQL    0/21     0/21" in out
    assert "Rows left out, disclosed     0/8      8/8" in out
