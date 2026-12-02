"""Request size limits, and the Host check that keeps other websites out when sign-in is off."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fakes import RecordingModel
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import Service, create_app, database_names
from querymind.config import load_settings
from querymind.llm import LLM
from querymind.security import MAX_BODY_BYTES
from querymind.store import AppStore
from querymind.verified import VerifiedStore


def make_app(tmp_path: Path, shop_db: Path, **environ: str) -> Any:
    settings = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path), **environ})
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    agent = AgentPipeline(
        LLM(RecordingModel(responses=["x"])), AgentConfig(use_retrieval=False, use_llm_critic=False)
    )
    service = Service(settings, agent, database_names([shop_db]), VerifiedStore(store), store)
    return create_app(service, allowed_hosts=settings.allowed_hosts)


def test_a_huge_body_is_refused_before_it_is_read(tmp_path: Path, shop_db: Path) -> None:
    client = TestClient(make_app(tmp_path, shop_db), base_url="http://localhost")
    chat = {"database": "shop", "turns": [{"question": "x" * (MAX_BODY_BYTES + 10)}]}
    response = client.put("/api/chats/c1", json=chat)
    assert response.status_code == 413 and response.json()["detail"] == "This request is too large."
    assert client.get("/api/chats").json() == []


def test_a_huge_body_without_a_declared_length_is_refused_as_it_arrives(
    tmp_path: Path, shop_db: Path
) -> None:
    client = TestClient(make_app(tmp_path, shop_db), base_url="http://localhost")

    def chunks() -> Iterator[bytes]:  # sent chunked, with no Content-Length
        yield b'{"database": "shop", "turns": [{"question": "'
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b"x" * 65536
        yield b'"}]}'

    response = client.put(
        "/api/chats/c1", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 413
    assert client.get("/api/chats").json() == []


def test_ordinary_requests_are_unaffected(tmp_path: Path, shop_db: Path) -> None:
    client = TestClient(make_app(tmp_path, shop_db), base_url="http://localhost")
    chat = {"database": "shop", "turns": [{"question": "How many customers?"}]}
    assert client.put("/api/chats/c1", json=chat).status_code == 204


@pytest.mark.parametrize("host", ["localhost", "127.0.0.1", "querymind.example.com"])
def test_without_sign_in_this_machines_names_are_answered(
    tmp_path: Path, shop_db: Path, host: str
) -> None:
    app = make_app(tmp_path, shop_db, QUERYMIND_PUBLIC_URL="https://querymind.example.com")
    assert TestClient(app, base_url=f"http://{host}:8000").get("/api/health").status_code == 200


def test_without_sign_in_other_websites_are_refused(tmp_path: Path, shop_db: Path) -> None:
    # DNS rebinding: another site points its own name at this machine to read the open API.
    client = TestClient(make_app(tmp_path, shop_db), base_url="http://attacker.example")
    response = client.get("/api/chats")
    assert response.status_code == 400 and "chats" not in response.text


def test_listed_hosts_are_answered_and_a_star_turns_the_check_off(
    tmp_path: Path, shop_db: Path
) -> None:
    lan = make_app(tmp_path / "lan", shop_db, QUERYMIND_ALLOWED_HOSTS="192.168.1.5, nas.local")
    assert TestClient(lan, base_url="http://192.168.1.5").get("/api/health").status_code == 200
    assert TestClient(lan, base_url="http://nas.local").get("/api/health").status_code == 200
    anywhere = make_app(tmp_path / "any", shop_db, QUERYMIND_ALLOWED_HOSTS="*")
    assert TestClient(anywhere, base_url="http://x.example").get("/api/health").status_code == 200


def test_with_sign_in_any_host_is_answered_unless_some_are_listed() -> None:
    hosted = {
        "QUERYMIND_AUTH": "on",
        "QUERYMIND_SESSION_SECRET": "s" * 40,
        "GOOGLE_CLIENT_ID": "id",
        "GOOGLE_CLIENT_SECRET": "secret",
    }
    assert load_settings(None, environ=hosted).allowed_hosts is None
    listed = load_settings(None, environ=hosted | {"QUERYMIND_ALLOWED_HOSTS": "qm.example"})
    assert listed.allowed_hosts == ("localhost", "127.0.0.1", "qm.example")
