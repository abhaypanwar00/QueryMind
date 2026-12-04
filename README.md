# QueryMind

**Agentic Text-to-SQL copilot for business questions: it asks when a question is ambiguous, says so when
the data can't answer it, and explains every answer.**

[![CI](https://github.com/abhaypanwar00/QueryMind/actions/workflows/ci.yml/badge.svg)](https://github.com/abhaypanwar00/QueryMind/actions/workflows/ci.yml)
![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)

QueryMind turns a plain-English question into a SQL query, checks the query before and after it runs, fixes
it when a check fails, and answers with the result, a short summary, the steps it took and the assumptions it
made.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/answer-dark.jpg">
  <img src="docs/images/answer-light.jpg" width="900"
       alt="QueryMind answering how many orders came from each sales channel in 2025: a short summary, a titled bar chart, and buttons to copy, download, branch, retry or get follow-ups">
</picture>

## Use it online

**[querymind-697751236658.us-east4.run.app](https://querymind-697751236658.us-east4.run.app)**: sign in with
Google or GitHub and ask about the demo database, with a few free questions a day. Add your own API key in
*Settings* to ask without limits and to upload or connect your own databases. The
[privacy page](https://querymind-697751236658.us-east4.run.app/privacy) says what the site stores.

## Quick start

You need a free [Google AI Studio](https://aistudio.google.com) API key. With Docker:

```bash
git clone https://github.com/abhaypanwar00/QueryMind.git
cd QueryMind
cp keys.example.env .env          # then paste your key after GOOGLE_API_KEY=
docker compose up --build         # open http://127.0.0.1:8000
```

The first start builds a demo database of a fictional online store, so you can ask questions straight away.
To run from source instead, see [Installation](#installation).

## Features

- **Clarify or abstain:** a question with more than one reasonable reading ("revenue": gross or net?) gets a
  clarifying question with options, and a question the data can't answer ("employee salaries") gets an
  honest "this database doesn't contain that" instead of a confident wrong number. Declining is the last
  resort: the step that decides sees how the tables connect through their foreign keys and which dates the
  data covers, so a question that needs several joins, or names a year the example rows don't show, is
  answered. A condition the data can only approximate is answered with the nearest reading, stated, or asked
  about.
- **Saved choices:** the answer to a question about an ambiguous glossary term can be remembered for that
  database ("revenue" means net revenue), so it is not asked again. It is kept per person, a question that
  names the other option still gets it, and every answer that uses one says so on its receipt, with
  *Forget* there, in *Settings → Saved choices* and beside the term in the database's definitions.
- **Follow-up questions:** "and in 2026?" or "show them separately, with the profit" is rewritten into a
  complete question using the earlier questions in the chat, shown as *Interpreted as …*, and builds on the
  previous query. How many earlier questions are remembered is a setting, with a recommendation for the
  model and plan in use.
- **Explained answers:** every answer comes with a one-line summary, the steps the query takes in plain
  English, and the assumptions it made (for example, *last quarter* = Jul 1 – Sep 30, 2026). Business
  definitions the question used come first among them, so an answer always says which meaning of *revenue*
  or *return rate* it took.
- **Answer receipts:** every answer also gets a receipt worked out by code from the query and the data, not
  written by a model: the tables read and how they were joined, each filter with where it came from (*your
  words*, *your choice*, *definition*, *date resolved* or *assumed*), the grouping, what was added up, how
  many rows were used, and the rows left out without a word: rows with an empty value (an average skips
  them, and `campaign_id <> 3` drops them too) and rows an inner join drops for lack of a match.
- **Join check:** a total over a join that repeats rows (fan-out: an order's shipping fee counted once per
  item) runs fine and gives a plausible, wrong number. QueryMind checks whether any join repeats the rows a
  sum, average or count of keys adds up, confirms with a count that it did, and sends the query back with
  the numbers ("3,137 joined rows hold only 2,810 distinct orders rows") and, for a single total, the
  figure with each row counted once.
- **Status check:** a total that keeps rows which never went through (cancelled orders, failed payment
  attempts) also runs fine and comes out too high. QueryMind finds status columns with such values when it
  reads a database, and when a sum or average of amounts reads past one without any condition on it, the
  query goes back once to leave those rows out. Counts are left alone ("orders per store" counts every
  order), and a question that asks for those rows keeps them, with a note on the answer saying so. A
  condition placed in a `LEFT JOIN`'s `ON` clause doesn't count: it keeps every order line and only blanks
  out the order, so the cancelled lines are still added up.
- **Business glossary and schema notes:** a TOML file beside the database defines terms ("net revenue",
  "active customers"), marks terms that need clarifying, and documents tables and columns.
- **Schema-grounded retrieval:** only the tables relevant to the question reach the model. Tables and columns
  are embedded locally and searched by meaning, tables named in the question are always included, and
  foreign keys pull in the tables needed for joins. A table whose rows point to rows of the same table
  (categories under a parent, employees under a manager) comes with a note on rolling it up to the top level
  without losing top-level rows that have nothing under them, when the question asks for the top level.
- **Value linking:** names and codes in the question are matched against the values actually stored in the
  database, so the model is told that *Breakfast Provision 2* is a value of `frpm."NSLP Provision Status"`
  instead of guessing the column and the spelling.
- **Critic retry loop:** every query is checked before it runs (it parses, it is read-only, every table and
  column exists and is unambiguous), its result is checked (no empty result, no all-NULL column), and an
  LLM reviews the SQL against the result. Any problem goes back to the generator with the reason, for up to
  3 attempts.
- **Verified queries:** approved question-to-SQL pairs are reused for the same question and marked
  *verified*, and shown to the model as worked examples for similar ones.
- **Schema drift detection:** when a database's structure changes, QueryMind reports what changed, rebuilds
  its index and re-checks verified queries before reusing them.
- **Your own data:** add a SQLite database or CSV and Excel files, or connect a live MySQL or PostgreSQL
  database, in the web app. QueryMind reads its structure and describes it for you: what it holds, its business
  terms and questions to start from.
- **Accounts and your own keys:** when hosted, people sign in with Google or GitHub, their chats and
  verified queries are private, and they can use their own Gemini, Groq, OpenAI or Anthropic key, or a few
  free questions a day on the server's key.
- **Read-only execution sandbox:** queries only ever read, with a timeout and a row cap: SQLite through a
  read-only connection that permits nothing else, MySQL and PostgreSQL in read-only transactions.
- **Runs on free tiers:** works with free Gemini or Groq API keys and a local embedding model. No GPU required.
- **Benchmarked:** evaluated for execution accuracy on the public BIRD Mini-Dev benchmark, with each part of
  the agent measured separately, plus a behaviour test of answering, following up, clarifying, declining
  and explaining.

## How it works

```mermaid
flowchart TD
    Q([Question]) --> R[Retrieve relevant tables, matching values and business definitions]
    R --> V{Approved before?}
    V -- "yes: reuse the verified SQL" --> S
    V -- no --> T{Triage}
    T -- ambiguous --> C([Ask a clarifying question])
    T -- "the data doesn't exist" --> D([Decline and say why])
    T -- answerable --> G[Generate SQL]
    G --> S[Static check with sqlglot]
    S --> E[Run read-only]
    E --> K[Check the result, repeating joins and rows that did not go through]
    K --> L[LLM review of SQL and result]
    L --> A([Answer: table, chart, summary, receipt, steps, assumptions])
    S -. problem .-> G
    E -. problem .-> G
    K -. problem .-> G
    L -. problem .-> G
```

Every problem goes back to the generator with the reason, for up to three attempts; after that QueryMind
answers with its best query and says that not every check passed (or, with `--abstain`, declines).

The agent is a [LangGraph](https://github.com/langchain-ai/langgraph) state graph. A retry sees the full schema,
in case retrieval missed a table. The join check and the receipt read the query with sqlglot and run a few
small read-only counts against the database within a short time limit; anything that runs out of time is
reported as not checked, never guessed. The join check stays quiet on all 500 BIRD Mini-Dev reference
queries. Relative dates ("last quarter") are resolved to exact ranges before the
model sees the question. Every database, SQLite or a live MySQL or PostgreSQL server, is queried read-only.

| Component | Technology |
|---|---|
| Agent orchestration | LangGraph, LangChain |
| LLMs | Google Gemini or Groq (free tiers); OpenAI or Anthropic with your own key |
| Embeddings and vector store | all-MiniLM-L6-v2 (local, via Chroma) |
| SQL validation | sqlglot |
| Databases | SQLite, MySQL, PostgreSQL (read-only); SQLite or Postgres for the app database |
| Backend | FastAPI |
| Frontend | React, Vite, Tailwind CSS, Recharts |

## Installation

Requires Python 3.11 or newer; the web app also needs Node.js 22.22+, 24.15+ or 26+.

```bash
git clone https://github.com/abhaypanwar00/QueryMind.git
cd QueryMind
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
cp keys.example.env .env                  # then add your key (see Configuration)
querymind demo-db                         # the demo database
cd frontend && npm ci && npm run build && cd ..
querymind serve                           # open http://127.0.0.1:8000
```

Skip the `frontend` line to use only the command line and the HTTP API.

## Configuration

QueryMind reads its settings from a `.env` file in the project root. Create it from the template:

```bash
cp keys.example.env .env
```

| Variable | Required | Description |
|---|---|---|
| `GOOGLE_API_KEY` | Yes, for Gemini models | Free key from [Google AI Studio](https://aistudio.google.com) |
| `GROQ_API_KEY` | No | Free key from [GroqCloud](https://console.groq.com) |
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY` | No | Paid keys, for `openai:` and `anthropic:` models |
| `QUERYMIND_PRIMARY_MODEL` | Yes | Model in `provider:model` form, e.g. `google_genai:gemini-3.5-flash-lite` |
| `QUERYMIND_FALLBACK_MODEL` | No | Used when the primary model fails or is rate-limited, e.g. `groq:openai/gpt-oss-120b`. Evaluation never uses it, so a run is never a mix of two models |
| `QUERYMIND_REQUESTS_PER_MINUTE` | No | Model requests a minute per provider (default `10`); the few calls one question makes go out together. Set it to your plan's limit |
| `QUERYMIND_CACHE_DIR` | No | Where LLM responses and schema indexes are cached (default `.cache`; `off` disables caching). With sign-in on, and for anyone's own API key, model replies are never cached |
| `QUERYMIND_DATA_DIR` | No | Where databases and benchmark data are stored (default `data`) |
| `QUERYMIND_API_PLAN` | No | `free` (default) or `paid`: the plan of your API key, used to recommend how much conversation to remember |
| `QUERYMIND_APP_DB` | No | Where accounts, chats and verified queries are stored (default `data/app.sqlite`; a Postgres URL when hosting) |
| `QUERYMIND_ALLOWED_HOSTS` | No | Without sign-in, the server answers only requests for `localhost`, `127.0.0.1` and the host of `QUERYMIND_PUBLIC_URL`, so another website can't reach it through DNS rebinding. To open it by another name or address, list them comma-separated without the port (e.g. `192.168.1.5,nas.local`); `*` answers any |

Settings for hosting QueryMind for other people are described in
[Accounts and your own API keys](#accounts-and-your-own-api-keys).

Identical requests are answered from the local response cache, so repeated runs don't spend API quota. A server with
sign-in on keeps no model replies, since they quote people's data and would outlive deleting it.

Check that the model is reachable:

```bash
querymind llm check
```

## Usage

Ask a question about the demo database (build it first with `querymind demo-db`):

```console
$ querymind ask "What was revenue in 2025?"
By "revenue", do you mean gross revenue or net revenue?
  1. gross revenue: Line sales before discounts for orders that are not cancelled; shipping excluded.
  2. net revenue: Line sales after discounts for orders that are not cancelled, minus refunds; shipping excluded.
Choose 1-2, or type your own answer: 2
```

QueryMind then prints the SQL, the result table, a summary, the steps it took, its assumptions, the
receipt and any warnings. In a script, where it cannot ask, it prints the question and exits with status 3; pass the answer
with `--clarify`:

```bash
querymind ask "What was revenue in 2025?" --clarify "net revenue"
```

| Option | Effect |
|---|---|
| `--db path/to/file.sqlite` | Query another SQLite database |
| `--clarify ANSWER` | Answer a clarifying question in advance (repeatable) |
| `--save` | Save the answer as a verified query |
| `--abstain` | Decline to answer when no query passes every check |
| `--system baseline\|rag\|critic\|agent` | Choose the pipeline (default `agent`; see [Evaluation](#evaluation)) |

The first run downloads the local embedding model (about 80 MB, once) and indexes the database schema.
The index is stored in the cache directory and rebuilt automatically when the schema changes.

### Schema notes and glossary

A file named like the database with a `.docs.toml` suffix (`retail.docs.toml` for `retail.sqlite`) adds
documentation that every step of the agent sees. `querymind demo-db` writes one for the demo database.

```toml
[database]
today = "2026-10-01"    # the date relative questions are answered for (default: no date)
currency = "INR"        # the currency of money amounts, for summaries, tables and charts

[tables.orders]
description = "One row per order."
columns = { status = "'cancelled' orders were never shipped; their payments are voided." }

[[glossary]]
term = "net revenue"
definition = "Line sales after discounts for orders that are not cancelled, minus refunds."
sql = "SUM(quantity * unit_price - discount_amount) ... minus SUM(refund_amount)"

[[glossary]]
term = "revenue"
definition = "Can mean gross revenue or net revenue."
options = ["gross revenue", "net revenue"]    # ambiguous: QueryMind asks which one is meant
```

A question that uses an ambiguous term without saying which meaning it wants always gets a clarifying
question; naming one of the options ("net revenue") answers it.

### Verified queries

```bash
querymind ask "How many orders were cancelled in 2025?" --save     # approve the answer
querymind verified add "Orders per channel" "SELECT sales_channel, COUNT(*) FROM orders GROUP BY 1"
querymind verified list
querymind verified remove 2
```

A saved query is reused, and marked *verified*, when a later question is the same: identical after
normalising case and punctuation, or nearly identical in meaning *and* naming exactly the same numbers,
names and quoted values (so "orders in 2025" never reuses the SQL for "orders in 2024"). Similar approved
questions are shown to the model as worked examples. `verified add` checks the SQL against the schema and
runs it before saving. Verified queries are stored in the app database (`data/app.sqlite` by default).

### Execution sandbox

Generated SQL never runs with write access:

- The database is opened with SQLite's read-only `mode=ro` flag.
- An authorizer rejects everything except reading: `INSERT`, `UPDATE`, `DELETE`, DDL, `ATTACH` and
  `PRAGMA` are refused before they run, and only one statement is accepted per query.
- Queries are interrupted after 30 seconds, and results shown to the user are capped.

Live MySQL and PostgreSQL databases have no authorizer, so each query passes three layers instead:

- It must parse as exactly one `SELECT`, without `INTO`, row locks (`FOR UPDATE`), or functions that sleep,
  take locks, read or write server files, affect other sessions, open another connection (`dblink`) or run
  SQL written inside a string (`query_to_xml`): `SLEEP`, `pg_terminate_backend`, `pg_read_file`, ...
- It runs in a read-only transaction (`START TRANSACTION READ ONLY` on MySQL, `BEGIN READ ONLY` on
  PostgreSQL) with a server-side time limit (`MAX_EXECUTION_TIME`, `statement_timeout`).
- The transaction is always rolled back afterwards.

The tests run `INSERT`, `UPDATE`, `DELETE`, `CREATE TABLE` and `DROP TABLE` against real servers with the
first layer switched off, as a user that is allowed to write, and check that nothing changes. A message
that asks to change data ("delete all the returns") is declined before any SQL is written.

## Web app

The web app shows each answer as a summary, then a chart or a number, then a sortable table, with the steps,
assumptions and SQL one click away. Clarifying questions come as buttons, and while QueryMind works a status
line says what it is doing ("Rummaging through the tables…", "Drafting the SQL…") next to a running timer.

- **Answers:** each result has a short title and numbered rows; switch between chart and table and sort any
  column. *The Thought Process* opens on the receipt (what was read, kept, left out and added up, and where
  each filter came from), then the steps, the assumptions made for you and the SQL. Copy the whole reply
  or only the table, or download the full result as CSV, Excel, JSON or a SQLite database, or print it to PDF.
- **Not the answer you wanted:** *Retry* under a reply asks one clarifying question about what most likely went
  wrong, with concrete choices (or your own words), then answers again. *Suggest follow-ups* proposes three
  questions to ask next.
- **Questions:** copy one, edit it in place, or ask it again; the glasses icon shows how it was read, the
  choices made and any saved choices used. Every new answer is kept as a version, so the
  earlier ones stay a click away (‹ 1/2 ›). *Branch from here* continues from any question or reply in a new
  chat and leaves the original as it was.
- **Layout:** a sidebar with your databases and their chats (grouped by date, with pin, rename and delete), a
  ⋯ menu on each database (schema, rename, regenerate the description, delete), a schema map, full-width
  results, and a light, dark or system theme. On phones, the sidebar slides in.
- **Chats:** follow-up questions use the earlier questions in the same chat. Chats are named automatically and
  saved on the server.
- **Keyboard:** `Enter` asks, `Shift+Enter` adds a line, `/` jumps to the question box, `⌘K` (`Ctrl+K`)
  starts a new chat, `⌘,` (`Ctrl+,`) opens Settings and `?` lists every shortcut. While editing a question, `Enter` sends it and `Esc`
  cancels.

### Conversation memory

Settings → *Conversation memory* chooses how many earlier questions are sent with each follow-up, from *Off*
(every question stands alone) to 20. Each remembered question adds about 300 tokens to every request, so the
recommended size depends on the model and on whether the key is on a free or paid plan
(`QUERYMIND_API_PLAN`):

| Model | Free plan | Paid plan |
|---|---:|---:|
| Gemini | 6 | 12 |
| Groq | 2 (the free tier allows about 8,000 tokens per minute) | 10 |
| Other models | 5 | 5 |

The server caps a conversation at 20 questions and 12,000 characters, dropping the oldest questions first.

<img src="docs/images/clarify.jpg" width="900"
     alt="QueryMind asking whether revenue means gross revenue or net revenue, with each definition">

Build it once (requires Node.js 22.22+, 24.15+ or 26+), then start the server, which serves the app and the API
together:

```bash
cd frontend && npm ci && npm run build && cd ..
querymind serve                  # open http://127.0.0.1:8000
```

For frontend development, run `querymind serve` and, in `frontend/`, `npm run dev`: the development server
reloads on every change and forwards `/api` requests to port 8000. `npm test` runs the frontend tests.

## Your own data

*Add database* in the sidebar turns files into a database you can ask questions about:

| Upload | Becomes |
|---|---|
| One SQLite file (`.sqlite`, `.sqlite3`, `.db`) | The same database, after SQLite's integrity check, copied without deleted leftovers |
| CSV or TSV files | One table per file. The delimiter is detected; UTF-8 and Latin-1 are read |
| Excel workbooks (`.xlsx`, `.xlsm`) | One table per sheet that has data |

Table and column names come from the file names, sheet names and header rows. Columns of whole numbers become
`INTEGER`, columns of numbers `REAL`, and everything else `TEXT`; values with leading zeros, such as postcodes,
stay text, and Excel dates are stored as `YYYY-MM-DD`. Views and triggers inside an uploaded SQLite file
cannot call functions SQLite considers unsafe for untrusted files.

**Description and definitions:** when a database is added, the model reads its schema and a few rows and
writes a short description, example questions, notes on columns whose meaning is not obvious, and definitions
of business terms, then saves them. Measures such as revenue, units sold, spend and profit get a formula and
the everyday words people use for them ("sales", "sold", "spent"), so every question about them uses the same
calculation. Status columns whose values mark rows that did not go through ("Cancelled", "Failed") get a note
saying to leave those rows out of totals. When an upload's dates end more than 30 days ago, its last date
becomes the date relative questions are answered for, so "last month" means the data's last month. The model
also guesses the currency of the money amounts (INR, USD...), which summaries, tables and charts then show. It
uses your own key when you have set one, otherwise the site's, once per database; without the model, the
description names the tables. Correct the description, a definition, the currency or the date for relative
questions in the *Schema* window, or write them again with *Regenerate description* in the database's ⋯ menu
(definitions you wrote are kept). They work exactly like a [`.docs.toml` file](#schema-notes-and-glossary).

**Privacy:** only the person who added a database can see or ask about it. Deleting it removes the file, its
notes, its chats and its verified queries. When sign-in is on, questions about your own databases use your
own API key; the free demo covers the shared databases.

**Limits and storage:**

| Variable | Default | Description |
|---|---|---|
| `QUERYMIND_MAX_UPLOAD_MB` | `50` | Largest upload |
| `QUERYMIND_MAX_DATABASES` | `10` | Databases each person can keep |
| `QUERYMIND_MAX_STORAGE_MB` | `200` | Total size of each person's databases |
| `QUERYMIND_STORAGE` | `local` | `local` keeps files in `data/uploads`; `s3` uses S3-compatible storage |

An Excel workbook is a zip file, so a small one can unpack to gigabytes: workbooks that would unpack to more
than 2 GB, or to more than 128 MB of text, are refused before they are read. Converting an upload stops as
soon as the database outgrows its owner's remaining storage.

With `QUERYMIND_STORAGE=s3`, files are kept in a bucket on [Cloudflare R2](https://developers.cloudflare.com/r2/),
[Backblaze B2](https://www.backblaze.com/cloud-storage) or Amazon S3, and queries run on a local copy that
is downloaded again whenever it is missing:

```ini
QUERYMIND_STORAGE=s3
QUERYMIND_S3_BUCKET=querymind-uploads
QUERYMIND_S3_ENDPOINT=https://<account id>.r2.cloudflarestorage.com
QUERYMIND_S3_ACCESS_KEY_ID=...
QUERYMIND_S3_SECRET_ACCESS_KEY=...
QUERYMIND_S3_REGION=auto              # optional
```

## Connect a live database

*Add database → Connect* asks questions of a running **MySQL** (or MariaDB) or **PostgreSQL** database. Enter
the host, port, database, user and password (and the schema, for PostgreSQL; `public` by default), press *Test
connection* to see the server version and the tables found, then *Connect*. Everything else works as for
uploaded data: description and definitions, verified queries, export (CSV, Excel, JSON, SQLite), rename and
delete. *Edit connection* in its ⋯ menu changes the details; the saved password stays unless you type a new one.

**Use a read-only user.** QueryMind only reads (see [Execution sandbox](#execution-sandbox)), and *Test
connection* warns when the user can change data, but a user without write access is the safest choice:

```sql
-- MySQL
CREATE USER 'querymind'@'%' IDENTIFIED BY '...';
GRANT SELECT ON shop.* TO 'querymind'@'%';

-- PostgreSQL
CREATE ROLE querymind LOGIN PASSWORD '...';
GRANT USAGE ON SCHEMA public TO querymind;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO querymind;
```

**Encryption:** *Encrypted* (the default) uses TLS without checking the certificate, *Encrypted, verify
certificate* also checks it against the host name, and *Not encrypted* is for databases on your own machine.
Checking the certificate still connects to the address the network check approved (below).

**Structure and values:** tables, columns and keys are read from the server's catalog, again every 10 minutes
while the database is in use or whenever you choose *Refresh tables* in its ⋯ menu. Row counts come from the
server's statistics, so they are estimates. Values for matching names in questions are sampled from the first
50,000 rows of each text column, with a short time limit per column.

**Network access:** when self-hosting, connections may reach `localhost` and your local network. When sign-in is
on, every address a host name resolves to must be public, so the server cannot be used to reach its own
private network or a cloud metadata service. The connection is always made to the address that was checked,
so a DNS answer that changes in between cannot redirect it.

**Passwords** are encrypted in the app database and never sent back to the browser. Changing a connection
without typing a password keeps the saved one.

| Variable | Default | Description |
|---|---|---|
| `QUERYMIND_CREDENTIALS_KEY` | generated | The key that encrypts saved passwords. Required with sign-in on; when self-hosting it is created once in `data/credentials.key` (keep it with the app database) |
| `QUERYMIND_ALLOW_PRIVATE_DATABASES` | on without sign-in, off with it | Whether connections may reach private network addresses |

Create a key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Connected databases count toward `QUERYMIND_MAX_DATABASES` together with uploads, and with sign-in on,
questions about them use the person's own API key.

## Accounts and your own API keys

By default QueryMind runs for one person: everything belongs to a built-in local user and nobody signs in.
To host it for other people, turn on sign-in.

```ini
QUERYMIND_AUTH=on
QUERYMIND_SESSION_SECRET=...          # python -c "import secrets; print(secrets.token_urlsafe(48))"
QUERYMIND_PUBLIC_URL=https://querymind.example.com
GOOGLE_CLIENT_ID=...                  # and/or GITHUB_CLIENT_ID / GITHUB_CLIENT_SECRET
GOOGLE_CLIENT_SECRET=...
QUERYMIND_APP_DB=postgresql+psycopg://user:password@host/dbname?sslmode=require
```

**Sign-in** uses OAuth: people sign in on Google's or GitHub's own page, and QueryMind receives their
verified email and name, never a password. Create the OAuth apps once:

- **Google:** in [Google Cloud Console](https://console.cloud.google.com/apis/credentials), configure the
  OAuth consent screen, then create an *OAuth client ID* of type *Web application* with the authorized
  redirect URI `<QUERYMIND_PUBLIC_URL>/auth/google/callback`.
- **GitHub:** in *Settings → Developer settings → OAuth Apps*, create an app with the authorization callback
  URL `<QUERYMIND_PUBLIC_URL>/auth/github/callback`.

For local testing, use `http://localhost:8000` as the public URL in both.

**Privacy:** each account's chats, verified queries and feedback are visible only to that account, and
*Settings → Account → Delete account* removes all of them. A Google and a GitHub sign-in with the same
verified email share one account. The session cookie is signed, inaccessible to page scripts, and sent only
over HTTPS when the public URL uses HTTPS. A server with sign-in on keeps no model replies, so deleting an
account or a database leaves none behind, and each account keeps up to 1,000 chats.

**Your own API key:** in *Settings → Model and API key*, people choose Gemini, Groq, OpenAI or Anthropic,
paste a key and press *Check key*, which lists the models the key can use. The key stays in their browser:
it is sent with their own questions in request headers (`X-QueryMind-Key`, `X-QueryMind-Model`) and is
never stored, cached, logged or included in error messages on the server.

**Free demo:** signed-in people without their own key can ask a few questions a day on the server's key:
`QUERYMIND_DEMO_DAILY_LIMIT` per person (default 10) and `QUERYMIND_DEMO_GLOBAL_LIMIT` for everyone
together (default 100), which keeps the server's own quota safe.

**App database:** accounts, chats, verified queries and demo usage are stored in SQLite by default and in
any Postgres when `QUERYMIND_APP_DB` points to one (for example a free [Neon](https://neon.com) database).
Tables are created on first start.

**Limits and privacy page:** with sign-in on, each visitor gets 20 sign-in attempts, 20 connection tests,
60 questions, 60 exports and ratings, and 20 key checks per 10 minutes, plus 20 uploads or note drafts per
hour; beyond that the API answers 429. Request bodies are limited to 4 MB (uploads have their own limit).
Error messages never include the server's keys or details of its own storage, such as database hosts or file
paths; those go to the server's log. `/privacy`
describes what the site stores and sends, with the contact address from `QUERYMIND_CONTACT_EMAIL`; it is
linked from the sign-in screen and Settings. Every response carries security headers (a
Content-Security-Policy, `nosniff`, a referrer policy, and HSTS over HTTPS).

## Docker

```bash
docker compose up --build                                # web app and API on http://127.0.0.1:8000
docker compose run --rm querymind verified list          # any querymind command
docker compose run --rm querymind bird download          # benchmark data, kept in the volume
```

The image serves the web app and the API from one container. Keys come from `.env`; databases, verified
queries and caches live in the `querymind-data` volume. The demo database and the local embedding model are
part of the image, so a fresh start neither rebuilds the database nor waits for a download. The container
listens on `$PORT` when set (default 8000); the port is published on `127.0.0.1` only.

## Deploy to Google Cloud Run

Cloud Run runs the same image on demand, with HTTPS and an address like `https://querymind-….run.app`,
and stops it when nobody is using it. Its disk is temporary, so everything that must last goes elsewhere:
accounts and chats in Postgres (for example [Neon](https://neon.com)), uploaded files in S3-compatible
storage (for example [Cloudflare R2](https://developers.cloudflare.com/r2/)). What the server keeps on its
own disk is a cache that rebuilds itself.

You need a Google Cloud project with billing turned on, the
[gcloud CLI](https://cloud.google.com/sdk/docs/install), a Postgres URL, a storage bucket with an access key,
and the Google and/or GitHub OAuth apps described above.

**1. Turn on the services and store the secrets** in Secret Manager. The session secret and the credentials
key are generated straight into it, so they never appear on screen:

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com
python -c "import secrets; print(secrets.token_urlsafe(48), end='')" \
  | gcloud secrets create querymind-session-secret --data-file=-
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode(), end='')" \
  | gcloud secrets create querymind-credentials-key --data-file=-
```

Create the others the same way, or in the console under *Security → Secret Manager*:
`querymind-app-db` (the Postgres URL), `querymind-google-api-key`, `querymind-s3-access-key-id`,
`querymind-s3-secret-access-key`, `querymind-google-client-secret` and `querymind-github-client-secret`.
Keep a copy of the credentials key somewhere safe: without it, saved database passwords cannot be read.

Then let the service read them (Cloud Run runs as the project's default compute service account):

```bash
PROJECT_NUMBER=$(gcloud projects describe "$(gcloud config get-value project)" --format='value(projectNumber)')
gcloud projects add-iam-policy-binding "$(gcloud config get-value project)" \
  --member="serviceAccount:${PROJECT_NUMBER}-compute@developer.gserviceaccount.com" \
  --role=roles/secretmanager.secretAccessor
```

**2. Build and deploy** from the repository folder:

```bash
gcloud run deploy querymind --source . --region us-central1 --allow-unauthenticated \
  --memory 1Gi --cpu 1 --min-instances 0 --max-instances 2 --concurrency 20 --timeout 300 --cpu-boost \
  --set-env-vars "QUERYMIND_AUTH=on,QUERYMIND_TRUST_PROXY=on,QUERYMIND_STORAGE=s3,\
QUERYMIND_S3_BUCKET=<bucket>,QUERYMIND_S3_ENDPOINT=<endpoint>,\
GOOGLE_CLIENT_ID=<id>,GITHUB_CLIENT_ID=<id>,QUERYMIND_CONTACT_EMAIL=<address>" \
  --set-secrets "QUERYMIND_SESSION_SECRET=querymind-session-secret:latest,\
QUERYMIND_CREDENTIALS_KEY=querymind-credentials-key:latest,QUERYMIND_APP_DB=querymind-app-db:latest,\
GOOGLE_API_KEY=querymind-google-api-key:latest,\
QUERYMIND_S3_ACCESS_KEY_ID=querymind-s3-access-key-id:latest,\
QUERYMIND_S3_SECRET_ACCESS_KEY=querymind-s3-secret-access-key:latest,\
GOOGLE_CLIENT_SECRET=querymind-google-client-secret:latest,\
GITHUB_CLIENT_SECRET=querymind-github-client-secret:latest"
```

**3. Set the public address** that the deploy printed, and add
`<address>/auth/google/callback` and `<address>/auth/github/callback` to the OAuth apps:

```bash
gcloud run services update querymind --region us-central1 \
  --update-env-vars QUERYMIND_PUBLIC_URL=https://querymind-….run.app
```

`--max-instances` caps the cost, and with `--min-instances 0` the first visit after a quiet period waits
while the container starts; `--min-instances 1` removes that wait, at the cost of one instance kept running.

**4. Later deploys** build the current code and keep every setting and secret. Leave out `--set-env-vars`
and `--set-secrets`: they replace the whole list, so anything not repeated (such as `QUERYMIND_PUBLIC_URL`)
would be removed. Use the region the service runs in:

```bash
gcloud run deploy querymind --source . --region us-central1
```

To change one setting, use `--update-env-vars` or `--update-secrets`, which keep the rest:

```bash
gcloud run services update querymind --region us-central1 --update-env-vars QUERYMIND_DEMO_DAILY_LIMIT=20
```

Each deploy creates a new revision and keeps the earlier ones, so going back is one command (the revision
names are listed by `gcloud run revisions list --service querymind --region us-central1`):

```bash
gcloud run services update-traffic querymind --region us-central1 --to-revisions <revision>=100
```

**Running it:** Cloud Run keeps the logs and request metrics. `/api/health` suits an uptime check. Neon
can restore the database to an earlier point in time, and the uploaded files sit in the bucket.

## HTTP API

```bash
querymind serve                          # the demo database on http://127.0.0.1:8000
querymind serve --db sales.sqlite --db hr.sqlite --port 9000
```

Interactive documentation for every endpoint is served at `/docs`. Databases are fixed when the server
starts and are addressed by file name (`sales.sqlite` is `sales`), so a request can never make the server open
another file. The server listens on `127.0.0.1` unless `--host` says otherwise. Without sign-in it answers
only requests addressed to `localhost`, `127.0.0.1` or the host of `QUERYMIND_PUBLIC_URL`, plus any listed in
`QUERYMIND_ALLOWED_HOSTS`, so another website cannot reach it by pointing its own name at your machine
(DNS rebinding).

| Method and path | Purpose |
|---|---|
| `GET /api/health` | Status, models and databases |
| `GET /api/databases` | The shared databases, then the ones you added |
| `POST /api/databases` | Add a database: multipart `files` (one SQLite file, or CSV/TSV/Excel files) and an optional `name` |
| `POST /api/databases/connect/test`, `POST /api/databases/connect` | Check a MySQL or PostgreSQL connection; save it as a new database |
| `GET/PUT /api/databases/{id}/connection`, `POST .../connection/test` | A connection's details (never the password); change them; check changes first |
| `POST /api/databases/{id}/refresh` | Read a connected database's tables and columns again |
| `PATCH /api/databases/{id}`, `DELETE /api/databases/{id}` | Rename or delete a database you added |
| `GET/PUT /api/databases/{id}/notes` | Its description, table and column notes, glossary and example questions |
| `POST /api/databases/{id}/notes/draft` | A first draft of the notes from the model (not saved) |
| `POST /api/databases/{id}/describe` | Writes and saves the description, example questions, column notes and definitions, keeping definitions already written |
| `GET /api/schema/{database}` | Tables, row counts, columns, notes, foreign keys and glossary |
| `POST /api/ask` | Answer a question, ask a clarifying question, or decline |
| `POST /api/ask/stream` | The same, as server-sent events: a `step` event as each step starts, then one `result` (or `error`), then `explanation`, and `title` when `"title": true` asks for a short chat title |
| `POST /api/export` | The full result of a read-only query as CSV, Excel, JSON or SQLite (`"format"`, up to 100,000 rows) |
| `POST /api/refine` | After an unsatisfying answer: one clarifying question whose choices are changes to make |
| `POST /api/follow-ups` | Up to three questions to ask next about an answer |
| `POST /api/feedback` | `"up"` saves the answer as a verified query (after checking the SQL); `"down"` is logged |
| `GET /api/verified`, `DELETE /api/verified/{id}` | List or remove verified queries |
| `GET /api/choices`, `POST /api/choices`, `DELETE /api/choices/{id}` | Saved choices: list them (all databases, or `?database=`), save what an ambiguous glossary term means in a database (`database`, `term`, `choice`, which must be one of the term's options), or forget one. A clarifying question about a glossary term names it in `clarification.term`, and an answer lists the saved choices it used in `saved_choices` |
| `GET /api/chats`, `GET/PUT/PATCH/DELETE /api/chats/{id}` | The signed-in person's saved chats (PATCH renames or pins one) |
| `GET /api/chats/export`, `DELETE /api/chats` | Every chat with its turns, for download; or delete them all |
| `POST/DELETE /api/chats/{id}/share` | Share a chat as a read-only link (`/shared/{token}`), or stop sharing it |
| `GET /api/shared/{token}` | A shared chat, for anyone signed in: title, database, date and its questions and answers |
| `GET /api/me` | Whether sign-in is on, who is signed in, and the free demo allowance |
| `GET /api/providers`, `POST /api/models` | Providers for your own key; check a key by listing its models |
| `GET /api/account` | How the signed-in account signs in, since when, and its databases, storage and free questions left |
| `DELETE /api/account` | Delete the signed-in account and everything it owns |

With sign-in on, every endpoint except `/api/health` and `/api/me` needs a signed-in session (sign in at
`/auth/google/login` or `/auth/github/login`). To use your own model, send `X-QueryMind-Key` and
`X-QueryMind-Model` (`provider:model`) with `/api/ask`. Databases you added are addressed by their `id`.
Without sign-in, everyone using the server is the same local user, so chats and saved choices are shared
between them.

```console
$ curl -s localhost:8000/api/ask -H 'Content-Type: application/json' \
    -d '{"question": "How many orders were placed in each sales channel in 2025?"}'
{
  "status": "answered",
  "sql": "SELECT sales_channel, COUNT(*) AS order_count FROM orders WHERE ...",
  "columns": ["sales_channel", "order_count"],
  "rows": [["marketplace", 1414], ["mobile_app", 3415], ["web", 4773]],
  "chart": {"type": "bar", "x": "sales_channel", "y": ["order_count"]},
  "explanation": {"summary": "In 2025, there were 1,414 orders from the marketplace ...", "steps": [...],
                  "assumptions": ["The date filter includes orders on both 2025-01-01 and 2025-12-31."]},
  "checks_passed": true,
  "verified": false,
  "warnings": [],
  ...
}
```

`status` is `answered`, `clarify` (with a `clarification` holding the question and its options; send the
chosen option back in `clarifications`) or `declined` (with a `message` saying why). For a follow-up, send the
earlier questions of the conversation in `history` (each with its `question`, `sql`, `columns`, up to five
`rows`, `row_count` and `summary`); the answer's `interpreted_question` is the follow-up rewritten to stand on
its own. `checks_passed` is
false when no query passed every check and the answer is a best attempt. The suggested `chart` comes from the
shape of the result: one number is a metric, dates with numbers a line chart, and up to 30 categories with
numbers a bar chart. A quota error from the model returns HTTP 429.

When the primary model runs out of quota, requests go to `QUERYMIND_FALLBACK_MODEL` immediately, and the
primary is skipped for five minutes instead of being retried on every request. When the last model in line is
rate-limited or briefly unavailable (500, 503, overloaded), it is asked again after 2, 5 and 10 seconds (shown
as a progress step) before the error is returned; a used-up daily quota is returned at once. The model clients
make no retries of their own.

## Demo database

QueryMind ships with a generator for a realistic, fully synthetic retail database: a fictional online
store with two years of history (October 2024 – September 2026).

```bash
querymind demo-db          # writes data/retail.sqlite and its glossary, data/retail.docs.toml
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
querymind eval --suite smoke         # answer / clarify / decline behaviour on the demo database
querymind eval --suite traps         # queries that run fine but repeat or leave out rows
querymind eval --no-join-check       # any suite without the join check, to measure what it adds
```

Each part of the agent can be switched off, so its contribution can be measured on its own:

| System | Schema shown to the model | Checks and retries |
|---|---|---|
| `baseline` | Full schema | None: one model call |
| `rag` | Retrieved tables | None: one model call |
| `critic` | Full schema | Static check, execution, join check, LLM review; up to 3 attempts |
| `agent` | Retrieved tables (full schema on a retry) | Static check, execution, join check, LLM review; up to 3 attempts |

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
| `rag` | 26.0% (13/50) | 96% | −0.48 | 96% | 1.00 |
| `critic` | **46.0% (23/50)** | 100% | **−0.08** | 100% | 1.30 |
| `agent` | **46.0% (23/50)** | 100% | **−0.08** | 96% | 1.42 |
| `agent --no-join-check` | 38.0% (19/50) | 100% | −0.24 | 96% | 1.34 |

The checks and retries do the work: the Critic loop answers 18 points more questions correctly than the
single-call baseline, with or without retrieval. The join check accounts for 8 of those points: it sent back
4 queries whose sum, average or key count ran over a join that repeated rows, each was fixed on the next
attempt, and no other answer changed. Retrieval neither helps nor hurts accuracy here, because
BIRD's schemas are small (3 to 13 tables) and the full schema already fits in the prompt; it is there for
larger databases, where sending every table would crowd the prompt. Each question is worth 2 points, and Gemini 3 models do not support fixed
sampling, so individual questions can change between runs; the response cache makes any given run exactly
reproducible.

The free Gemini tier allows 500 requests per model per day. A full `agent` run uses about 130 of them, and
a run that hits the limit can be resumed the next day: finished questions come from the cache.

### Behaviour test

BIRD contains only answerable questions, so a hand-written set of 24 questions on the demo database
([`smoke_retail.json`](src/querymind/data/smoke_retail.json)) checks the other behaviours:

- 15 should be answered, each with a reference query. 4 of them are follow-ups that only make sense after an
  earlier question ("and in 2026?", "show them separately, with the profit").
- 4 are ambiguous and should get a clarifying question; two of them are then answered with the reference
  result once the clarification is given. One is a follow-up that says "filter out the ones who shopped
  again", which can mean keep only them or remove them.
- 4 should be declined: 3 ask for data the database does not have, and 1 asks to delete data.
- 1 asks how an earlier answer was worked out and should be explained, not declined.

| Expected behaviour | Passed |
|---|---:|
| Answer correctly, including follow-ups | 15 / 15 |
| Ask a clarifying question (then answer correctly) | 4 / 4 |
| Decline: the data does not exist, or the request would change data | 4 / 4 |
| Explain how an earlier answer was worked out | 1 / 1 |

Results here are compared leniently (numbers rounded to two decimals, a fraction equal to the same
percentage, extra columns allowed), since the test is about behaviour; BIRD uses the strict comparison.

### Trap questions

A third set of 21 questions on the demo database
([`traps_retail.json`](src/querymind/data/traps_retail.json)) targets queries that run fine and answer
wrongly. Each has a correct query and, for most, the plausible wrong one:

- 9 where a join repeats the rows a total or count adds up (fan-out), 2 of them through two one-to-many
  joins at once;
- 8 where rows are left out without a word: empty values skipped by an average or dropped by `<>` and
  `NOT IN`, and rows an inner join drops for lack of a match;
- 4 joins that look risky but repeat nothing, to catch false alarms.

The checks on their own, run on the wrong and correct queries without a model
(`querymind eval --suite traps --detector-only`):

| | Duplicate-row warning | Join check and receipt |
|---|---:|---:|
| Wrong queries that repeat rows, caught | 0 / 9 | 8 / 9 |
| Correct queries flagged by mistake | 0 / 21 | 0 / 21 |
| Queries that leave rows out, named on the receipt | 0 / 8 | 8 / 8 |

The one miss is a `COUNT(*)`: it counts rows at a level only the question decides, so instead of being
flagged, the receipt says what it counts ("one row per order_items row").

The agent answering each question, with `gemini-3.5-flash-lite`:

| | Without the join check | With it |
|---|---:|---:|
| Correct answers | 17 / 21 | 20 / 21 |
| Wrong, with no warning | 4 | 1 |
| Wrong, with no warning and not named on the receipt | – | 0 |

All three fan-out answers the model got wrong were sent back by the join check and corrected. The remaining
wrong answer filters refunds by order date as well as return date, and its receipt lists both filters and
the rows the joins leave out.

## Development

```bash
pip install -e ".[dev]"
pytest                     # offline test suite; no API key needed
QUERYMIND_TEST_MYSQL_URL=mysql+pymysql://root@127.0.0.1/ pytest   # also against a real MySQL
pytest -m live             # tests that call the configured model
ruff check . && ruff format --check .
cd frontend && npm test    # frontend tests
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for how the code is organised and how to propose a change.

## License

Released under the [MIT License](LICENSE). The BIRD benchmark is not bundled with this repository; it is
downloaded separately and is licensed CC BY-SA 4.0 by its authors.
