"""Text-to-SQL pipelines.

The baseline writes SQL in a single model call, with no checks or retries.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from langchain_core.language_models import LanguageModelInput
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from querymind.schema import Schema, load_schema, render_schema


@dataclass(frozen=True)
class Prediction:
    sql: str | None
    abstained: bool = False
    attempts: int = 1
    error: str | None = None  # why no SQL was produced
    latency_s: float = 0.0


class TextToSQL(Protocol):
    name: str

    def predict(self, question: str, db_path: Path, evidence: str = "") -> Prediction: ...


class ChatModel(Protocol):
    def invoke(self, messages: LanguageModelInput) -> AIMessage: ...


_FENCE = re.compile(r"```[ \t]*([A-Za-z]*)[^\n]*\n(.*?)```", re.DOTALL)
_LEADING_TAG = re.compile(r"\Asql[ \t]*\n", re.IGNORECASE)  # models sometimes repeat the tag
_SQL_START = re.compile(r"^\s*(SELECT|WITH)\b", re.IGNORECASE)


def extract_sql(text: str) -> str | None:
    """Pull the SQL query out of a model reply (a fenced block, or a bare SELECT/WITH)."""
    blocks = _FENCE.findall(text)
    sql_blocks = [body for lang, body in blocks if lang.lower() == "sql"]
    candidates = sql_blocks or [body for _, body in blocks]
    if candidates:
        sql = candidates[-1]
    elif _SQL_START.match(text):
        sql = text
    else:
        return None
    sql = _LEADING_TAG.sub("", sql.strip()).rstrip(";").strip()
    return sql or None


SYSTEM_PROMPT = """\
You are an expert data analyst who writes SQLite queries.

Rules:
- Write exactly one SQLite SELECT statement that answers the question.
- Use only the tables and columns shown in the schema. Put names that contain spaces or special \
characters in double quotes.
- Return only the columns the question asks for, in the order it asks for them.
- Reply with the query in a ```sql code block and nothing else."""


def build_messages(
    question: str, schema_text: str, evidence: str = ""
) -> list[SystemMessage | HumanMessage]:
    parts = [f"Database schema:\n{schema_text}"]
    if evidence.strip():
        parts.append(f"Hints:\n{evidence.strip()}")
    parts.append(f"Question: {question.strip()}")
    return [SystemMessage(SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]


class BaselinePipeline:
    """Full schema in the prompt, one model call, no validation or retries."""

    name = "baseline"

    def __init__(self, llm: ChatModel) -> None:
        self.llm = llm
        self._schemas: dict[Path, Schema] = {}

    def schema_for(self, db_path: Path) -> Schema:
        key = db_path.resolve()
        if key not in self._schemas:
            self._schemas[key] = load_schema(db_path)
        return self._schemas[key]

    def predict(self, question: str, db_path: Path, evidence: str = "") -> Prediction:
        started = time.perf_counter()
        schema_text = render_schema(self.schema_for(db_path))
        reply = self.llm.invoke(build_messages(question, schema_text, evidence))
        sql = extract_sql(reply.text)
        return Prediction(
            sql=sql,
            error=None if sql else "the model reply contained no SQL query",
            latency_s=time.perf_counter() - started,
        )
