# Contributing to QueryMind

Thanks for taking the time to improve QueryMind. Bug reports, questions and pull requests are welcome.

## Setting up

```bash
git clone https://github.com/abhaypanwar00/QueryMind.git
cd QueryMind
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cd frontend && npm ci && cd ..
```

The test suites need no API key and no network: model calls are replaced by scripted fakes, and the
retrieval tests use a small deterministic embedding instead of downloading the real model.

```bash
pytest                         # Python tests
pytest -m live                 # tests that call the configured model (needs a key in .env)
ruff check . && ruff format --check .
cd frontend && npm test        # frontend tests
```

Live database tests run against real servers when their admin URLs are set, for example
`QUERYMIND_TEST_MYSQL_URL=mysql+pymysql://root:root@127.0.0.1:3306/` and
`QUERYMIND_TEST_PG_URL=postgresql+psycopg://postgres:postgres@localhost:5432/querymind`. Each test creates
and drops its own database or schema. Without them those tests are skipped.

CI runs the same checks on Python 3.11, 3.12 and 3.13 with MySQL and PostgreSQL servers, builds the web app,
and builds and starts the Docker image.

## How the code is organised

| Module | Responsibility |
|---|---|
| `agent.py` | The LangGraph state graph: retrieval, triage, generation, checks, retries, explanation |
| `retrieval.py`, `values.py` | Choosing the relevant tables; matching question phrases to stored values |
| `critic.py` | Static SQL checks with sqlglot, result checks, and the LLM review |
| `clarify.py`, `explain.py`, `dates.py` | Clarify-or-abstain triage, answer explanations, relative date ranges |
| `docs.py` | The `<database>.docs.toml` schema notes and business glossary |
| `verified.py`, `drift.py` | Verified question-to-SQL pairs; detecting schema changes |
| `engines.py`, `sandbox.py`, `schema.py` | One interface for every database; read-only SQLite execution; reading and rendering schemas |
| `live.py`, `connections.py` | Read-only MySQL and PostgreSQL; each person's saved connections |
| `netguard.py`, `credentials.py` | Keeping connections off private networks when hosted; encrypting saved passwords |
| `conversation.py`, `models.py` | Follow-up questions; how much conversation to remember per model and plan |
| `llm.py`, `providers.py`, `config.py` | Model clients (server keys and people's own keys), provider catalog, settings |
| `store.py`, `auth.py` | The app database (accounts, chats, uploaded and connected databases, demo usage); sign-in with Google and GitHub |
| `ingest.py`, `databases.py`, `filestore.py` | Converting uploads to SQLite; each person's databases; local or S3-compatible file storage |
| `notes.py` | Notes in the shape the web app edits, and drafting them with the model |
| `api/` | The HTTP API (see below) |
| `cli.py` | The `querymind` command |
| `evaluate.py`, `smoke.py`, `bird.py` | BIRD accuracy evaluation, the behaviour test, benchmark data |
| `frontend/` | The React web app: `api.js` talks to the server, `App.jsx` holds the workspace, `useChats.js` keeps chats saved, `components/` the pieces |

The HTTP API (`src/querymind/api/`) keeps routes thin. They check the request, call the modules above, and
shape the reply.

| Module | Responsibility |
|---|---|
| `app.py` | `create_app`: mounts the routes, error handlers, sign-in, security headers and the built web app |
| `service.py` | `Service`: the agent, the shared databases and the app database that routes work with |
| `schemas.py` | Request and response bodies, with the limits that validate input |
| `deps.py` | Route dependencies: the signed-in `User`, a person's own key (`OwnKeyHeaders`), rate limits (`limited`) |
| `errors.py` | Short, safe error messages; `model_failure` turns a failed model call into the right HTTP error |
| `streaming.py` | Server-sent events for answers streamed step by step |
| `routes/` | One module per area: `system`, `databases`, `questions`, `chats`, `account` |

## Where to change what

- **A new API route.** Add it to the matching module in `api/routes/`, with its request and response models in
  `api/schemas.py`. A new area gets its own module with a `router(service)` function, listed in
  `api/app.py`. Add tests in `tests/test_api.py` or a test file for that area.
- **A new step in answering a question.** Add a node in `agent.py`'s `_build_graph`. Put the step's own logic
  (prompts, parsing) in its own module, as `clarify.py` and `explain.py` do.
- **A new model provider.** Add it to `PROVIDERS` in `providers.py` and to `build_chat_model` in `llm.py`.
- **A new upload format.** Extend `ingest.py`; `databases.py` stores whatever it builds.
- **A new kind of live database.** Extend `live.py` and the dialect rules in `critic.py`.
- **A new setting.** Add the field to `Settings` and read it in `load_settings` (`config.py`), then document
  it in `keys.example.env` and the README's Configuration table.

## Guidelines

- **Database access stays read-only.** Generated SQL only ever runs through a `Database` (`engines.py`):
  `sandbox.execute_readonly` for SQLite, or a read-only transaction on a live server (`live.py`).
- **Every piece of user data has an owner.** Queries against the app database filter by the signed-in
  user, and people's own API keys are never stored or logged.
- **Every change comes with tests.** A bug fix starts with a test that reproduces the bug.
- **New Python functions have type hints**, and code passes `ruff check` and `ruff format`.
- **Prompt changes are measured.** If a change affects what the model sees, run `querymind eval` and
  `querymind eval --suite smoke` before and after, and include both results in the pull request. Responses
  are cached, so re-running an unchanged configuration costs nothing.
- **The web app stays minimal**: one column, neutral colours with a single accent, secondary detail behind a
  disclosure.
- **Commit messages follow [Conventional Commits](https://www.conventionalcommits.org)** (`feat:`, `fix:`,
  `docs:`, `test:`, `refactor:`), one logical change per commit.

## Reporting a problem

Open an issue with the question you asked, what QueryMind answered, what you expected, and the model you
used. For a wrong answer, the SQL from "How this was answered" is the most useful detail.
