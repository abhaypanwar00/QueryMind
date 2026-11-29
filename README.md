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

## Configuration

QueryMind reads its settings from a `.env` file in the project root. Create it from the template:

```bash
cp keys.example.env .env
```

| Variable | Required | Description |
|---|---|---|
| `GOOGLE_API_KEY` | Yes, for Gemini models | Free key from [Google AI Studio](https://aistudio.google.com) |
| `GROQ_API_KEY` | No | Free key from [GroqCloud](https://console.groq.com) |
| `QUERYMIND_PRIMARY_MODEL` | Yes | Model in `provider:model` form, e.g. `google_genai:gemini-flash-lite-latest` |
| `QUERYMIND_FALLBACK_MODEL` | No | Used when the primary model is rate-limited, e.g. `groq:openai/gpt-oss-120b` |

## License

Released under the [MIT License](LICENSE). The BIRD benchmark is not bundled with this repository; it is
downloaded separately and is licensed CC BY-SA 4.0 by its authors.
