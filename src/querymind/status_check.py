"""The status check: does a total add up rows that never went through?

`SUM(order_items.quantity * order_items.unit_price)` over every order, cancelled ones included, or
`SUM(payments.amount)` over every payment attempt, failed ones included, runs fine and returns a
plausible number that is too high. The columns that mark such rows are found once per database
(`querymind.nonevents`); this check reads a query's shape and reports each such column that a SUM
or AVG reads past without any condition on it.

It is deliberately narrow, so it rarely speaks up without reason:
- only SUM and AVG of a numeric column count. COUNT keeps every row ("orders per store" counts
  cancelled orders too), and averages of dates or ids are not amounts;
- only tables in the same SELECT as the total count. A CTE or subquery is checked on its own;
- one step further for a SUM only: lines summed without their parent table (order_items without
  orders) count when the lines have no status of their own and the parent has one. A table with
  its own status (payments) is judged by that status alone;
- any mention of the status column anywhere in the query (a filter, a join condition, a CASE
  inside the total, a GROUP BY) counts as handling it, since the question may ask for those rows.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from sqlglot import exp

from querymind.nonevents import NonEventColumn
from querymind.schema import Schema
from querymind.shape import Aggregate, QueryShape, SelectShape, parse_shape

STATUS_ISSUE = "Rows that did not go through are counted:"
_NUMERIC_TYPE = re.compile(r"int|real|floa|doub|num|dec|money", re.I)
_ID_NAME = re.compile(r"(^|_)id$", re.I)


@dataclass(frozen=True)
class StatusFinding:
    column: NonEventColumn
    aggregate: str  # the SUM or AVG that adds those rows up, as written in the query
    via: str | None = None  # the summed table, when the status is on its parent (not joined)

    def issue(self) -> str:
        """Feedback for the generator."""
        c = self.column
        if self.via:
            return (
                f"{STATUS_ISSUE} {self.via} rows belong to {c.table}, and {c.name} marks "
                f"{c.table} that did not go through ({c.listed()}). {self.aggregate} adds up "
                f"their {self.via} rows too. Unless the question asks to include them, join "
                f"{c.table} and leave them out with a condition on {c.name}."
            )
        return (
            f"{STATUS_ISSUE} {c.name} marks rows that did not go through ({c.listed()}), and "
            f"{self.aggregate} adds them up too. Unless the question asks to include them, leave "
            f"them out with a condition on {c.name}."
        )

    def warning(self) -> str:
        """For the person, when the answer keeps those rows."""
        c = self.column
        if self.via:
            return (
                f"This total includes {self.via} rows of {c.table} marked {c.listed()} ({c.name})."
            )
        return f"This total includes {c.table} rows marked {c.listed()} ({c.name})."


def unfiltered_statuses(
    sql: str, schema: Schema, columns: Sequence[NonEventColumn], dialect: str = "sqlite"
) -> list[StatusFinding]:
    """Each status column whose rows a SUM or AVG in `sql` adds up without any condition on it."""
    if not columns:
        return []
    shape = parse_shape(sql, schema, dialect)
    if shape is None:
        return []
    by_table: dict[str, list[NonEventColumn]] = {}
    for column in columns:
        by_table.setdefault(column.table.lower(), []).append(column)
    mentioned = _mentioned_columns(shape)
    findings: dict[str, StatusFinding] = {}
    for select in shape.selects:
        total = next((a for a in select.aggregates if _adds_up_amounts(a, select, schema)), None)
        if total is None:
            continue
        written = total.node.sql(dialect=dialect)
        present = {(s.table or "").lower() for s in select.sources.values()} - {""}
        for table in sorted(present):
            for column in by_table.get(table, []):
                if column.name.lower() not in findings and _unmentioned(column, mentioned):
                    findings[column.name.lower()] = StatusFinding(column, written)
        sums = [a for a in select.aggregates if a.kind == "sum"]
        for summed in sorted(_summed_tables(sums, select, schema)):
            if summed in by_table:
                continue  # a status of its own decides which of its rows count
            table = schema.table(summed)
            for fk in table.foreign_keys if table else ():
                parent = fk.ref_table.lower()
                if parent in present:
                    continue  # joined: its status was judged above
                for column in by_table.get(parent, []):
                    if column.name.lower() not in findings and _unmentioned(column, mentioned):
                        findings[column.name.lower()] = StatusFinding(
                            column, written, via=table.name if table else summed
                        )
    return list(findings.values())


def _unmentioned(column: NonEventColumn, mentioned: set[tuple[str, str]]) -> bool:
    return (column.table.lower(), column.column.lower()) not in mentioned


def _summed_tables(sums: list[Aggregate], select: SelectShape, schema: Schema) -> set[str]:
    """The tables whose numeric columns the SUMs add up."""
    tables = set()
    for aggregate in sums:
        for ref in aggregate.values:
            source = select.source_of(ref)
            if source and source.table and _is_amount(ref.column, source.table, schema):
                tables.add(source.table.lower())
    return tables


def _is_amount(column_name: str, table_name: str, schema: Schema) -> bool:
    table = schema.table(table_name)
    if table is None or _ID_NAME.search(column_name):
        return False
    column = next((c for c in table.columns if c.name.lower() == column_name.lower()), None)
    return column is not None and bool(_NUMERIC_TYPE.search(column.type or ""))


def _adds_up_amounts(aggregate: Aggregate, select: SelectShape, schema: Schema) -> bool:
    """A SUM or AVG over at least one numeric column of a table (not an id, not a date)."""
    if aggregate.kind not in ("sum", "avg"):
        return False
    return any(
        (source := select.source_of(ref)) is not None
        and source.table is not None
        and _is_amount(ref.column, source.table, schema)
        for ref in aggregate.values
    )


def _mentioned_columns(shape: QueryShape) -> set[tuple[str, str]]:
    """(table, column) for every column the query mentions, anywhere."""
    tables: dict[str, set[str]] = {}
    for select in shape.selects:
        for alias, source in select.sources.items():
            if source.table:
                tables.setdefault(alias, set()).add(source.table.lower())
    mentioned = set()
    for node in shape.tree.find_all(exp.Column):
        for table in tables.get(node.table, ()):
            mentioned.add((table, node.name.lower()))
    return mentioned
