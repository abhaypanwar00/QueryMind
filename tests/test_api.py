from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fakes import HashEmbedding, RecordingModel
from querymind.agent import AgentConfig, AgentPipeline
from querymind.api import Service, create_app, database_names
from querymind.clarify import Triage
from querymind.config import ConfigError, load_settings
from querymind.critic import Review
from querymind.explain import ExplanationModel
from querymind.llm import LLM
from querymind.store import AppStore
from querymind.verified import VerifiedStore

COUNT = "```sql\nSELECT COUNT(*) AS customers FROM customers\n```"


class Scripted:
    """Replays structured answers; the last one repeats."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)

    def __call__(self, messages: Any) -> Any:
        answer = self.answers[0]
        if len(self.answers) > 1:
            self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def as_scripted(answer: Any, default: Any) -> Scripted:
    return (
        answer if isinstance(answer, Scripted) else Scripted(default if answer is None else answer)
    )


@pytest.fixture
def make_client(tmp_path: Path, shop_db: Path):
    def make(
        replies: list[str], triage: Any = None, review: Any = None
    ) -> tuple[TestClient, RecordingModel]:
        model = RecordingModel(responses=replies or ["unused"])
        embed = HashEmbedding()
        store = AppStore(f"sqlite:///{tmp_path / 'app.sqlite'}")
        verified = VerifiedStore(store, embed=lambda t: embed(t))
        agent = AgentPipeline(
            LLM(model),
            AgentConfig(use_retrieval=False, clarify=True, explain=True, receipt=True),
            reviewer=as_scripted(review, Review(ok=True)),
            triager=as_scripted(triage, Triage(decision="answer")),
            explainer=Scripted(
                ExplanationModel(summary="There are 3 customers.", steps=["Count."])
            ),
            verified=verified,
        )
        settings = load_settings(None, environ={"QUERYMIND_DATA_DIR": str(tmp_path)})
        service = Service(settings, agent, database_names([shop_db]), verified, store)
        return TestClient(create_app(service)), model

    return make


def test_health_and_databases(make_client: Any) -> None:
    client, _ = make_client([])
    health = client.get("/api/health").json()
    assert health["status"] == "ok" and health["databases"] == ["shop"]
    assert client.get("/api/databases").json() == [
        {
            "id": "shop",
            "name": "shop",
            "kind": "shared",
            "description": "",
            "tables": 2,
            "examples": [],
        }
    ]


def test_schema_lists_tables_rows_columns_and_keys(make_client: Any) -> None:
    client, _ = make_client([])
    schema = client.get("/api/schema/shop").json()
    customers, lines = schema["tables"]
    assert (customers["name"], customers["rows"]) == ("customers", 3)
    assert not schema["rows_estimated"]  # SQLite rows are counted exactly
    assert customers["columns"][0] == {
        "name": "id",
        "type": "INTEGER",
        "primary_key": True,
        "not_null": False,
        "unique": True,
        "note": "",
    }
    assert lines["foreign_keys"] == [
        {"column": "customer_id", "ref_table": "customers", "ref_column": "id"}
    ]
    assert client.get("/api/schema/nope").status_code == 404


def test_ask_returns_rows_chart_and_explanation(make_client: Any) -> None:
    client, _ = make_client([COUNT])
    body = client.post("/api/ask", json={"question": "How many customers?"}).json()
    assert body["status"] == "answered" and body["database"] == "shop"
    assert body["sql"] == "SELECT COUNT(*) AS customers FROM customers"
    assert (body["columns"], body["rows"], body["row_count"]) == (["customers"], [[3]], 1)
    assert body["chart"] == {"type": "metric", "x": None, "y": ["customers"], "options": ["metric"]}
    assert body["explanation"]["summary"] == "There are 3 customers."
    assert body["checks_passed"] and not body["verified"]
    receipt = body["receipt"]
    assert receipt["complete"] and receipt["lines"][0] == {
        "kind": "tables",
        "text": "customers",
        "detail": None,
        "source": None,
        "status": None,
        "count": None,
        "choice_id": None,
    }
    assert {"kind": "measure", "text": "COUNT(*)"}.items() <= receipt["lines"][1].items()


def test_ask_clarify_then_answer(make_client: Any) -> None:
    ask = Triage(decision="clarify", clarifying_question="Which city?", options=["Leeds", "Bath"])
    client, model = make_client([COUNT], triage=Scripted(ask, Triage(decision="answer")))
    first = client.post("/api/ask", json={"question": "How many live there?"}).json()
    assert first["status"] == "clarify" and first["sql"] is None and first["receipt"] is None
    assert first["clarification"] == {
        "question": "Which city?",
        "options": [{"label": "Leeds", "description": ""}, {"label": "Bath", "description": ""}],
        "term": None,  # the model's own question: nothing to remember
    }
    second = client.post(
        "/api/ask", json={"question": "How many live there?", "clarifications": ["Leeds"]}
    ).json()
    assert second["status"] == "answered" and second["clarifications"] == ["Leeds"]
    assert "Clarifications from the user:\n- Leeds" in model.seen[0][1].text


def test_requests_to_change_data_are_declined_without_the_model(make_client: Any) -> None:
    client, model = make_client([COUNT])  # the triage would say "answer"
    body = client.post("/api/ask", json={"question": "Delete all the customers"}).json()
    assert body["status"] == "declined" and "only reads data" in body["message"]
    assert body["sql"] is None and model.seen == []


def test_ask_declines_questions_the_data_cannot_answer(make_client: Any) -> None:
    client, _ = make_client([], triage=Triage(decision="unanswerable", reason="No salary data."))
    body = client.post("/api/ask", json={"question": "Average salary?"}).json()
    assert (body["status"], body["message"], body["sql"]) == ("declined", "No salary data.", None)


def test_ask_flags_best_effort_answers(make_client: Any) -> None:
    review = Review(ok=False, issues=["Count only Leeds."])
    client, _ = make_client([COUNT] * 3, review=review)
    body = client.post("/api/ask", json={"question": "How many in Leeds?"}).json()
    assert body["status"] == "answered" and not body["checks_passed"]
    assert body["check_notes"] == "Count only Leeds." and body["attempts"] == 3


def test_ask_validates_input(make_client: Any) -> None:
    client, _ = make_client([])
    assert client.post("/api/ask", json={"question": ""}).status_code == 422
    assert client.post("/api/ask", json={"question": "x", "database": "nope"}).status_code == 404


def test_model_errors_map_to_clear_statuses(make_client: Any) -> None:
    client, _ = make_client([], triage=RuntimeError("429 RESOURCE_EXHAUSTED"))
    response = client.post("/api/ask", json={"question": "How many customers?"})
    assert response.status_code == 429 and "add your own API key" in response.json()["detail"]

    class Unreachable(RecordingModel):
        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError("connection reset")

    client, _ = make_client([])
    client.app.state.service.agent.llm = LLM(Unreachable(responses=["unused"]))
    response = client.post("/api/ask", json={"question": "How many customers?"})
    assert response.status_code == 502  # writing the SQL itself cannot fall back

    client, _ = make_client([], triage=ConfigError("GOOGLE_API_KEY is not set."))
    response = client.post("/api/ask", json={"question": "q"})
    assert response.status_code == 503 and "GOOGLE_API_KEY" in response.json()["detail"]


def test_thumbs_up_saves_a_verified_query_that_is_then_reused(make_client: Any) -> None:
    client, model = make_client([])
    sql = "SELECT COUNT(*) AS customers FROM customers"
    saved = client.post(
        "/api/feedback", json={"question": "How many customers?", "sql": sql, "rating": "up"}
    ).json()
    assert saved["saved"] and saved["verified_id"] == 1

    body = client.post("/api/ask", json={"question": "how many customers"}).json()
    assert body["verified"] and body["rows"] == [[3]] and model.seen == []

    listed = client.get("/api/verified").json()
    assert [(q["id"], q["database"], q["sql"]) for q in listed] == [(1, "shop", sql)]
    assert client.delete("/api/verified/1").status_code == 204
    assert client.delete("/api/verified/1").status_code == 404


def test_thumbs_up_rejects_broken_sql_and_thumbs_down_is_logged(make_client: Any) -> None:
    client, _ = make_client([])
    bad = {"question": "q", "sql": "SELECT town FROM customers", "rating": "up"}
    response = client.post("/api/feedback", json=bad)
    assert response.status_code == 400 and "town" in response.json()["detail"]
    down = {"question": "q", "sql": "SELECT 1", "rating": "down", "comment": "wrong"}
    assert client.post("/api/feedback", json=down).json() == {"saved": True, "verified_id": None}


def test_database_names_must_be_unique_and_exist(tmp_path: Path, shop_db: Path) -> None:
    other = tmp_path / "copy"
    other.mkdir()
    (other / "shop.sqlite").write_bytes(shop_db.read_bytes())
    with pytest.raises(ConfigError, match="Two databases"):
        database_names([shop_db, other / "shop.sqlite"])
    with pytest.raises(ConfigError, match="not found"):
        database_names([tmp_path / "missing.sqlite"])


def test_built_ui_is_served_next_to_the_api(make_client: Any, tmp_path: Path) -> None:
    from querymind.api import create_app

    ui = tmp_path / "dist"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html><title>QueryMind</title>")
    (ui / "assets" / "app.js").write_text("console.log('ok')")
    client, _ = make_client([])
    service = client.app.state.service
    with_ui = TestClient(create_app(service, ui_dir=ui))
    assert "QueryMind" in with_ui.get("/").text
    assert with_ui.get("/assets/app.js").status_code == 200
    assert with_ui.get("/api/health").json()["status"] == "ok"
    assert client.get("/").status_code == 404  # no UI configured


def test_the_web_app_is_compressed_and_cached_by_browsers(make_client: Any, tmp_path: Path) -> None:
    from querymind.api import create_app

    ui = tmp_path / "dist"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text("<!doctype html><title>QueryMind</title>")
    (ui / "assets" / "index-3f9a.js").write_text("console.log('a fairly long line');\n" * 200)
    client, _ = make_client([])
    with_ui = TestClient(create_app(client.app.state.service, ui_dir=ui))

    script = with_ui.get("/assets/index-3f9a.js", headers={"Accept-Encoding": "gzip"})
    assert script.headers["content-encoding"] == "gzip"
    # File names carry a hash of their content, so browsers may keep them for good.
    assert script.headers["cache-control"] == "public, max-age=31536000, immutable"
    # The page itself is checked each visit, so a new release shows up at once.
    for path in ("/", "/index.html", "/shared/tok123"):
        assert with_ui.get(path).headers["cache-control"] == "no-cache"
    # API responses (answers stream) are left as they were.
    health = with_ui.get("/api/health", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in health.headers


def test_responses_carry_security_headers(make_client: Any, tmp_path: Path) -> None:
    import base64
    import hashlib

    from querymind.api import create_app

    theme = "document.documentElement.classList.add('dark')"
    ui = tmp_path / "dist"
    ui.mkdir()
    (ui / "index.html").write_text(
        f"<!doctype html><title>QueryMind</title><script>{theme}</script>"
    )
    client, _ = make_client([])
    with_ui = TestClient(create_app(client.app.state.service, ui_dir=ui))
    page = with_ui.get("/")
    policy = page.headers["content-security-policy"]
    digest = base64.b64encode(hashlib.sha256(theme.encode()).digest()).decode()
    assert f"script-src 'self' 'sha256-{digest}'" in policy  # only the page's own inline script
    assert "frame-ancestors 'none'" in policy and "object-src 'none'" in policy
    assert page.headers["x-content-type-options"] == "nosniff"
    assert page.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "strict-transport-security" not in page.headers  # plain http when self-hosting
    assert with_ui.get("/api/health").headers["x-content-type-options"] == "nosniff"
    # The API docs page loads its scripts from a CDN, so it keeps working without the policy.
    assert "content-security-policy" not in with_ui.get("/docs").headers


def test_https_sites_ask_browsers_to_stay_on_https(make_client: Any, tmp_path: Path) -> None:
    from querymind.api import create_app

    client, _ = make_client([])
    service = client.app.state.service
    service.settings = replace(service.settings, public_url="https://querymind.example")
    hsts = TestClient(create_app(service)).get("/api/health").headers
    assert hsts["strict-transport-security"] == "max-age=31536000"


def read_events(response: Any) -> list[tuple[str, Any]]:
    import json

    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_streamed_ask_sends_steps_then_the_answer(make_client: Any) -> None:
    client, _ = make_client([COUNT])
    response = client.post("/api/ask/stream", json={"question": "How many customers?"})
    assert response.headers["content-type"].startswith("text/event-stream")
    events = read_events(response)
    kinds = [kind if kind != "step" else data["step"] for kind, data in events]
    assert kinds[:3] == ["retrieve", "triage", "generate"]
    # The answer is sent as soon as the query passes; its explanation follows.
    assert kinds[-3:] == ["result", "explain", "explanation"]
    answer, explanation = events[-3][1], events[-1][1]
    assert answer["status"] == "answered" and answer["rows"] == [[3]]
    assert answer["explanation"] is None and answer["explanation_pending"]
    assert explanation["summary"] == "There are 3 customers."
    plain = client.post("/api/ask", json={"question": "How many customers?"}).json()
    assert plain["explanation"]["summary"] == "There are 3 customers."  # unchanged
    assert not plain["explanation_pending"]


def test_the_first_question_of_a_chat_gets_a_short_title(
    make_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from querymind.api.routes import questions

    seen: list[str] = []

    def fake_title(model: Any, question: str) -> str:
        seen.append(question)
        return "Customer count"

    monkeypatch.setattr(questions, "generate_title", fake_title)
    client, _ = make_client([COUNT, COUNT])
    events = read_events(
        client.post("/api/ask/stream", json={"question": "How many customers?", "title": True})
    )
    assert events[-1] == ("title", {"title": "Customer count"})  # after the explanation
    assert seen == ["How many customers?"]
    # Later questions in a chat ask for no title.
    later = read_events(client.post("/api/ask/stream", json={"question": "How many customers?"}))
    assert all(kind != "title" for kind, _ in later) and len(seen) == 1


def test_streamed_ask_reports_errors_as_events(make_client: Any) -> None:
    client, _ = make_client([], triage=RuntimeError("429 RESOURCE_EXHAUSTED"))
    events = read_events(client.post("/api/ask/stream", json={"question": "q"}))
    kind, error = events[-1]
    assert kind == "error" and error["status"] == 429
    assert (
        client.post("/api/ask/stream", json={"question": "q", "database": "x"}).status_code == 404
    )


def test_export_returns_the_full_result_as_csv(make_client: Any) -> None:
    client, _ = make_client([])
    sql = "SELECT name, city FROM customers ORDER BY id"
    response = client.post("/api/export", json={"sql": sql})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert 'filename="shop-result.csv"' in response.headers["content-disposition"]
    assert response.text.splitlines() == ["name,city", "Ada,Leeds", "Grace,", "Alan,Bath"]


def test_export_offers_excel_json_and_sqlite(make_client: Any) -> None:
    import io
    import json

    from openpyxl import load_workbook

    client, _ = make_client([])
    sql = "SELECT name, city FROM customers ORDER BY id"
    body = {"sql": sql, "format": "xlsx", "title": "Who are our customers?"}
    response = client.post("/api/export", json=body)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert 'filename="who-are-our-customers.xlsx"' in response.headers["content-disposition"]
    sheet = load_workbook(io.BytesIO(response.content)).active
    assert [c.value for c in next(sheet.iter_rows())] == ["name", "city"]
    data = client.post("/api/export", json={"sql": sql, "format": "json"}).content
    assert json.loads(data)[0] == {"name": "Ada", "city": "Leeds"}
    assert client.post("/api/export", json={"sql": sql, "format": "pdf"}).status_code == 422


def test_export_refuses_anything_but_a_valid_select(make_client: Any) -> None:
    client, _ = make_client([])
    for sql in ("DELETE FROM customers", "SELECT town FROM customers"):
        response = client.post("/api/export", json={"sql": sql})
        assert response.status_code == 400, sql
    assert client.get("/api/schema/shop").json()["tables"][0]["rows"] == 3


def test_follow_up_uses_history_and_reports_the_interpretation(make_client: Any) -> None:
    from querymind.conversation import Rewrite

    client, model = make_client([COUNT])
    agent = client.app.state.service.agent
    agent._rewriter = Scripted(
        Rewrite(question="How many customers live in Leeds?", depends_on_history=True)
    )
    history = [
        {
            "question": "How many customers are there?",
            "sql": "SELECT COUNT(*) FROM customers",
            "columns": ["n"],
            "rows": [[3]],
            "row_count": 1,
            "summary": "There are 3 customers.",
            "clarifications": ["active customers only"],
        }
    ]
    body = client.post("/api/ask", json={"question": "and in Leeds?", "history": history}).json()
    assert body["status"] == "answered"
    assert body["interpreted_question"] == "How many customers live in Leeds?"
    assert body["clarifications"] == ["active customers only"]  # carried over, and reported
    assert "SELECT COUNT(*) FROM customers" in model.seen[0][1].text


def test_history_size_is_limited(make_client: Any) -> None:
    client, _ = make_client([])
    too_long = [{"question": f"q{i}"} for i in range(21)]
    assert client.post("/api/ask", json={"question": "q", "history": too_long}).status_code == 422
    too_many_rows = [{"question": "q", "rows": [[1]] * 6}]
    assert (
        client.post("/api/ask", json={"question": "q", "history": too_many_rows}).status_code == 422
    )


def test_health_recommends_a_memory_size(make_client: Any) -> None:
    client, _ = make_client([])
    memory = client.get("/api/health").json()["memory"]
    assert memory == {
        "recommended": 6,
        "reason": memory["reason"],
        "default": 5,
        "max": 20,
        "plan": "free",
    }
    assert "Gemini" in memory["reason"]


def test_model_failures_are_reported_briefly(make_client: Any) -> None:
    class Verbose(RecordingModel):
        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError(
                "Error code: 400 - " + "x" * 5000 + "\nfailed_generation: SELECT ..."
            )

    client, _ = make_client([])
    client.app.state.service.agent.llm = LLM(Verbose(responses=["unused"]))
    detail = client.post("/api/ask", json={"question": "How many customers?"}).json()["detail"]
    assert detail.startswith("The language model request failed (RuntimeError: Error code: 400")
    assert len(detail) < 300 and "failed_generation" not in detail


# --- bring your own key -------------------------------------------------------------------

USER_KEY = "sk-user-secret-123"
KEY_HEADERS = {"X-QueryMind-Key": USER_KEY, "X-QueryMind-Model": "openai:some-model"}


def test_own_key_runs_the_question_on_the_users_model(make_client: Any) -> None:
    client, server_model = make_client([])
    service = client.app.state.service
    user_model = RecordingModel(responses=[COUNT])
    built: list[tuple[str, str]] = []

    def fake_get(spec: Any, key: str) -> LLM:
        built.append((str(spec), key))
        return LLM(user_model)

    service.user_models.get = fake_get
    body = client.post("/api/ask", json={"question": "How many customers?"}, headers=KEY_HEADERS)
    assert body.json()["rows"] == [[3]]
    assert built == [("openai:some-model", USER_KEY)]
    assert len(user_model.seen) == 1 and server_model.seen == []  # the server's key was not used


def test_own_key_needs_a_model_and_is_never_echoed(make_client: Any) -> None:
    client, _ = make_client([])
    service = client.app.state.service
    missing = client.post("/api/ask", json={"question": "q"}, headers={"X-QueryMind-Key": USER_KEY})
    assert missing.status_code == 400 and "model" in missing.json()["detail"]
    bad = {**KEY_HEADERS, "X-QueryMind-Model": "nope"}
    assert client.post("/api/ask", json={"question": "q"}, headers=bad).status_code == 400

    class Leaky(RecordingModel):
        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError(f"Incorrect API key provided: {USER_KEY}")

    service.user_models.get = lambda spec, key: LLM(Leaky(responses=["x"]))
    response = client.post("/api/ask", json={"question": "How many?"}, headers=KEY_HEADERS)
    assert response.status_code == 502
    assert USER_KEY not in response.text and "[your key]" in response.json()["detail"]

    class Limited(RecordingModel):
        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError("429 rate limit")

    service.user_models.get = lambda spec, key: LLM(Limited(responses=["x"]))
    response = client.post("/api/ask", json={"question": "How many?"}, headers=KEY_HEADERS)
    assert response.status_code == 429 and "Your OpenAI key" in response.json()["detail"]


def test_test_key_lists_models(make_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from querymind.api.routes import system
    from querymind.providers import KeyCheckError, ModelList

    client, _ = make_client([])
    seen: list[tuple[str, str]] = []

    def fake_list(provider: str, key: str) -> ModelList:
        seen.append((provider, key))
        if key == "bad":
            raise KeyCheckError("The key was not accepted by OpenAI.")
        return ModelList(["gpt-a", "gpt-b"], "gpt-a")

    monkeypatch.setattr(system, "list_models", fake_list)
    ok = client.post("/api/models", json={"provider": "openai"}, headers={"X-QueryMind-Key": "k"})
    assert ok.json() == {"models": ["gpt-a", "gpt-b"], "suggested": "gpt-a"}
    refused = client.post(
        "/api/models", json={"provider": "openai"}, headers={"X-QueryMind-Key": "bad"}
    )
    assert refused.status_code == 400 and "not accepted" in refused.json()["detail"]
    assert client.post("/api/models", json={"provider": "openai"}).status_code == 400  # no key
    assert seen == [("openai", "k"), ("openai", "bad")]


def test_provider_catalog_includes_memory_advice(make_client: Any) -> None:
    client, _ = make_client([])
    providers = {p["id"]: p for p in client.get("/api/providers").json()}
    assert set(providers) == {"google_genai", "groq", "openai", "anthropic"}
    assert providers["groq"]["memory"]["free"]["turns"] == 2
    assert providers["openai"]["free_tier"] is False
    assert providers["google_genai"]["key_url"].startswith("https://")


def test_questions_about_an_earlier_answer_are_explained(make_client: Any) -> None:
    from querymind.conversation import Discussion, Rewrite

    client, model = make_client([COUNT])
    agent = client.app.state.service.agent
    agent._rewriter = Scripted(
        Rewrite(
            question="Were refunds subtracted?", depends_on_history=True, about_previous_answer=True
        )
    )
    agent._discusser = Scripted(
        Discussion(answer="No, refunds were not used.", suggested_question="Profit after refunds?")
    )
    history = [
        {
            "question": "Top product by profit?",
            "sql": "SELECT 1",
            "assumptions": ["Refunds are not subtracted."],
        }
    ]
    body = client.post(
        "/api/ask", json={"question": "did you subtract refunds?", "history": history}
    ).json()
    assert body["status"] == "explained" and body["message"] == "No, refunds were not used."
    assert body["suggested_question"] == "Profit after refunds?"
    assert body["sql"] is None and body["interpreted_question"] == "Were refunds subtracted?"
    assert model.seen == []  # nothing was generated or run
    too_many = [{**history[0], "assumptions": ["x"] * 11}]
    assert client.post("/api/ask", json={"question": "q", "history": too_many}).status_code == 422


def test_history_items_carry_the_choices_made(make_client: Any) -> None:
    from querymind.api.schemas import HistoryItem

    item = HistoryItem(question="q", clarifications=["Each year separately"])
    assert item.to_turn().clarifications == ("Each year separately",)


def test_history_items_carry_what_was_asked_back(make_client: Any) -> None:
    from querymind.api.schemas import HistoryItem

    assert HistoryItem(question="q", asked="Combined or separately?").to_turn().asked == (
        "Combined or separately?"
    )


ALL_NAMES = "```sql\nSELECT name FROM customers\n```"


def test_capped_results_report_the_total(make_client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from querymind.api.routes import questions

    monkeypatch.setattr(questions, "MAX_RESULT_ROWS", 2)
    client, _ = make_client([ALL_NAMES])
    body = client.post("/api/ask", json={"question": "Every customer?"}).json()
    assert (body["row_count"], body["truncated"], body["total_rows"]) == (2, True, 3)
    full, _ = make_client([COUNT])
    assert full.post("/api/ask", json={"question": "How many?"}).json()["total_rows"] == 1


def test_too_long_questions_get_a_readable_message(make_client: Any) -> None:
    client, _ = make_client([])
    response = client.post("/api/ask", json={"question": "x" * 2001})
    assert response.status_code == 422
    assert response.json()["detail"] == "The question is too long: at most 2,000 characters."


def test_exported_cells_cannot_run_as_spreadsheet_formulas(make_client: Any) -> None:
    client, _ = make_client([])
    sql = "SELECT '=HYPERLINK(\"http://evil\")' AS a, '+1+2' AS b, '@x' AS c, 'plain' AS d, -5 AS e"
    csv = client.post("/api/export", json={"sql": sql}).text
    assert csv.splitlines()[1] == '"\'=HYPERLINK(""http://evil"")",\'+1+2,\'@x,plain,-5'


def test_a_retry_asks_what_to_change_and_follow_ups_are_suggested(
    make_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from querymind.api.routes import questions
    from querymind.clarify import Clarification, Option

    seen: list[Any] = []

    def fake_change(model: Any, answer: Any) -> Clarification:
        seen.append(answer)
        return Clarification(
            "Which date?", (Option("Order date"), Option("Delivery date", "Later"))
        )

    monkeypatch.setattr(questions, "suggest_change", fake_change)
    monkeypatch.setattr(questions, "suggest_follow_ups", lambda model, answer: ["Per city?"])
    client, _ = make_client([])
    body = {
        "question": "How many orders?",
        "understood": "How many orders in 2025?",
        "sql": "SELECT COUNT(*) FROM orders",
        "summary": "There were 3.",
        "assumptions": ["Cancelled orders count."],
    }
    asked = client.post("/api/refine", json=body).json()
    assert asked == {
        "question": "Which date?",
        "options": [
            {"label": "Order date", "description": ""},
            {"label": "Delivery date", "description": "Later"},
        ],
    }
    assert seen[0].assumptions == ("Cancelled orders count.",)
    assert seen[0].understood == "How many orders in 2025?"
    assert client.post("/api/follow-ups", json=body).json() == {"questions": ["Per city?"]}
    too_many = {**body, "assumptions": ["x"] * 11}
    assert client.post("/api/refine", json=too_many).status_code == 422

    # A model failure is reported, not passed off as "no follow-ups".
    def quota(model: Any, answer: Any) -> list[str]:
        raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded")

    def broken(model: Any, answer: Any) -> list[str]:
        raise RuntimeError("bad response")

    monkeypatch.setattr(questions, "suggest_follow_ups", quota)
    busy = client.post("/api/follow-ups", json=body)
    assert busy.status_code == 429 and "quota" in busy.json()["detail"]
    monkeypatch.setattr(questions, "suggest_follow_ups", broken)
    failed = client.post("/api/follow-ups", json=body)
    assert failed.status_code == 502 and "bad response" in failed.json()["detail"]


def test_a_stream_whose_client_left_stops_at_the_next_step() -> None:
    import asyncio
    import queue
    import threading

    from querymind.api.streaming import ClientGone, sse_events, step_sender

    events: queue.Queue = queue.Queue()
    gone = threading.Event()
    send = step_sender(events, gone)
    send({"step": "retrieve", "label": "Finding the relevant tables"})
    assert events.get_nowait() == (
        "step",
        {"step": "retrieve", "label": "Finding the relevant tables"},
    )

    async def read_one_then_leave() -> str:
        events.put(("step", {"step": "generate"}))
        stream = sse_events(events, gone)
        first = await anext(stream)
        await stream.aclose()  # what the server does when the browser disconnects (Stop)
        return first

    assert asyncio.run(read_one_then_leave()).startswith("event: step\n")
    assert gone.is_set()
    with pytest.raises(ClientGone):  # the work stops before its next step
        send({"step": "review", "label": "Reviewing the answer"})
    assert events.empty()


def test_a_retired_model_says_to_pick_another_in_settings(make_client: Any) -> None:
    client, _ = make_client([])
    service = client.app.state.service

    class Retired(RecordingModel):
        def _call(self, messages: Any, *args: Any, **kwargs: Any) -> str:
            raise RuntimeError(
                "Error calling model 'gemini-2.5-flash-lite' (NOT_FOUND): 404 NOT_FOUND. This "
                "model models/gemini-2.5-flash-lite is no longer available to new users."
            )

    service.user_models.get = lambda spec, key: LLM(Retired(responses=["x"]))
    headers = {**KEY_HEADERS, "X-QueryMind-Model": "google_genai:gemini-2.5-flash-lite"}
    response = client.post("/api/ask", json={"question": "How many?"}, headers=headers)
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "gemini-2.5-flash-lite" in detail and "Settings" in detail and "another model" in detail


REVENUE_DOCS = (
    '[[glossary]]\nterm = "gross revenue"\ndefinition = "Before discounts."\n'
    '[[glossary]]\nterm = "net revenue"\ndefinition = "After discounts."\n'
    '[[glossary]]\nterm = "revenue"\ndefinition = "Either."\n'
    'options = ["gross revenue", "net revenue"]\n'
)


def test_a_saved_choice_is_used_shown_and_forgotten(make_client: Any, shop_db: Path) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    client, _ = make_client([COUNT, COUNT])
    first = client.post("/api/ask", json={"question": "What was revenue?"}).json()
    assert first["status"] == "clarify" and first["clarification"]["term"] == "revenue"

    saved = client.post(
        "/api/choices", json={"database": "shop", "term": "revenue", "choice": "Net Revenue"}
    )
    assert saved.status_code == 201
    choice = saved.json()
    assert (choice["term"], choice["choice"], choice["database_name"]) == (
        "revenue",
        "net revenue",
        "shop",
    )
    assert choice["applies"]

    answered = client.post("/api/ask", json={"question": "What was revenue?"}).json()
    assert answered["status"] == "answered" and answered["clarifications"] == []
    assert answered["saved_choices"] == [
        {"id": choice["id"], "term": "revenue", "choice": "net revenue"}
    ]
    [line] = [x for x in answered["receipt"]["lines"] if x["kind"] == "saved"]
    assert line["choice_id"] == choice["id"]
    assert [c["id"] for c in client.get("/api/choices").json()] == [choice["id"]]
    assert client.get("/api/choices", params={"database": "other"}).json() == []

    assert client.delete(f"/api/choices/{choice['id']}").status_code == 204
    assert client.delete(f"/api/choices/{choice['id']}").status_code == 404
    again = client.post("/api/ask", json={"question": "What was revenue?"}).json()
    assert again["status"] == "clarify"


def test_only_a_meaning_the_definitions_offer_can_be_saved(make_client: Any, shop_db: Path) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    client, _ = make_client([])
    for body in (
        {"database": "shop", "term": "revenue", "choice": "profit"},
        {"database": "shop", "term": "net revenue", "choice": "gross revenue"},
    ):
        response = client.post("/api/choices", json=body)
        assert (
            response.status_code == 400 and "not one of the meanings" in response.json()["detail"]
        )
    missing = {"database": "nope", "term": "revenue", "choice": "net revenue"}
    assert client.post("/api/choices", json=missing).status_code == 404


def test_a_choice_the_definitions_no_longer_offer_is_listed_as_not_applying(
    make_client: Any, shop_db: Path
) -> None:
    from querymind.docs import docs_path_for

    docs_path_for(shop_db).write_text(REVENUE_DOCS)
    client, _ = make_client([COUNT])
    body = {"database": "shop", "term": "revenue", "choice": "net revenue"}
    assert client.post("/api/choices", json=body).status_code == 201
    docs_path_for(shop_db).write_text(
        REVENUE_DOCS.replace("net revenue", "revenue after discounts")
    )
    [listed] = client.get("/api/choices").json()
    assert not listed["applies"]
