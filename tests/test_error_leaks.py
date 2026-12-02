"""Error responses never carry server secrets or internal details (hosts, users, paths)."""

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from fakes import RecordingModel
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import Service, create_app, database_names
from querymind.config import load_settings
from querymind.llm import LLM
from querymind.store import AppStore
from querymind.verified import VerifiedStore

SITE_KEY = "AIzaSy-test-site-key-0123456789"  # synthetic; never a real key
APP_DB_ERROR = OperationalError(
    "SELECT 1",
    {},
    Exception(
        'connection to server at "ep-secret-host.internal.example" (10.1.2.3), port 5432 failed: '
        'FATAL: password authentication failed for user "neondb_owner"'
    ),
)


def make(tmp_path: Path, shop_db: Path, model: RecordingModel) -> TestClient:
    settings = load_settings(
        None, environ={"QUERYMIND_DATA_DIR": str(tmp_path), "GOOGLE_API_KEY": SITE_KEY}
    )
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    agent = AgentPipeline(LLM(model), AgentConfig(use_retrieval=False, use_llm_critic=False))
    service = Service(settings, agent, database_names([shop_db]), VerifiedStore(store), store)
    return TestClient(create_app(service))


def stream_events(response: Any) -> list[tuple[str, Any]]:
    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_an_app_database_failure_is_not_described_to_the_visitor(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = make(tmp_path, shop_db, RecordingModel(responses=["x"]))

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise APP_DB_ERROR

    monkeypatch.setattr(client.app.state.service.agent, "predict", broken)
    response = client.post("/api/ask", json={"question": "How many customers?"})
    assert response.status_code == 500
    for secret in ("ep-secret-host", "10.1.2.3", "neondb_owner", "OperationalError"):
        assert secret not in response.text
    assert "neondb_owner" in caplog.text  # the details are in the server's log instead

    streamed = client.post("/api/ask/stream", json={"question": "How many customers?"})
    (kind, error) = stream_events(streamed)[-1]
    assert kind == "error" and error["status"] == 500
    assert "ep-secret-host" not in streamed.text and "neondb_owner" not in streamed.text


def test_an_unexpected_error_in_the_stream_is_not_described(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make(tmp_path, shop_db, RecordingModel(responses=["x"]))

    def broken(*args: Any, **kwargs: Any) -> Any:
        raise FileNotFoundError("/srv/querymind/data/uploads/u-1/db-2.sqlite")

    monkeypatch.setattr(client.app.state.service.agent, "predict", broken)
    streamed = client.post("/api/ask/stream", json={"question": "How many customers?"})
    (kind, error) = stream_events(streamed)[-1]
    assert kind == "error" and error["status"] == 500
    assert "/srv/querymind" not in streamed.text and "FileNotFoundError" not in streamed.text


def test_the_sites_own_key_is_never_echoed_in_a_model_error(tmp_path: Path, shop_db: Path) -> None:
    class Leaky(RecordingModel):
        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError(f"API key not valid: {SITE_KEY}")

    client = make(tmp_path, shop_db, Leaky(responses=["x"]))
    response = client.post("/api/ask", json={"question": "How many customers?"})
    assert response.status_code == 502
    assert SITE_KEY not in response.text
    assert "RuntimeError: API key not valid" in response.json()["detail"]  # still says why
