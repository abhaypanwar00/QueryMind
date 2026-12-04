"""Explain an answer to a business user: a short summary, the steps, and the assumptions made."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from querymind.dates import dates_section
from querymind.docs import GlossaryTerm
from querymind.pipeline import DEFINITIONS_HEADING
from querymind.sandbox import QueryResult, format_table

EXPLAIN_ROWS = 50

EXPLAIN_SYSTEM_PROMPT = """\
You explain the answer to a question about a database to a business user who does not read SQL.

- summary: answer the question in one or two sentences, using the numbers in the result. Never \
invent numbers that are not in the result. For the highest, lowest or total of a column, use the \
column summary, which covers every row shown; do not work them out yourself.
- If the result is partial (only its first rows are shown to you), the person still sees the \
whole result as a table: describe what kind of rows it lists and, when the full row count is \
given, how many there are. Never say how many rows you were shown, and never describe the rows \
shown as complete: no "all", "every", overall highest, lowest or total.
- If the result has no rows, say plainly that nothing matched the question.
- Write numbers with thousands separators and at most two decimals (14,806,922.35, never \
14806922.35). Money gets the currency given below, when one is; never add a currency symbol ($, € \
or any other) that is not given.
- If the question or the result covers a period that the data includes only partly (see the dates \
covered, for example a year that ends before the data does), say so in the summary.
- title: a 3 to 6 word name for the result, like a table caption (for example "Net revenue \
by month, 2025" or "Top 10 customers by spend"). No full stop.
- steps: two to five short plain-English steps describing what the query does (which records it \
uses, how it filters, joins and calculates). Avoid SQL terms.
- assumptions: each interpretation the query makes that the question did not state, such as \
the exact date range of "last quarter", which orders count, or how ties and missing values are \
handled. Leave it empty if there are none."""


class ExplanationModel(BaseModel):
    summary: str = Field(description="one or two sentences answering the question")
    title: str = Field(default="", description="a 3 to 6 word name for the result")
    steps: list[str] = Field(default_factory=list, description="plain-English steps")
    assumptions: list[str] = Field(default_factory=list, description="unstated interpretations")


@dataclass(frozen=True)
class Explanation:
    summary: str
    steps: tuple[str, ...]
    assumptions: tuple[str, ...]
    title: str = ""


# Symbols for the common currencies; any other is written with its code ("CHF 1,200.00").
SYMBOLS = {
    "USD": "$",
    "EUR": "€",
    "GBP": "£",
    "INR": "₹",
    "JPY": "¥",
    "CNY": "¥",
    "KRW": "₩",
    "AUD": "A$",
    "CAD": "C$",
    "NZD": "NZ$",
    "HKD": "HK$",
    "SGD": "S$",
    "MXN": "MX$",
    "BRL": "R$",
    "RUB": "₽",
    "TRY": "₺",
    "ILS": "₪",
    "NGN": "₦",
    "PHP": "₱",
    "THB": "฿",
    "VND": "₫",
}


def money_section(currency: str) -> str:
    """How to write money amounts in `currency` (an ISO 4217 code)."""
    symbol = SYMBOLS.get(currency)
    if symbol:
        return f"Money in this data is in {currency} ({symbol}): write amounts as {symbol}1,234.50."
    return f"Money in this data is in {currency}: write amounts as {currency} 1,234.50."


def _number(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def column_summary(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    """Lowest, highest and total of each numeric column, labelled by the first text column.

    Models misread long tables ("the highest month was October" when it was December), so the
    extremes are worked out here and handed over.
    """
    if len(rows) < 2:
        return ""
    numeric = [
        i
        for i in range(len(columns))
        if any(row[i] is not None for row in rows)
        and all(row[i] is None or _is_number(row[i]) for row in rows)
    ]
    label = next((i for i in range(len(columns)) if i not in numeric), None)

    def name(row_index: int) -> str:
        if label is None:
            return f"row {row_index + 1}"
        return str(rows[row_index][label])

    lines = []
    for i in numeric:
        if i == label:
            continue
        values = [(row[i], n) for n, row in enumerate(rows) if row[i] is not None]
        low, high = min(values), max(values)
        total = sum(v for v, _ in values)
        lines.append(
            f"- {columns[i]}: lowest: {name(low[1])} = {_number(low[0])}; "
            f"highest: {name(high[1])} = {_number(high[0])}; total: {_number(total)}"
        )
    return "\n".join(lines)


def _preview(result: QueryResult, total_rows: int | None = None) -> str:
    if not result.rows:
        return "The query returned no rows."
    rows = result.rows[:EXPLAIN_ROWS]
    partial = result.truncated or len(result.rows) > EXPLAIN_ROWS
    text = format_table(result.columns, rows)
    if partial:
        total = f" The full result has {total_rows:,} rows." if total_rows else ""
        text = (
            f"(The first {len(rows)} rows only; the query returned more. This is not the whole "
            f"result.{total})\n{text}\n(more rows not shown)"
        )
    summary = column_summary(result.columns, rows)
    if summary:
        scope = f"the first {len(rows)} rows" if partial else "every row"
        text += f"\n\nColumn summary ({scope}):\n{summary}"
    return text


def build_explain_messages(
    question: str,
    sql: str,
    result: QueryResult,
    glossary: str = "",
    today: date | None = None,
    coverage: str = "",
    total_rows: int | None = None,
    currency: str = "",
) -> list[SystemMessage | HumanMessage]:
    parts = []
    if glossary.strip():
        parts.append(f"{DEFINITIONS_HEADING}:\n{glossary.strip()}")
    if currency:
        parts.append(money_section(currency))
    if today is not None:
        parts.append(dates_section(today))
    if coverage.strip():
        parts.append(f"Dates covered by the data:\n{coverage.strip()}")
    parts += [
        f"Question: {question}",
        f"Query:\n```sql\n{sql}\n```",
        f"Result:\n{_preview(result, total_rows)}",
    ]
    return [SystemMessage(EXPLAIN_SYSTEM_PROMPT), HumanMessage("\n\n".join(parts))]


def with_definitions(explanation: Explanation, terms: Sequence[GlossaryTerm]) -> Explanation:
    """`explanation` with each business definition the question used listed first among its
    assumptions, so an answer always says which meaning of "revenue" or "return rate" it took."""
    used = tuple(
        f'Definition used for "{term.term}": {term.definition}'
        for term in terms
        if not term.ambiguous and term.definition
    )
    rest = tuple(a for a in explanation.assumptions if a not in used)
    return replace(explanation, assumptions=(*used, *rest)) if used else explanation


def parse_explanation(raw: Any) -> Explanation | None:
    if isinstance(raw, dict):
        raw = ExplanationModel.model_validate(raw)
    if not isinstance(raw, ExplanationModel) or not raw.summary.strip():
        return None

    def tidy(text: str) -> str:
        return " ".join(text.split())  # also turns no-break and narrow spaces into plain ones

    def clean(items: list[str]) -> tuple[str, ...]:
        return tuple(tidy(i) for i in items if i.strip())

    title = tidy(raw.title).rstrip(".")
    return Explanation(tidy(raw.summary), clean(raw.steps), clean(raw.assumptions), title)
