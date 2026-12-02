import base64
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fakes import HashEmbedding, RecordingModel
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import Service, create_app, database_names
from querymind.config import load_settings
from querymind.connections import ConnectedDatabases
from querymind.live import LiveDatabase
from querymind.llm import LLM
from querymind.store import AppStore
from querymind.verified import VerifiedStore
from test_auth import ADA, ALAN, SECRET, signed_in_as
from test_connections import FakeLive
from test_live import live  # noqa: F401  (the fixture with a real test database)

SUM = "```sql\nSELECT SUM(amount) AS total FROM orders\n```"
# A valid Fernet key: 32 bytes, url-safe base64 (cryptography 51+ rejects non-canonical ones).
CREDENTIALS_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode()
FORM = {
    "engine": "mysql",
    "host": "db.example.com",
    "database": "shop",
    "username": "reader",
    "password": "pw-123",
}


def make(
    tmp_path: Path,
    shop_db: Path,
    *,
    auth_on: bool = False,
    factory: Any = FakeLive,
    address: str = "93.184.216.34",
    extra: dict[str, str] | None = None,
) -> TestClient:
    environ = {"QUERYMIND_DATA_DIR": str(tmp_path / "data"), "GOOGLE_API_KEY": "test"}
    if auth_on:
        environ |= {
            "QUERYMIND_AUTH": "on",
            "QUERYMIND_SESSION_SECRET": SECRET,
            "GOOGLE_CLIENT_ID": "google-id",
            "GOOGLE_CLIENT_SECRET": "google-secret",
            "QUERYMIND_CREDENTIALS_KEY": CREDENTIALS_KEY,
        }
    settings = load_settings(None, environ=environ | (extra or {}))
    embed = HashEmbedding()
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    verified = VerifiedStore(store, embed=lambda t: embed(t))
    agent = AgentPipeline(
        LLM(RecordingModel(responses=[SUM])),
        AgentConfig(use_retrieval=False, use_llm_critic=False),
        verified=verified,
    )
    connections = ConnectedDatabases(
        store,
        settings,
        settings.data_dir / "connections",
        factory=factory,
        resolve=lambda host, port: [address],
    )
    service = Service(
        settings, agent, database_names([shop_db]), verified, store, connections=connections
    )
    return TestClient(create_app(service))


def test_connect_list_edit_and_delete(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db)
    checked = client.post("/api/databases/connect/test", json=FORM)
    assert checked.status_code == 200 and checked.json()["tables"] == 3

    created = client.post("/api/databases/connect", json=FORM | {"name": "Shop"})
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["id"].startswith("cn-") and record["kind"] == "connected"
    assert (record["engine"], record["host"], record["tables"]) == ("MySQL", "db.example.com", 3)
    assert [d["id"] for d in client.get("/api/databases").json()] == ["shop", record["id"]]

    details = client.get(f"/api/databases/{record['id']}/connection").json()
    assert details == {
        "engine": "mysql",
        "host": "db.example.com",
        "port": 3306,
        "database": "shop",
        "username": "reader",
        "schema": "",
        "ssl": "require",
        "has_password": True,
    }
    assert "pw-123" not in client.get("/api/databases").text

    moved = client.put(
        f"/api/databases/{record['id']}/connection", json=FORM | {"password": "", "port": 3307}
    )
    assert moved.status_code == 200
    service = client.app.state.service
    assert service.connections.database("local", record["id"]).info.password == "pw-123"
    assert client.post(f"/api/databases/{record['id']}/refresh").status_code == 204

    # Testing changed details of a saved connection reuses the saved password when none is typed.
    FakeLive.built.clear()
    tested = client.post(
        f"/api/databases/{record['id']}/connection/test", json=FORM | {"password": ""}
    )
    assert tested.status_code == 200 and FakeLive.built[-1].info.password == "pw-123"

    renamed = client.patch(f"/api/databases/{record['id']}", json={"name": "Shop DB"})
    assert renamed.json()["name"] == "Shop DB"
    assert client.delete(f"/api/databases/{record['id']}").status_code == 204
    assert [d["id"] for d in client.get("/api/databases").json()] == ["shop"]
    assert client.get(f"/api/databases/{record['id']}/connection").status_code == 404


def test_bad_connections_are_reported(tmp_path: Path, shop_db: Path) -> None:
    client = make(
        tmp_path, shop_db, address="10.0.0.5", extra={"QUERYMIND_ALLOW_PRIVATE_DATABASES": "off"}
    )
    refused = client.post("/api/databases/connect", json=FORM)
    assert refused.status_code == 400 and "private or reserved" in refused.json()["detail"]
    assert (
        client.post("/api/databases/connect", json=FORM | {"engine": "oracle"}).status_code == 422
    )
    assert client.post("/api/databases/connect", json=FORM | {"port": 0}).status_code == 422

    limited = make(tmp_path / "limit", shop_db, extra={"QUERYMIND_MAX_DATABASES": "1"})
    assert limited.post("/api/databases/connect", json=FORM).status_code == 201
    assert limited.post("/api/databases/connect", json=FORM).status_code == 409


def test_hosted_connections_are_private_and_need_your_own_key(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make(tmp_path, shop_db, auth_on=True).app
    ada = signed_in_as(app, monkeypatch, ADA)
    alan = signed_in_as(app, monkeypatch, ALAN)
    record = ada.post("/api/databases/connect", json=FORM).json()
    assert [d["id"] for d in alan.get("/api/databases").json()] == ["shop"]
    for method, path in [
        ("get", f"/api/databases/{record['id']}/connection"),
        ("get", f"/api/databases/{record['id']}/notes"),
        ("post", f"/api/databases/{record['id']}/refresh"),
        ("delete", f"/api/databases/{record['id']}"),
    ]:
        assert getattr(alan, method)(path).status_code == 404, path
    asked = ada.post("/api/ask", json={"question": "Total?", "database": record["id"]})
    assert asked.status_code == 403 and "own API key" in asked.json()["detail"]

    ada_id = ada.get("/api/me").json()["user"]["id"]
    assert len(app.state.service.store.list_connections(ada_id)) == 1
    assert ada.delete("/api/account").status_code == 204
    assert app.state.service.store.list_connections(ada_id) == []


def test_asking_a_real_live_database_through_the_api(
    tmp_path: Path,
    shop_db: Path,
    live: LiveDatabase,  # noqa: F811
) -> None:
    client = make(tmp_path, shop_db, factory=LiveDatabase, address="127.0.0.1")
    info = live.info
    form = {
        "engine": info.dialect,
        "host": info.host,
        "port": info.port,
        "database": info.database,
        "username": info.username,
        "password": info.password,
        "schema": info.schema,
        "ssl": "disable",
        "name": "Shop",
    }
    created = client.post("/api/databases/connect", json=form)
    assert created.status_code == 201, created.text
    db = created.json()["id"]
    assert any("can change data" in w for w in created.json()["warnings"])

    schema = client.get(f"/api/schema/{db}").json()
    assert [t["name"] for t in schema["tables"]] == ["customers", "orders"]
    assert schema["rows_estimated"]
    answer = client.post("/api/ask", json={"question": "Total?", "database": db}).json()
    assert answer["status"] == "answered" and answer["rows"] == [[35]], answer

    exported = client.post("/api/export", json={"sql": "SELECT id FROM orders", "database": db})
    assert exported.status_code == 200 and exported.text.splitlines() == ["id", "1", "2", "3"]
    refused = client.post("/api/export", json={"sql": "DELETE FROM orders", "database": db})
    assert refused.status_code == 400

    notes = {"tables": {"orders": {"columns": {"amount": "In euros"}}}}
    assert client.put(f"/api/databases/{db}/notes", json=notes).status_code == 200
    schema = client.get(f"/api/schema/{db}").json()
    assert schema["tables"][1]["columns"][2]["note"] == "In euros"

    assert client.delete(f"/api/databases/{db}").status_code == 204
    assert client.post("/api/ask", json={"question": "Total?", "database": db}).status_code == 404


class OfflineLive(FakeLive):
    """A saved connection whose server is down."""

    def _down(self, *args: Any, **kwargs: Any) -> Any:
        from querymind.engines import DatabaseUnavailableError

        raise DatabaseUnavailableError(
            "Can't reach the MySQL database 'Shop' (db.example.com:3306)"
        )

    load_schema = signature = execute = table_rows = _down


def test_an_offline_connection_gets_a_clear_503_everywhere(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db, factory=OfflineLive)
    db = client.post("/api/databases/connect", json=FORM).json()["id"]
    for method, path, body in [
        ("post", "/api/ask", {"question": "How many orders?", "database": db}),
        ("get", f"/api/schema/{db}", None),
        ("post", "/api/export", {"sql": "SELECT 1", "database": db}),
    ]:
        response = getattr(client, method)(path, **({"json": body} if body else {}))
        assert response.status_code == 503, (path, response.text)
        detail = response.json()["detail"]
        assert "Can't reach the MySQL database" in detail and "language model" not in detail
