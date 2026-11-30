# Contributing to QueryMind

Thanks for taking the time to improve QueryMind. Bug reports, questions and pull requests are welcome.

## Setting up

```bash
git clone https://github.com/abhaypanwar00/QueryMind.git
cd QueryMind
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev,groq]"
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
| `api.py`, `cli.py` | The HTTP API and the `querymind` command |
| `evaluate.py`, `smoke.py`, `bird.py` | BIRD accuracy evaluation, the behaviour test, benchmark data |
| `frontend/` | The React web app |

## Guidelines

- **Database access stays read-only.** Generated SQL only ever runs through `sandbox.execute_readonly`.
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
