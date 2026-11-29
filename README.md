# QueryMind

**Agentic Text-to-SQL copilot for business questions: it finds the relevant schema, critiques its own SQL
and runs it in a read-only sandbox.**

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

QueryMind turns a plain-English question into a SQL query, checks the query before and after it runs, fixes
it when a check fails, and returns the result.

## Features

- **Schema-grounded retrieval:** only the tables relevant to the question reach the model. Tables and columns
  are embedded locally and searched by meaning, tables named in the question are always included, and
  foreign keys pull in the tables needed for joins.
- **Value linking:** names and codes in the question are matched against the values actually stored in the
  database, so the model is told that *Breakfast Provision 2* is a value of `frpm."NSLP Provision Status"`
  instead of guessing the column and the spelling.
- **Critic retry loop:** every query is checked before it runs (it parses, it is read-only, every table and
  column exists and is unambiguous) and reviewed after it runs (does the result answer the question?). Any
  problem goes back to the generator with the reason, for up to 3 attempts.
- **Read-only execution sandbox:** queries run on a read-only connection that only permits reads, with a
  timeout and a row cap.
- **Optional abstention:** with `--abstain`, a question whose queries never pass every check gets "I couldn't
  answer this reliably" instead of a likely wrong result.
- **Runs on free tiers:** works with free Gemini or Groq API keys and a local embedding model. No GPU required.
- **Benchmarked:** evaluated for execution accuracy on the public BIRD Mini-Dev benchmark, with each part of
  the agent measured separately.

## How it works

```
question
  → schema retrieval (local embeddings over tables and columns, exact name matches, join paths)
  → value linking (phrases in the question matched against stored values)
  → SQL generator
  → static check (sqlglot: one read-only statement; tables and columns exist) ─┐
  → read-only execution ───────────────────────────────────────────────────────┤ problem → back to the
  → LLM review of the SQL and its result ──────────────────────────────────────┘ generator (≤ 3 attempts)
  → answer, or abstain when nothing passed
```

The agent is a [LangGraph](https://github.com/langchain-ai/langgraph) state graph. A retry sees the full schema,
in case retrieval missed a table. Data is queried from SQLite in read-only mode.

| Component | Technology |
|---|---|
| Agent orchestration | LangGraph, LangChain |
| LLMs | Google Gemini or Groq (free tiers) |
| Embeddings and vector store | all-MiniLM-L6-v2 (local, via Chroma) |
| SQL validation | sqlglot |
| Database | SQLite (read-only) |

## Installation

Requires Python 3.11 or newer.

```bash
git clone https://github.com/abhaypanwar00/QueryMind.git
cd QueryMind
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

To use Groq models as well, install the optional extra: `pip install -e ".[groq]"`.

## Configuration

QueryMind reads its settings from a `.env` file in the project root. Create it from the template:

```bash
cp keys.example.env .env
```

| Variable | Required | Description |
|---|---|---|
| `GOOGLE_API_KEY` | Yes, for Gemini models | Free key from [Google AI Studio](https://aistudio.google.com) |
| `GROQ_API_KEY` | No | Free key from [GroqCloud](https://console.groq.com) |
| `QUERYMIND_PRIMARY_MODEL` | Yes | Model in `provider:model` form, e.g. `google_genai:gemini-3.5-flash-lite` |
| `QUERYMIND_FALLBACK_MODEL` | No | Used when the primary model fails or is rate-limited, e.g. `groq:openai/gpt-oss-120b` |
| `QUERYMIND_REQUESTS_PER_MINUTE` | No | Client-side rate limit per provider (default `10`) |
| `QUERYMIND_CACHE_DIR` | No | Where LLM responses and schema indexes are cached (default `.cache`; `off` disables caching) |
| `QUERYMIND_DATA_DIR` | No | Where databases and benchmark data are stored (default `data`) |

Identical requests are answered from the local response cache, so repeated runs don't spend API quota.

Check that the model is reachable:

```bash
querymind llm check
```

## Usage

Ask a question about the demo database (build it first with `querymind demo-db`):

```bash
querymind ask "What were the top 5 product categories by revenue in 2025?"
```

QueryMind prints the SQL it wrote and the result table. Options:

| Option | Effect |
|---|---|
| `--db path/to/file.sqlite` | Query another SQLite database |
| `--abstain` | Decline to answer when no query passes every check |
| `--system baseline\|rag\|critic\|agent` | Choose the pipeline (default `agent`; see [Evaluation](#evaluation)) |

The first run downloads the local embedding model (about 80 MB, once) and indexes the database schema.
The index is stored in the cache directory and rebuilt automatically when the schema changes.

### Execution sandbox

Generated SQL never runs with write access:

- The database is opened with SQLite's read-only `mode=ro` flag.
- An authorizer rejects everything except reading: `INSERT`, `UPDATE`, `DELETE`, DDL, `ATTACH` and
  `PRAGMA` are refused before they run, and only one statement is accepted per query.
- Queries are interrupted after 30 seconds, and results shown to the user are capped.

## Demo database

QueryMind ships with a generator for a realistic, fully synthetic retail database: a fictional online
store with two years of history (October 2024 – September 2026).

```bash
querymind demo-db          # writes data/retail.sqlite in about a second
```

| Table | Rows | Contents |
|---|---:|---|
| `customers` | 4,000 | Location, segment, sign-up date, acquisition channel |
| `products` | 150 | Category, subcategory, brand, list price, unit cost, launch date |
| `campaigns` | 14 | Seasonal marketing campaigns with budgets and discounts |
| `orders` | ~22,000 | Order date, status, sales channel, campaign, shipping |
| `order_items` | ~37,000 | Quantity, unit price and discount per line |
| `payments` | ~23,000 | Payment method, amount and status |
| `returns` | ~2,300 | Returned quantity, reason and refund |

The data has the properties that make real business questions hard: seasonality and growth, terms with
more than one reasonable meaning (gross vs. net revenue, sign-ups vs. buyers), split payments that
double-count under a naive join, missing values, customers who never ordered and orders still in transit.
The generator is seeded, so every build is identical; use `--seed` and `--scale` to vary it.

## Benchmark data

Accuracy is measured on [BIRD Mini-Dev](https://bird-bench.github.io) (SQLite), using a fixed, stratified
50-question subset whose IDs are stored in
[`src/querymind/data/bird_subset.json`](src/querymind/data/bird_subset.json). The subset keeps BIRD's
difficulty mix and covers all 11 databases.

```bash
querymind bird download    # questions + 11 SQLite databases (350 MB download, 1.5 GB on disk)
querymind bird verify      # runs each subset question's reference SQL against the databases
```

The questions file is pinned to a specific dataset revision and checked against its SHA-256 hash. Only the
SQLite databases are fetched from the official archive; its MySQL and PostgreSQL dumps are skipped.

## Evaluation

```bash
querymind eval                       # the full agent on all 50 questions
querymind eval --system baseline     # one of the configurations below
querymind eval --limit 5             # a quick check
```

Each part of the agent can be switched off, so its contribution can be measured on its own:

| System | Schema shown to the model | Checks and retries |
|---|---|---|
| `baseline` | Full schema | None: one model call |
| `rag` | Retrieved tables | None: one model call |
| `critic` | Full schema | Static check, execution, LLM review; up to 3 attempts |
| `agent` | Retrieved tables (full schema on a retry) | Static check, execution, LLM review; up to 3 attempts |

Each question's predicted SQL and its reference SQL run against the benchmark database, and the
prediction counts as correct when both return the same rows (compared as sets, as in BIRD's official
scorer). Questions are given with BIRD's evidence hints, the benchmark's standard setting. The report shows:

| Metric | Meaning |
|---|---|
| Execution accuracy | Share of questions whose result matches the reference |
| Valid SQL | Share of questions whose SQL ran without an error |
| Abstained | Share of questions the system declined to answer |
| Reliability score | +1 per correct answer, 0 per abstention, −1 per wrong or failed answer, averaged (in the style of [TrustSQL](https://arxiv.org/abs/2403.15879); change the cost with `--penalty`) |
| Attempts, latency | Average generation attempts and seconds per question |
| Table recall | Share of questions where the model was shown every table the reference SQL uses |

Accuracy is also broken down by difficulty. Per-question results, including the generated SQL and any
error, are written to `eval/runs/` as JSON. Model responses are cached, so an interrupted run resumes
where it stopped without spending quota again (cached answers return instantly, so a rerun reports near-zero
latency; set `QUERYMIND_CACHE_DIR=off` to measure live latency).

### Results

BIRD Mini-Dev, 50-question subset (46 challenging, 3 moderate, 1 simple), with `gemini-3.5-flash-lite`:

| System | Execution accuracy | Valid SQL | Reliability score | Table recall | Attempts |
|---|---:|---:|---:|---:|---:|
| `baseline` | 28.0% (14/50) | 100% | −0.44 | 100% | 1.00 |
| `agent` | **36.0% (18/50)** | 100% | **−0.28** | 96% | 1.34 |

The agent retried 24% of questions. Each question is worth 2 points, and Gemini 3 models do not support
fixed sampling, so individual questions can change between runs; the response cache makes any given run
exactly reproducible.

## Development

```bash
pip install -e ".[dev,groq]"
pytest                     # offline test suite; no API key needed
pytest -m live             # tests that call the configured model
ruff check . && ruff format --check .
```

## License

Released under the [MIT License](LICENSE). The BIRD benchmark is not bundled with this repository; it is
downloaded separately and is licensed CC BY-SA 4.0 by its authors.
