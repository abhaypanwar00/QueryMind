"""Status columns whose values mark rows that did not go through: cancelled orders, failed payments.

A total over orders that keeps the cancelled ones, or over payment attempts that keeps the failed
ones, runs without error and looks plausible, yet it is wrong for nearly every business question.
This module finds such columns once per database. The draft notes then describe them, and the status
check (`querymind.status_check`) uses them to catch a sum that forgets to leave those rows out.

A column qualifies when its name reads like a status (status, state, result, outcome), it holds a
handful of short text values, at least one of which says the row did not happen (cancelled, failed,
void, declined, rejected, abandoned, reversed, refunded...), and at least one of which does not:
a table where every row is a cancellation has nothing to leave out.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from querymind.engines import Database, as_database
from querymind.schema import Schema

MAX_VALUES = 50  # more distinct values than this is free text, not a status code
MAX_VALUE_LENGTH = 40
_STATUS_NAME = re.compile(r"(status|state|result|outcome)$", re.I)
_NON_EVENT = re.compile(
    r"cancel|fail|void|declin|reject|abandon|revers|refund|bounce|invalid|expired|error", re.I
)


@dataclass(frozen=True)
class NonEventColumn:
    table: str
    column: str
    non_events: tuple[str, ...]  # values whose rows did not go through
    others: tuple[str, ...]  # the remaining values

    @property
    def name(self) -> str:
        return f"{self.table}.{self.column}"

    def listed(self) -> str:
        """The non-event values, quoted and joined: "'Failed' or 'Refunded'"."""
        quoted = [f"'{v}'" for v in self.non_events]
        return quoted[0] if len(quoted) == 1 else f"{', '.join(quoted[:-1])} or {quoted[-1]}"

    def note(self) -> str:
        """A column note for the notes: what the values are, and which rows to leave out."""
        return (
            f"Rows marked {self.listed()} did not go through (or were reversed): leave them out "
            "of totals, averages and revenue unless the question asks for them."
        )


def find_non_event_columns(database: Database, schema: Schema) -> list[NonEventColumn]:
    """Every status-like column with values that mark rows that did not happen."""
    candidates = [
        (table.name, column.name)
        for table in schema.tables
        for column in table.columns
        if _STATUS_NAME.search(column.name)
    ]
    found = []
    with as_database(database).reader() as reader:
        for table, column in candidates:
            values = reader.distinct_values(
                table, column, MAX_VALUES + 1, text_only=True, max_length=MAX_VALUE_LENGTH
            )
            if not values or len(values) > MAX_VALUES:
                continue
            texts = sorted({str(v) for v in values})
            non_events = tuple(v for v in texts if _NON_EVENT.search(v))
            others = tuple(v for v in texts if not _NON_EVENT.search(v))
            if non_events and others:
                found.append(NonEventColumn(table, column, non_events, others))
    return found
