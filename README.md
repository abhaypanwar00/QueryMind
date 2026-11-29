# QueryMind

**Agentic Text-to-SQL copilot for business questions — it asks when a question is ambiguous instead of guessing.**

![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

QueryMind turns a plain-English business question into a SQL query, checks the query before and after it runs, and
answers with a table, a chart, a short summary and a step-by-step explanation of what it did.

## Features

- **Schema-grounded retrieval:** only the tables, columns and business terms relevant to the question reach the
  model, so it works from the real schema instead of guessing names.
- **Critic retry loop:** every query is checked before it runs (it parses, it is read-only, the tables and columns
  exist, and it answers the question) and is corrected automatically when a check fails.
- **Read-only execution sandbox:** queries run on a read-only connection with a timeout and a row cap.
- **Result sanity checks:** empty results, all-NULL columns and rows duplicated by a bad join trigger another
  attempt.
- **Clarify or abstain:** ambiguous questions get a short clarifying question with options; questions that can't be
  answered reliably get an honest "I can't answer this" rather than a confident wrong number.
- **Explained answers:** a plain-English breakdown of the query and the assumptions it made
  (for example, *last quarter* = Jul–Sep 2026).
- **Verified queries:** approve an answer to save it; similar questions reuse the approved SQL and are marked
  *Verified*.
- **Runs on free tiers:** works with free Gemini or Groq API keys and local embeddings. No GPU required.
- **Benchmarked:** evaluated for execution accuracy on the public BIRD Mini-Dev benchmark.

## How it works

```
question
  → ambiguity check ──────────── ambiguous → clarifying question
  → verified-query lookup
  → schema retrieval (RAG over tables, columns, glossary, examples)
  → SQL generator
  → critic: static checks + LLM review ── fail → back to generator (≤ 3 attempts) → abstain
  → read-only execution
  → result checks ────────────── fail → back to generator
  → answer: table · chart · summary · explanation
```

The agent is a [LangGraph](https://github.com/langchain-ai/langgraph) state graph served by a FastAPI backend, with
a React frontend. Data is queried from SQLite in read-only mode.

| Component | Technology |
|---|---|
| Agent orchestration | LangGraph, LangChain |
| LLMs | Google Gemini or Groq (free tiers) |
| Embeddings and vector store | Local embeddings, Chroma |
| SQL validation | sqlglot |
| Database | SQLite (read-only) |
| Backend | FastAPI |
| Frontend | React, Vite, Recharts |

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
| `QUERYMIND_CACHE_DIR` | No | Where LLM responses are cached (default `.cache`; `off` disables caching) |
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

QueryMind prints the SQL it wrote and the result table. Use `--db path/to/file.sqlite` to query another
SQLite database; every query runs in the read-only sandbox described below.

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
querymind eval                 # all 50 questions
querymind eval --limit 5       # a quick check
```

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

Accuracy is also broken down by difficulty. Per-question results, including the generated SQL and any
error, are written to `eval/runs/` as JSON. Model responses are cached, so an interrupted run resumes
where it stopped without spending quota again (cached answers return instantly, so a rerun reports near-zero
latency; set `QUERYMIND_CACHE_DIR=off` to measure live latency).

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
