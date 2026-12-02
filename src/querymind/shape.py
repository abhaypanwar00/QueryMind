"""The shape of a query: what it reads, how it joins, what it filters, groups and adds up.

sqlglot parses the query and resolves every column to the table (or subquery) it comes from,
using the real schema. The result is one `SelectShape` per SELECT, which the join check
(`querymind.fanout`) and the answer receipt (`querymind.receipt`) work from. Nothing here runs a
query.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError
from sqlglot.optimizer.qualify import qualify
from sqlglot.optimizer.scope import Scope, traverse_scope

from querymind.schema import Schema

JoinKind = Literal["inner", "left", "right", "full", "cross"]
AggregateKind = Literal["sum", "avg", "count", "min", "max", "other"]
# Aggregates whose value changes when the rows they read are repeated.
REPEAT_SENSITIVE = ("sum", "avg", "count")


@dataclass(frozen=True)
class ColumnRef:
    source: str  # the alias of the table or subquery it comes from
    column: str


@dataclass(frozen=True)
class Source:
    """A table or subquery in a FROM or JOIN, by its alias."""

    alias: str
    table: str | None  # the database table; None for a subquery or CTE
    node: exp.Expression  # the exp.Table, or the subquery's own query
    unique_keys: tuple[frozenset[str], ...] = ()  # column sets known to be unique (subqueries)
    ref: exp.Expression | None = None  # how the FROM or JOIN names it (a table or a subquery)

    @property
    def name(self) -> str:
        """How the source is named to a person: its table, or its alias for a subquery."""
        return self.table or self.alias


@dataclass(frozen=True)
class JoinEdge:
    """One equality in a join condition, from a source already in the query to the joined one."""

    left: ColumnRef
    right: ColumnRef


@dataclass(frozen=True)
class Join:
    source: str  # alias of the joined source
    kind: JoinKind
    edges: tuple[JoinEdge, ...]
    node: exp.Join
    other: tuple[exp.Expression, ...] = ()  # ON conditions that are not column equalities

    @property
    def equi(self) -> bool:
        """True when the join matches rows only through column equalities (it can be checked)."""
        return bool(self.edges)


@dataclass(frozen=True)
class Condition:
    """One condition of a WHERE (or HAVING), split at AND."""

    node: exp.Expression
    sources: frozenset[str]  # aliases of this SELECT the condition reads
    outer: bool  # it also reads a source of an enclosing query (a correlated condition)
    clause: Literal["where", "having"] = "where"


@dataclass(frozen=True)
class Aggregate:
    kind: AggregateKind
    distinct: bool
    columns: tuple[ColumnRef, ...]  # the columns it reads; empty for COUNT(*)
    node: exp.Expression
    # The columns whose values it adds up or counts, leaving out columns that only decide which
    # rows count: SUM(CASE WHEN a.x = 1 THEN b.y ELSE 0 END) adds up b.y. Empty when it counts
    # rows (COUNT(*), SUM(CASE WHEN ... THEN 1 ELSE 0 END)).
    values: tuple[ColumnRef, ...] = ()

    @property
    def repeat_sensitive(self) -> bool:
        return self.kind in REPEAT_SENSITIVE and not self.distinct

    @property
    def counts_rows(self) -> bool:
        return not self.values


@dataclass
class SelectShape:
    node: exp.Select
    root: bool  # the outermost SELECT
    correlated: bool  # reads a source of an enclosing query, so it cannot run on its own
    base: str | None  # alias of the first FROM source
    sources: dict[str, Source] = field(default_factory=dict)
    joins: list[Join] = field(default_factory=list)
    conditions: list[Condition] = field(default_factory=list)
    aggregates: list[Aggregate] = field(default_factory=list)
    group_by: list[exp.Expression] = field(default_factory=list)

    def source_of(self, ref: ColumnRef) -> Source | None:
        return self.sources.get(ref.source)

    def conditions_on(self, aliases: set[str]) -> list[Condition]:
        """WHERE conditions that read only the given sources (and no enclosing query)."""
        return [
            c
            for c in self.conditions
            if c.clause == "where" and not c.outer and c.sources and c.sources <= aliases
        ]


@dataclass
class QueryShape:
    tree: exp.Expression  # the qualified query: every column names its source
    dialect: str
    selects: list[SelectShape]
    union: bool = False  # UNION / INTERSECT / EXCEPT at the top: only its parts are described

    @property
    def root(self) -> SelectShape | None:
        return next((s for s in self.selects if s.root), None)


def parse_shape(sql: str, schema: Schema, dialect: str = "sqlite") -> QueryShape | None:
    """The shape of `sql`, or None when it cannot be read as one query over `schema`."""
    try:
        statements = sqlglot.parse(sql, read=dialect)
    except SqlglotError:
        return None
    statements = [s for s in statements if s is not None]
    if len(statements) != 1 or not isinstance(statements[0], exp.Query):
        return None
    mapping = {t.name: {c.name: c.type or "TEXT" for c in t.columns} for t in schema.tables}
    try:
        tree = qualify(
            statements[0],
            schema=mapping,
            dialect=dialect,
            quote_identifiers=False,
            validate_qualify_columns=False,
            identify=False,
        )
        scopes = traverse_scope(tree)
    except (SqlglotError, ValueError, KeyError):
        return None
    root_node = tree if isinstance(tree, exp.Select) else None
    selects = [
        _select_shape(scope, schema, scope.expression is root_node)
        for scope in scopes
        if isinstance(scope.expression, exp.Select)
    ]
    return QueryShape(tree, dialect, selects, union=isinstance(tree, exp.SetOperation))


# --- building a SelectShape --------------------------------------------------------------------


def _table_name(node: exp.Table, schema: Schema) -> str:
    table = schema.table(node.name)
    return table.name if table else node.name


def _unique_keys(query: exp.Expression) -> tuple[frozenset[str], ...]:
    """Output column sets a subquery returns at most once each: its GROUP BY or DISTINCT columns."""
    if not isinstance(query, exp.Select):
        return ()
    outputs = {}
    for projection in query.expressions:
        inner = projection.this if isinstance(projection, exp.Alias) else projection
        if isinstance(inner, exp.Column):
            outputs[inner.sql().lower()] = projection.alias_or_name.lower()
    keys: list[frozenset[str]] = []
    group = query.args.get("group")
    if group is not None:
        names = [outputs.get(e.sql().lower()) for e in group.expressions]
        if names and all(names):
            keys.append(frozenset(n for n in names if n))
    elif any(isinstance(p.unalias(), exp.AggFunc) for p in query.expressions):
        keys.append(frozenset())  # an aggregate without GROUP BY: a single row
    if query.args.get("distinct") is not None:
        keys.append(frozenset(p.alias_or_name.lower() for p in query.expressions))
    return tuple(keys)


def _sources(scope: Scope, schema: Schema) -> dict[str, Source]:
    sources: dict[str, Source] = {}
    for alias, source in scope.selected_sources.items():
        ref, target = source
        if isinstance(target, exp.Table):
            sources[alias] = Source(alias, _table_name(target, schema), target, ref=ref)
        elif isinstance(target, Scope):
            keys = _unique_keys(target.expression)
            sources[alias] = Source(alias, None, target.expression, keys, ref=ref)
    return sources


def _join_kind(join: exp.Join) -> JoinKind:
    side = (join.args.get("side") or "").lower()
    kind = (join.args.get("kind") or "").lower()
    if side in ("left", "right", "full"):
        return side  # type: ignore[return-value]
    if kind == "cross" or (join.args.get("on") is None and not join.args.get("using")):
        return "cross"
    return "inner"


def _conjuncts(node: exp.Expression | None) -> list[exp.Expression]:
    if node is None:
        return []
    if isinstance(node, exp.Paren):
        return _conjuncts(node.this)
    if isinstance(node, exp.And):
        return [*_conjuncts(node.left), *_conjuncts(node.right)]
    return [node]


def _owner(column: exp.Column, select: exp.Select, own: set[str]) -> exp.Select | None:
    """The SELECT whose FROM provides `column`, searching from its own SELECT out to `select`.

    None when neither `select` nor any SELECT inside it provides it: the column belongs to an
    enclosing query.
    """
    inner = column.find_ancestor(exp.Select)
    while inner is not None and inner is not select:
        names = {t.alias_or_name for t in inner.find_all(exp.Table)}
        names |= {s.alias for s in inner.find_all(exp.Subquery) if s.alias}
        if column.table in names:
            return inner
        inner = inner.find_ancestor(exp.Select)
    return select if inner is select and column.table in own else None


def _column_sources(node: exp.Expression, select: exp.Select, own: set[str]) -> set[str]:
    """Aliases of this SELECT's sources that `node` reads, including inside nested SELECTs."""
    return {
        c.table
        for c in node.find_all(exp.Column)
        if c.table in own and _owner(c, select, own) is select
    }


def _outer_reference(node: exp.Expression, select: exp.Select, own: set[str]) -> bool:
    """True when `node` reads a column of a query that encloses `select`."""
    return any(
        column.table and _owner(column, select, own) is None for column in node.find_all(exp.Column)
    )


def _equality(node: exp.Expression, select: exp.Select) -> tuple[ColumnRef, ColumnRef] | None:
    if not isinstance(node, exp.EQ):
        return None
    left, right = node.left, node.right
    if not (isinstance(left, exp.Column) and isinstance(right, exp.Column)):
        return None
    if not (left.table and right.table) or left.table == right.table:
        return None
    if left.find_ancestor(exp.Select) is not select:
        return None
    return ColumnRef(left.table, left.name), ColumnRef(right.table, right.name)


def _edges(
    pairs: list[tuple[ColumnRef, ColumnRef]], joined: str, before: set[str]
) -> list[JoinEdge]:
    edges = []
    for a, b in pairs:
        if b.source == joined and a.source in before:
            edges.append(JoinEdge(a, b))
        elif a.source == joined and b.source in before:
            edges.append(JoinEdge(b, a))
    return edges


def _aggregate_kind(node: exp.AggFunc) -> AggregateKind:
    if isinstance(node, exp.Sum):
        return "sum"
    if isinstance(node, exp.Avg):
        return "avg"
    if isinstance(node, exp.Count):
        return "count"
    if isinstance(node, exp.Min):
        return "min"
    if isinstance(node, exp.Max):
        return "max"
    if isinstance(node, exp.Anonymous) and node.name.lower() == "total":  # SQLite's SUM
        return "sum"
    return "other"


def _aggregates(select: exp.Select) -> list[Aggregate]:
    found = []
    for node in select.find_all(exp.AggFunc):
        if node.find_ancestor(exp.Select) is not select or node.find_ancestor(exp.Window):
            continue
        if isinstance(node.parent, exp.Window):
            continue
        distinct = node.find(exp.Distinct) is not None
        columns = tuple(
            ColumnRef(c.table, c.name)
            for c in node.find_all(exp.Column)
            if c.table and c.find_ancestor(exp.Select) is select
        )
        values = tuple(
            ColumnRef(c.table, c.name)
            for c in _value_columns(node)
            if c.table and c.find_ancestor(exp.Select) is select
        )
        found.append(Aggregate(_aggregate_kind(node), distinct, columns, node, values))
    return found


def _value_columns(node: exp.Expression) -> list[exp.Column]:
    """Columns whose values reach the result of `node`, skipping CASE / IIF conditions."""
    if isinstance(node, exp.Column):
        return [node]
    if isinstance(node, (exp.Select, exp.Subquery)):
        return []
    if isinstance(node, exp.Case):
        parts = [i.args.get("true") for i in node.args.get("ifs") or []]
        parts.append(node.args.get("default"))
        return [c for part in parts if part is not None for c in _value_columns(part)]
    if isinstance(node, exp.If):
        parts = [node.args.get("true"), node.args.get("false")]
        return [c for part in parts if part is not None for c in _value_columns(part)]
    return [c for child in node.iter_expressions() for c in _value_columns(child)]


def _select_shape(scope: Scope, schema: Schema, root: bool) -> SelectShape:
    select: exp.Select = scope.expression  # type: ignore[assignment]
    sources = _sources(scope, schema)
    from_ = select.args.get("from_") or select.args.get("from")
    base = from_.this.alias_or_name if from_ is not None else None
    shape = SelectShape(select, root, correlated=False, base=base, sources=sources)
    own = set(scope.sources)

    where = select.args.get("where")
    for node in _conjuncts(where.this if where is not None else None):
        outer = _outer_reference(node, select, own)
        shape.conditions.append(
            Condition(node, frozenset(_column_sources(node, select, own)), outer)
        )
    having = select.args.get("having")
    for node in _conjuncts(having.this if having is not None else None):
        refs = frozenset(_column_sources(node, select, own))
        shape.conditions.append(Condition(node, refs, outer=False, clause="having"))
    shape.correlated = any(c.outer for c in shape.conditions) or _outer_reference(
        select, select, own
    )

    # Comma joins put their keys in WHERE; those equalities count as join conditions.
    where_pairs = [
        pair
        for c in shape.conditions
        if c.clause == "where" and (pair := _equality(c.node, select)) is not None
    ]
    before = {base} if base else set()
    for join in select.args.get("joins") or []:
        alias = join.this.alias_or_name
        on = join.args.get("on")
        pairs, other = [], []
        for node in _conjuncts(on):
            pair = _equality(node, select)
            (pairs.append(pair) if pair else other.append(node))  # type: ignore[func-returns-value]
        kind = _join_kind(join)
        edges = _edges(pairs, alias, before)
        if kind == "cross" and not on:
            edges = _edges(where_pairs, alias, before)
            kind = "inner" if edges else "cross"
        shape.joins.append(Join(alias, kind, tuple(edges), join, tuple(other)))
        before.add(alias)

    shape.aggregates = _aggregates(select)
    group = select.args.get("group")
    shape.group_by = list(group.expressions) if group is not None else []
    return shape
