"""The join check: does a join repeat the rows that a total, average or count adds up?

Joining orders to order_items gives one row per item, so each order appears once per item. A
`SUM(orders.shipping_fee)` over that join counts a fee once per item, not once per order: the query
runs, the number looks plausible, and it is wrong. This is called fan-out.

For every SUM, AVG or COUNT (without DISTINCT), the check walks from the table whose rows are being
added up (the measure table) along the query's joins. Crossing a join repeats the measure table's
rows when the join column is not unique on the far side. That is known for free when the column is
the primary key; otherwise one small query decides it, using that table's own filters from the
query (so "payments, credit card only" counts as unique when each order has one such payment).

When a join can repeat rows, a second count confirms it did for this query: the joined rows are
compared with the distinct measure-table rows among them. Only a confirmed repetition is reported.
Every extra query is read-only, built from the parsed query (never by pasting strings), and shares
one time budget; whatever runs out of time is left unchecked rather than guessed.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from sqlglot import exp

from querymind.engines import Database
from querymind.sandbox import QueryResult
from querymind.schema import Schema
from querymind.shape import (
    Aggregate,
    QueryShape,
    SelectShape,
    Source,
    parse_shape,
)

DEFAULT_BUDGET_S = 1.5  # all extra queries of one check together
PER_QUERY_S = 1.0


class Budget:
    """Runs extra queries until a shared time limit is spent; a failed or late query gives None."""

    def __init__(self, database: Database, seconds: float, per_query_s: float = PER_QUERY_S):
        self.database = database
        self.deadline = time.monotonic() + seconds
        self.per_query_s = per_query_s

    def left(self) -> float:
        return self.deadline - time.monotonic()

    def run(self, query: exp.Expression, dialect: str) -> QueryResult | None:
        left = self.left()
        if left <= 0.05:
            return None
        try:
            return self.database.execute(
                query.sql(dialect=dialect),
                timeout_s=min(self.per_query_s, left),
                max_rows=2,
            )
        except Exception:
            return None

    def number(self, query: exp.Expression, dialect: str) -> float | None:
        result = self.run(query, dialect)
        if result is None or not result.rows or result.rows[0][0] is None:
            return None
        value = result.rows[0][0]
        return value if isinstance(value, (int, float)) else None


# --- building extra queries --------------------------------------------------------------------


def source_from(source: Source) -> exp.Expression:
    """A FROM item for `source`, under the alias the query gives it."""
    ref = source.ref if source.ref is not None else source.node
    if isinstance(ref, exp.Table):
        return ref.copy()
    return exp.Subquery(this=ref.copy(), alias=exp.TableAlias(this=exp.to_identifier(source.alias)))


def column(alias: str, name: str) -> exp.Column:
    return exp.column(name, table=alias)


def with_ctes(query: exp.Select, shape: QueryShape) -> exp.Select:
    """`query` with the original query's WITH clause, so CTE names still resolve."""
    ctes = shape.tree.args.get("with_") or shape.tree.args.get("with")
    if ctes is not None:
        query.set("with_" if "with_" in exp.Select.arg_types else "with", ctes.copy())
    return query


def and_all(conditions: Iterable[exp.Expression]) -> exp.Expression | None:
    result = None
    for condition in conditions:
        condition = exp.paren(condition.copy()) if isinstance(condition, exp.Or) else condition
        result = condition.copy() if result is None else exp.and_(result, condition.copy())
    return result


def rows_query(select: SelectShape, shape: QueryShape, *extra: exp.Expression) -> exp.Select:
    """The query's FROM, joins and WHERE (plus `extra` conditions), selecting nothing yet.

    Grouping, HAVING, ordering and limits are dropped: these queries look at the rows the
    aggregates read, before they are grouped.
    """
    query = select.node.copy()
    for arg in ("group", "having", "order", "limit", "offset", "distinct", "qualify", "windows"):
        query.set(arg, None)
    query.set("expressions", [exp.Star()])
    where = and_all([*(c.node for c in select.conditions if c.clause == "where"), *extra])
    query.set("where", exp.Where(this=where) if where is not None else None)
    for key in ("with_", "with"):
        query.set(key, None) if key in query.args else None
    return with_ctes(query, shape)


def count_of(query: exp.Select) -> exp.Select:
    """SELECT COUNT(*) FROM (query)."""
    return exp.select(exp.Count(this=exp.Star())).from_(
        exp.Subquery(this=query, alias=exp.TableAlias(this=exp.to_identifier("q")))
    )


def count_rows_of(select: SelectShape, shape: QueryShape, *extra: exp.Expression) -> exp.Select:
    query = rows_query(select, shape, *extra)
    query.set("expressions", [exp.Count(this=exp.Star())])
    return query


# --- the check ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class Repetition:
    """Rows of `measure` repeated by the join to `via`: `aggregates` count them more than once."""

    measure: str  # table (or subquery) whose rows are repeated
    via: str  # the table the join reaches through a non-unique column
    via_alias: str
    from_alias: str  # the source on the near side of that join
    keys: tuple[str, ...]  # the join columns on the `via` side
    aggregates: tuple[str, ...]  # SQL of the affected aggregates
    counts: bool  # one of them counts the measure table's key
    rows: int | None = None  # rows the query reads after its joins and filters
    distinct: int | None = None  # distinct `measure` rows among them
    honest_total: float | None = (
        None  # the SUM with each `measure` row counted once (simple queries)
    )

    def issue(self) -> str:
        keys = ", ".join(f"{self.via}.{k}" for k in self.keys)
        measured = " and ".join(self.aggregates)
        text = f"The join to {self.via} repeats {self.measure} rows ({keys} is not unique)"
        if self.rows is not None and self.distinct is not None:
            text += (
                f": {self.rows:,} joined rows hold only {self.distinct:,} distinct "
                f"{self.measure} rows"
            )
        text += (
            f", so {measured} counts some {self.measure} rows more than once. Aggregate "
            f"{self.via} in a subquery grouped by {', '.join(self.keys)} before joining, or keep "
            f"the {self.via} condition in an EXISTS (...) filter."
        )
        if self.counts:
            text += f" To count {self.measure} rows, use COUNT(DISTINCT ...) on its key."
        if self.honest_total is not None:
            text += f" Counting each {self.measure} row once gives {_number(self.honest_total)}."
        return text


def _number(value: float) -> str:
    return f"{value:,.0f}" if float(value).is_integer() else f"{value:,.2f}"


JoinStatus = Literal["ok", "repeats", "unchecked"]


@dataclass(frozen=True)
class JoinFinding:
    """One join of the outermost SELECT, as the receipt describes it."""

    alias: str
    table: str  # the joined table (or subquery alias)
    kind: str
    on: tuple[tuple[str, str], ...]  # (near column, far column) pairs, as table.column
    status: JoinStatus | None  # None: nothing in the query adds up rows, so repeats do not matter


@dataclass
class JoinCheck:
    shape: QueryShape | None
    sql: str = ""  # the query that was checked
    repetitions: list[Repetition] = field(default_factory=list)
    joins: list[JoinFinding] = field(default_factory=list)  # the outermost SELECT's joins
    checked: bool = True  # False when the query could not be read or the time ran out

    def issues(self) -> list[str]:
        return [r.issue() for r in self.repetitions]


class _Walker:
    """Join-uniqueness answers for one SELECT, cached."""

    def __init__(self, select: SelectShape, shape: QueryShape, schema: Schema, budget: Budget):
        self.select, self.shape, self.schema, self.budget = select, shape, schema, budget
        self.cache: dict[tuple[str, frozenset[str]], bool | None] = {}
        self.unknown = False
        self.neighbours: dict[str, list[tuple[str, tuple[str, ...]]]] = {}
        pairs: dict[tuple[str, str], list[tuple[str, str]]] = {}
        for join in select.joins:
            for edge in join.edges:
                pairs.setdefault((edge.left.source, edge.right.source), []).append(
                    (edge.left.column, edge.right.column)
                )
        for (a, b), columns in pairs.items():
            self.neighbours.setdefault(a, []).append((b, tuple(far for _, far in columns)))
            self.neighbours.setdefault(b, []).append((a, tuple(near for near, _ in columns)))

    def unique(self, alias: str, columns: tuple[str, ...]) -> bool | None:
        key = (alias, frozenset(c.lower() for c in columns))
        if key not in self.cache:
            self.cache[key] = self._unique(alias, key[1])
            if self.cache[key] is None:
                self.unknown = True
        return self.cache[key]

    def _unique(self, alias: str, columns: frozenset[str]) -> bool | None:
        source = self.select.sources.get(alias)
        if source is None:
            return None
        if source.table is not None and (table := self.schema.table(source.table)):
            primary = {c.name.lower() for c in table.columns if c.primary_key}
            if primary and primary <= columns:
                return True
        if any(k <= columns for k in source.unique_keys):
            return True
        filters = [c.node for c in self.select.conditions_on({alias})]
        for join in self.select.joins:
            if join.source == alias and join.kind in ("inner", "left"):
                filters += [n for n in join.other if _only_reads(n, alias)]
        cols = [column(alias, c) for c in sorted(columns)]
        not_null = [exp.Not(this=exp.Is(this=c.copy(), expression=exp.Null())) for c in cols]
        where = and_all([*filters, *not_null])
        query = exp.select(exp.Literal.number(1)).from_(source_from(source))
        if where is not None:
            query = query.where(where)
        query = query.group_by(*cols).having(
            exp.GT(this=exp.Count(this=exp.Star()), expression=exp.Literal.number(1))
        )
        result = self.budget.run(with_ctes(query.limit(1), self.shape), self.shape.dialect)
        return None if result is None else not result.rows

    def repeats(self, start: str) -> list[tuple[str, str, tuple[str, ...]]]:
        """Joins that repeat `start`'s rows: (near alias, far alias, far columns), in walk order."""
        found, seen, queue = [], {start}, deque([start])
        while queue:
            near = queue.popleft()
            for far, columns in self.neighbours.get(near, []):
                if far in seen:
                    continue
                seen.add(far)
                queue.append(far)
                if self.unique(far, columns) is False:
                    found.append((near, far, columns))
        return found


def _only_reads(node: exp.Expression, alias: str) -> bool:
    tables = {c.table for c in node.find_all(exp.Column)}
    return tables == {alias} and node.find(exp.Select) is None


def _measures(select: SelectShape, aggregate: Aggregate, schema: Schema, dialect: str) -> set[str]:
    """The sources whose rows `aggregate` adds up, or nothing when repeats cannot be judged.

    A sum or average of values (fees, amounts) belongs to the table the values come from. A count
    of a table's key (COUNT(orders.order_id)) counts that table's rows. A count of rows
    (COUNT(*), SUM(CASE WHEN ... THEN 1 ELSE 0 END)) counts rows at whatever level the joins
    produce, and only the question says which level was meant, so it is not judged here; the
    receipt says what it counts instead.
    """
    if aggregate.counts_rows:
        return set()
    sources = {c.source for c in aggregate.values}
    if not sources <= set(select.sources):
        return set()  # reads an enclosing query's columns: not this SELECT's rows
    if aggregate.kind == "count":
        for ref in aggregate.values:
            keys = key_columns(select.sources[ref.source], schema, dialect) or []
            if [k.lower() for k in keys] != [ref.column.lower()]:
                return set()
    return sources


def key_columns(source: Source, schema: Schema, dialect: str) -> list[str] | None:
    """Columns that identify one row of `source`, or None when there are none to use."""
    if source.table is not None and (table := schema.table(source.table)):
        primary = [c.name for c in table.columns if c.primary_key]
        if primary:
            return primary
        if dialect == "sqlite" and source.ref is not None and isinstance(source.ref, exp.Table):
            return ["rowid"]
        return None
    for key in source.unique_keys:
        if key:
            return sorted(key)
    return None


def _grain(
    select: SelectShape, shape: QueryShape, alias: str, schema: Schema, budget: Budget
) -> tuple[int | None, int | None]:
    """(rows the SELECT reads, distinct rows of `alias` within each group), None when unknown.

    Grouping matters: a row of `alias` that appears once in each of two groups is not repeated
    within any total.
    """
    if select.correlated:
        return None, None
    keys = key_columns(select.sources[alias], schema, shape.dialect)
    rows = budget.number(count_rows_of(select, shape), shape.dialect)
    if keys is None or rows is None:
        return (int(rows) if rows is not None else None), None
    distinct_rows = rows_query(select, shape)
    groups = [g.copy() for g in select.group_by if not isinstance(g, exp.Literal)]
    distinct_rows.set("expressions", [*groups, *(column(alias, k) for k in keys)])
    distinct_rows.set("distinct", exp.Distinct())
    distinct = budget.number(count_of(distinct_rows), shape.dialect)
    return int(rows), (int(distinct) if distinct is not None else None)


def _honest_total(
    select: SelectShape,
    shape: QueryShape,
    aggregate: Aggregate,
    alias: str,
    schema: Schema,
    budget: Budget,
) -> float | None:
    """SUM over `alias` with each of its rows once, for a single total without GROUP BY."""
    if not select.root or select.group_by or aggregate.kind != "sum":
        return None
    if any(c.source != alias for c in aggregate.columns):
        return None
    keys = key_columns(select.sources[alias], schema, shape.dialect)
    if keys is None or len(keys) != 1:
        return None
    key = column(alias, keys[0])
    inner = rows_query(select, shape)
    inner.set("expressions", [key.copy()])
    for arg in ("with_", "with"):
        inner.set(arg, None) if arg in inner.args else None
    query = exp.select(aggregate.node.copy()).from_(source_from(select.sources[alias]))
    query = query.where(exp.In(this=key.copy(), query=exp.Subquery(this=inner)))
    value = budget.number(with_ctes(query, shape), shape.dialect)
    return float(value) if value is not None else None


def _select_repetitions(
    select: SelectShape, shape: QueryShape, schema: Schema, budget: Budget
) -> tuple[list[Repetition], _Walker]:
    walker = _Walker(select, shape, schema, budget)
    sensitive = [a for a in select.aggregates if a.repeat_sensitive]
    if not sensitive or not select.joins:
        return [], walker
    by_join: dict[tuple[str, str, str], list[Aggregate]] = {}
    for aggregate in sensitive:
        measures = _measures(select, aggregate, schema, shape.dialect)
        if not measures:
            continue
        paths = {m: walker.repeats(m) for m in sorted(measures)}
        if not all(paths.values()):
            continue  # one of its tables is read once per row: the aggregate's grain is safe
        measure = next(m for m in sorted(measures) if paths[m])
        near, far, _ = paths[measure][0]
        by_join.setdefault((measure, near, far), []).append(aggregate)

    repetitions = []
    for (measure, near, far), aggregates in by_join.items():
        rows, distinct = _grain(select, shape, measure, schema, budget)
        if rows is not None and distinct is not None and rows <= distinct:
            continue  # it could repeat rows, but in this query it does not
        honest = None
        if len(aggregates) == 1:
            honest = _honest_total(select, shape, aggregates[0], measure, schema, budget)
        columns = next(c for f, c in walker.neighbours[near] if f == far)
        repetitions.append(
            Repetition(
                measure=select.sources[measure].name,
                via=select.sources[far].name,
                via_alias=far,
                from_alias=near,
                keys=columns,
                aggregates=tuple(a.node.sql(dialect=shape.dialect) for a in aggregates),
                counts=any(a.kind == "count" for a in aggregates),
                rows=rows,
                distinct=distinct,
                honest_total=honest,
            )
        )
    return repetitions, walker


def _findings(
    select: SelectShape, walker: _Walker, repetitions: list[Repetition]
) -> list[JoinFinding]:
    sensitive = any(a.repeat_sensitive for a in select.aggregates)
    repeating = {frozenset((r.from_alias, r.via_alias)) for r in repetitions}
    findings = []
    for join in select.joins:
        source = select.sources.get(join.source)
        on = tuple(
            (
                f"{select.sources[e.left.source].name}.{e.left.column}",
                f"{select.sources[e.right.source].name}.{e.right.column}",
            )
            for e in join.edges
            if e.left.source in select.sources and e.right.source in select.sources
        )
        status: JoinStatus | None = None
        if sensitive:
            pairs = {frozenset((e.left.source, e.right.source)) for e in join.edges}
            if pairs & repeating:
                status = "repeats"
            elif not join.equi or any(
                walker.cache.get((alias, frozenset(c.lower() for c in cols))) is None
                for alias, cols in _sides(join)
                if (alias, frozenset(c.lower() for c in cols)) in walker.cache
            ):
                status = "unchecked"
            else:
                status = "ok"
        findings.append(
            JoinFinding(join.source, source.name if source else join.source, join.kind, on, status)
        )
    return findings


def _sides(join) -> list[tuple[str, tuple[str, ...]]]:  # type: ignore[no-untyped-def]
    near: dict[str, list[str]] = {}
    far: list[str] = []
    for edge in join.edges:
        near.setdefault(edge.left.source, []).append(edge.left.column)
        far.append(edge.right.column)
    return [(join.source, tuple(far)), *((a, tuple(c)) for a, c in near.items())]


def check_joins(
    sql: str,
    database: Database,
    schema: Schema,
    budget_s: float = DEFAULT_BUDGET_S,
    shape: QueryShape | None = None,
) -> JoinCheck:
    """Find joins in `sql` that repeat the rows its sums, averages and counts add up."""
    shape = shape or parse_shape(sql, schema, database.dialect)
    if shape is None:
        return JoinCheck(None, sql, checked=False)
    budget = Budget(database, budget_s)
    check = JoinCheck(shape, sql)
    for select in shape.selects:
        repetitions, walker = _select_repetitions(select, shape, schema, budget)
        check.repetitions += repetitions
        if walker.unknown:
            check.checked = False
        if select.root:
            check.joins = _findings(select, walker, repetitions)
    return check


def counted_row(
    select: SelectShape, shape: QueryShape, schema: Schema, budget: Budget
) -> str | None:
    """The source whose rows a row count (COUNT(*)) counts: the one no join repeats.

    None when every source is repeated by some join, or nothing could be checked.
    """
    walker = _Walker(select, shape, schema, budget)
    single = [alias for alias in select.sources if not walker.repeats(alias)]
    if walker.unknown or not single:
        return None
    return select.base if select.base in single else single[0]
