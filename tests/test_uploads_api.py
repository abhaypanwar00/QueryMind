import io
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from fakes import HashEmbedding, RecordingModel
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import Service, create_app, database_names
from querymind.config import load_settings
from querymind.llm import LLM
from querymind.store import AppStore
from querymind.verified import VerifiedStore
from test_auth import ADA, ALAN, SECRET, signed_in_as

SUM = "```sql\nSELECT SUM(amount) AS total FROM sales\n```"
CSV = b"region,amount\nNorth,10\nSouth,5\n"


def make(
    tmp_path: Path, shop_db: Path, *, auth_on: bool = False, extra: dict[str, str] | None = None
) -> TestClient:
    environ = {"QUERYMIND_DATA_DIR": str(tmp_path / "data"), "GOOGLE_API_KEY": "test"}
    if auth_on:
        environ |= {
            "QUERYMIND_AUTH": "on",
            "QUERYMIND_SESSION_SECRET": SECRET,
            "GOOGLE_CLIENT_ID": "google-id",
            "GOOGLE_CLIENT_SECRET": "google-secret",
        }
    settings = load_settings(None, environ=environ | (extra or {}))
    embed = HashEmbedding()
    store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
    verified = VerifiedStore(store, embed=lambda t: embed(t))
    model = RecordingModel(responses=[SUM])
    agent = AgentPipeline(
        LLM(model), AgentConfig(use_retrieval=False, use_llm_critic=False), verified=verified
    )
    service = Service(settings, agent, database_names([shop_db]), verified, store)
    return TestClient(create_app(service))


def upload(client: TestClient, name: str = "Sales", files: Any = None) -> Any:
    if files is None:
        files = [("files", ("sales.csv", CSV, "text/csv"))]
    return client.post("/api/databases", data={"name": name}, files=files)


def test_upload_ask_rename_and_delete(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db)
    created = upload(client)
    assert created.status_code == 201, created.text
    record = created.json()
    assert record["id"].startswith("db-") and record["name"] == "Sales"
    assert record["kind"] == "uploaded" and record["tables"] == 1
    assert [d["id"] for d in client.get("/api/databases").json()] == ["shop", record["id"]]

    schema = client.get(f"/api/schema/{record['id']}").json()
    assert [t["name"] for t in schema["tables"]] == ["sales"]
    answer = client.post("/api/ask", json={"question": "Total?", "database": record["id"]}).json()
    assert answer["status"] == "answered" and answer["rows"] == [[15]], answer
    assert answer["database"] == record["id"]

    saved = client.post(
        "/api/feedback",
        json={
            "question": "Total?",
            "sql": "SELECT SUM(amount) FROM sales",
            "rating": "up",
            "database": record["id"],
        },
    )
    assert saved.status_code == 200
    assert [q["database"] for q in client.get("/api/verified").json()] == [record["id"]]

    renamed = client.patch(f"/api/databases/{record['id']}", json={"name": "Sales 2025"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Sales 2025"

    glossary = [
        {"term": "big sales", "definition": "Over 100."},
        {"term": "small sales", "definition": "Up to 100."},
        {"term": "sales size", "definition": "Either.", "options": ["big sales", "small sales"]},
    ]
    notes = {"description": "", "today": None, "examples": [], "tables": {}, "glossary": glossary}
    assert client.put(f"/api/databases/{record['id']}/notes", json=notes).status_code == 200
    body = {"database": record["id"], "term": "sales size", "choice": "big sales"}
    assert client.post("/api/choices", json=body).status_code == 201
    [choice] = client.get("/api/choices").json()
    assert (choice["database_name"], choice["applies"]) == ("Sales 2025", True)

    chat = {"database": record["id"], "title": "Total?", "turns": []}
    assert client.put("/api/chats/c1", json=chat).status_code == 204
    assert client.put("/api/chats/c2", json={**chat, "database": "shop"}).status_code == 204
    assert client.delete(f"/api/databases/{record['id']}").status_code == 204
    assert [c["id"] for c in client.get("/api/chats").json()] == ["c2"]  # its chats went too
    assert [d["id"] for d in client.get("/api/databases").json()] == ["shop"]
    assert client.get("/api/verified").json() == []  # its verified queries went with it
    assert client.get("/api/choices").json() == []  # and its saved choices
    gone = client.post("/api/ask", json={"question": "Total?", "database": record["id"]})
    assert gone.status_code == 404
    assert client.delete(f"/api/databases/{record['id']}").status_code == 404
    assert client.delete("/api/databases/shop").status_code == 404  # shared ones stay


def test_an_excel_workbook_can_be_asked_about(tmp_path: Path, shop_db: Path) -> None:
    book = Workbook()
    book.active.title = "Sales"
    for row in (["region", "amount"], ["North", 10], ["South", 5]):
        book.active.append(row)
    book.create_sheet("Empty")
    buffer = io.BytesIO()
    book.save(buffer)
    client = make(tmp_path, shop_db)
    xlsx = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    created = upload(client, files=[("files", ("shop.xlsx", buffer.getvalue(), xlsx))])
    assert created.status_code == 201, created.text
    record = created.json()
    assert (record["source"], record["tables"]) == ("excel", 1)  # the empty sheet is skipped
    answer = client.post("/api/ask", json={"question": "Total?", "database": record["id"]}).json()
    assert answer["status"] == "answered" and answer["rows"] == [[15]], answer


def test_bad_and_oversized_uploads_are_refused(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db, extra={"QUERYMIND_MAX_UPLOAD_MB": "1"})
    wrong = upload(client, files=[("files", ("notes.txt", b"hello", "text/plain"))])
    assert wrong.status_code == 400 and "Unsupported file type" in wrong.json()["detail"]
    assert upload(client, files=[]).status_code == 400
    big = b"region,amount\n" + b"North,10\n" * 150_000
    too_big = upload(client, files=[("files", ("big.csv", big, "text/csv"))])
    assert too_big.status_code == 413 and "1 MB" in too_big.json()["detail"]
    assert client.get("/api/databases").json()[1:] == []


def test_database_count_limit(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db, extra={"QUERYMIND_MAX_DATABASES": "1"})
    limits = client.get("/api/health").json()["uploads"]
    assert limits == {"max_upload_mb": 50, "max_databases": 1, "max_storage_mb": 200}
    assert upload(client).status_code == 201
    second = upload(client)
    assert second.status_code == 409 and "at most 1" in second.json()["detail"]


def test_uploads_are_private_and_need_your_own_key(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make(tmp_path, shop_db, auth_on=True).app
    ada = signed_in_as(app, monkeypatch, ADA)
    alan = signed_in_as(app, monkeypatch, ALAN)
    record = upload(ada).json()

    assert [d["id"] for d in alan.get("/api/databases").json()] == ["shop"]
    assert alan.get(f"/api/schema/{record['id']}").status_code == 404
    assert (
        alan.post("/api/ask", json={"question": "q", "database": record["id"]}).status_code == 404
    )
    assert alan.patch(f"/api/databases/{record['id']}", json={"name": "x"}).status_code == 404
    assert alan.delete(f"/api/databases/{record['id']}").status_code == 404

    demo = ada.post("/api/ask", json={"question": "Total?", "database": record["id"]})
    assert demo.status_code == 403 and "own API key" in demo.json()["detail"]
    streamed = ada.post("/api/ask/stream", json={"question": "Total?", "database": record["id"]})
    assert streamed.status_code == 403  # refused before any streaming starts
    assert ada.post(f"/api/databases/{record['id']}/notes/draft").status_code == 403

    app.state.service.user_models.get = lambda spec, key: LLM(RecordingModel(responses=[SUM]))
    headers = {"X-QueryMind-Key": "k", "X-QueryMind-Model": "openai:m"}
    own = ada.post(
        "/api/ask", json={"question": "Total?", "database": record["id"]}, headers=headers
    )
    assert own.status_code == 200 and own.json()["rows"] == [[15]]

    assert ada.delete("/api/account").status_code == 204
    service = app.state.service
    assert not any(p.is_file() for p in service.uploads.work_dir.rglob("*.sqlite"))


NOTES = {
    "description": "Sales by region",
    "examples": ["Total sales?"],
    "tables": {"sales": {"description": "One row per region", "columns": {"amount": "In euros"}}},
    "glossary": [{"term": "turnover", "definition": "Total amount", "sql": "SUM(amount)"}],
}


def test_notes_are_saved_checked_and_used(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db)
    db = upload(client).json()["id"]
    assert client.get(f"/api/databases/{db}/notes").json()["tables"] == {}

    saved = client.put(f"/api/databases/{db}/notes", json=NOTES)
    assert saved.status_code == 200, saved.text
    assert saved.json()["glossary"][0]["sql"] == "SUM(amount)"
    assert client.get(f"/api/databases/{db}/notes").json() == saved.json()

    listed = client.get("/api/databases").json()[1]
    assert (listed["description"], listed["examples"]) == ("Sales by region", ["Total sales?"])
    schema = client.get(f"/api/schema/{db}").json()
    assert schema["private"] and schema["tables"][0]["columns"][1]["note"] == "In euros"
    assert schema["glossary"][0]["term"] == "turnover"

    # The notes reach the model's prompt.
    service = client.app.state.service
    model = service.agent.llm.primary
    client.post("/api/ask", json={"question": "What is the turnover?", "database": db})
    prompt = model.seen[-1][-1].text
    assert "In euros" in prompt and "turnover: Total amount" in prompt

    unknown = {"tables": {"ghosts": {"description": "x"}}}
    assert client.put(f"/api/databases/{db}/notes", json=unknown).status_code == 400
    column = {"tables": {"sales": {"columns": {"nope": "x"}}}}
    assert "no column" in client.put(f"/api/databases/{db}/notes", json=column).json()["detail"]
    option = {"glossary": [{"term": "revenue", "definition": "d", "options": ["net"]}]}
    assert "not a term" in client.put(f"/api/databases/{db}/notes", json=option).json()["detail"]
    bad_date = {"today": "soon"}
    assert client.put(f"/api/databases/{db}/notes", json=bad_date).status_code == 400
    assert client.put("/api/databases/shop/notes", json=NOTES).status_code == 404

    assert client.put(f"/api/databases/{db}/notes", json={}).json()["description"] == ""
    assert client.get("/api/databases").json()[1]["description"] == ""


def test_draft_notes_uses_the_model_and_saves_nothing(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make(tmp_path, shop_db)
    db = upload(client).json()["id"]
    seen = []

    def fake_draft(llm: Any, schema: Any, statuses: Any) -> dict[str, Any]:
        seen.append([t.name for t in schema.tables])
        return {**NOTES, "today": None, "glossary": []}

    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", fake_draft)
    draft = client.post(f"/api/databases/{db}/notes/draft")
    assert draft.status_code == 200 and draft.json()["description"] == "Sales by region"
    assert seen == [["sales"]]
    assert client.get(f"/api/databases/{db}/notes").json()["description"] == ""

    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", lambda *_: None)
    assert client.post(f"/api/databases/{db}/notes/draft").status_code == 502


def test_describe_writes_the_notes_and_keeps_what_someone_wrote(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make(tmp_path, shop_db)
    db = upload(client).json()["id"]
    written = {"glossary": [{"term": "turnover", "definition": "Mine", "sql": "SUM(amount)"}]}
    assert client.put(f"/api/databases/{db}/notes", json=written).status_code == 200

    drafted = {
        "description": "Sales by region",
        "today": None,
        "examples": ["Total sales by region?"],
        "tables": {"sales": {"description": "One row per region", "columns": {"amount": "In €"}}},
        "glossary": [
            {"term": "Turnover", "definition": "Theirs", "aliases": [], "sql": "", "options": []},
            {
                "term": "top region",
                "definition": "Most sales",
                "aliases": [],
                "sql": "",
                "options": [],
            },
        ],
    }
    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", lambda *_: drafted)
    described = client.post(f"/api/databases/{db}/describe")
    assert described.status_code == 200, described.text
    body = described.json()
    assert body["generated"] == "model" and body["description"] == "Sales by region"
    assert [(g["term"], g["definition"]) for g in body["glossary"]] == [
        ("turnover", "Mine"),  # someone wrote this one: it stays
        ("top region", "Most sales"),
    ]
    saved = client.get(f"/api/databases/{db}/notes").json()
    assert saved["examples"] == ["Total sales by region?"]
    assert saved["tables"]["sales"]["columns"] == {"amount": "In €"}
    listed = next(d for d in client.get("/api/databases").json() if d["id"] == db)
    assert listed["description"] == "Sales by region"
    assert listed["examples"] == ["Total sales by region?"]


def test_describe_falls_back_to_plain_notes_without_the_model(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make(tmp_path, shop_db)
    db = upload(client).json()["id"]

    def failing(llm: Any, schema: Any, statuses: Any) -> None:
        raise RuntimeError("429 quota")

    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", failing)
    body = client.post(f"/api/databases/{db}/describe").json()
    assert body["generated"] == "basic"
    assert body["description"] == "1 table: sales."
    assert body["examples"] == ["How many sales are there?"]
    assert client.post("/api/databases/shop/describe").status_code == 404


def test_describe_uses_the_site_key_but_only_for_your_own_databases(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = make(tmp_path, shop_db, auth_on=True).app
    ada = signed_in_as(app, monkeypatch, ADA)
    alan = signed_in_as(app, monkeypatch, ALAN)
    db = upload(ada).json()["id"]
    monkeypatch.setattr(
        "querymind.api.routes.databases.draft_notes", lambda *_: {**NOTES, "today": None}
    )
    described = ada.post(f"/api/databases/{db}/describe")  # no own key: the site's model
    assert described.status_code == 200 and described.json()["generated"] == "model"
    assert alan.post(f"/api/databases/{db}/describe").status_code == 404


def test_an_unnamed_upload_is_named_from_its_files_then_by_the_model(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make(tmp_path, shop_db)
    files = [
        ("files", ("hospital_patients.csv", CSV, "text/csv")),
        ("files", ("hospital_doctors.csv", CSV, "text/csv")),
    ]
    record = upload(client, name="", files=files).json()
    assert record["name"] == "Hospital"

    def listed() -> str:
        return next(d for d in client.get("/api/databases").json() if d["id"] == record["id"])[
            "name"
        ]

    monkeypatch.setattr(
        "querymind.api.routes.databases.draft_notes",
        lambda *_: {**NOTES, "today": None, "tables": {}, "name": "Hospital records"},
    )
    # Only when asked: a name someone typed is never replaced.
    assert client.post(f"/api/databases/{record['id']}/describe").status_code == 200
    assert listed() == "Hospital"
    described = client.post(f"/api/databases/{record['id']}/describe", json={"rename": True})
    assert described.status_code == 200, described.text
    assert listed() == "Hospital records"

    # Without the model the name from the files stays.
    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", lambda *_: None)
    other = upload(client, name="", files=[("files", ("sales.csv", CSV, "text/csv"))]).json()
    client.post(f"/api/databases/{other['id']}/describe", json={"rename": True})
    assert (
        next(d for d in client.get("/api/databases").json() if d["id"] == other["id"])["name"]
        == "Sales"
    )


def test_describe_notes_which_status_rows_did_not_go_through(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from querymind.nonevents import NonEventColumn

    client = make(tmp_path, shop_db)
    db = upload(client).json()["id"]
    status = NonEventColumn("sales", "region", ("Cancelled",), ("North",))
    monkeypatch.setattr(
        "querymind.api.routes.databases.find_non_event_columns", lambda database, schema: [status]
    )
    seen = []

    def fake_draft(llm: Any, schema: Any, statuses: Any) -> dict[str, Any]:
        seen.append(statuses)
        return {**NOTES, "today": None, "glossary": []}

    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", fake_draft)
    body = client.post(f"/api/databases/{db}/describe").json()
    assert seen == [[status]]
    assert status.note() in body["tables"]["sales"]["columns"]["region"]
    drafted = client.post(f"/api/databases/{db}/notes/draft").json()
    assert status.note() in drafted["tables"]["sales"]["columns"]["region"]

    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", lambda *args: None)
    plain = client.post(f"/api/databases/{db}/describe").json()
    assert plain["generated"] == "basic"
    assert status.note() in plain["tables"]["sales"]["columns"]["region"]


def test_describe_dates_relative_questions_to_the_end_of_old_data(
    tmp_path: Path, shop_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = make(tmp_path, shop_db)
    dated = b"day,amount\n2025-11-02,10\n2025-12-31,5\n"
    db = upload(client, files=[("files", ("sales.csv", dated, "text/csv"))]).json()["id"]
    monkeypatch.setattr("querymind.api.routes.databases.draft_notes", lambda *_: None)

    assert client.post(f"/api/databases/{db}/describe").json()["today"] == "2025-12-31"

    mine = {**client.get(f"/api/databases/{db}/notes").json(), "today": "2025-11-30"}
    assert client.put(f"/api/databases/{db}/notes", json=mine).status_code == 200
    assert client.post(f"/api/databases/{db}/describe").json()["today"] == "2025-11-30"
    assert client.get(f"/api/schema/{db}").json()["today"] == "2025-11-30"


def test_a_databases_currency_reaches_its_schema_and_answers(tmp_path: Path, shop_db: Path) -> None:
    client = make(tmp_path, shop_db)
    db = upload(client).json()["id"]
    bad = client.put(f"/api/databases/{db}/notes", json={"currency": "rupees"})
    assert bad.status_code == 422
    assert client.put(f"/api/databases/{db}/notes", json={"currency": "INR"}).status_code == 200
    assert client.get(f"/api/schema/{db}").json()["currency"] == "INR"
    body = client.post("/api/ask", json={"question": "Total sales?", "database": db}).json()
    assert body["status"] == "answered" and body["currency"] == "INR"
