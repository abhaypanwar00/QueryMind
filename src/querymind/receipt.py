"""The answer receipt: what a query read, kept, left out and added up, worked out by code.

The model's explanation of an answer can be wrong in the same way as its SQL. The receipt is not
written by a model: every line comes from the parsed query (`querymind.shape`) or from a small
count query against the database, and each filter says where it came from:

- `choice`: a value the user picked when QueryMind asked what they meant;
- `question`: a value that appears in the question (or a database value it names);
- `saved`: a condition from the definition the user saved as what an ambiguous term means;
- `definition`: a condition from a business definition the question uses;
- `date`: an exact range worked out for a relative period ("last quarter");
- `assumed`: anything else, so the user can see what the query decided on its own.

Counts share one time budget. A count that runs out of time says so instead of holding up the
answer, and the receipt is marked incomplete.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

from sqlglot import exp

from querymind.choices import SavedChoice
from querymind.dates import relative_ranges
from querymind.docs import GlossaryTerm
from querymind.engines import Database
from querymind.fanout import (
    Budget,
    JoinCheck,
    and_all,
    count_rows_of,
    counted_row,
    key_columns,
    source_from,
    with_ctes,
)
from querymind.schema import Schema
from querymind.shape import (
    Aggregate,
    Condition,
    QueryShape,
    SelectShape,
    Source,
    conjuncts,
    parse_shape,
)
from querymind.values import ValueMatch, normalise

DEFAULT_BUDGET_S = 2.0
MAX_FILTERS = 12

Origin = Literal["choice", "question", "saved", "definition", "date", "assumed"]
LineKind = Literal[
    "tables",
    "saved",
    "join",
    "unmatched",
    "filter",
    "empty",
    "group",
    "measure",
    "rows",
    "order",
    "note",
]
Status = Literal["ok", "warn", "unknown"]


@dataclass(frozen=True)
class ReceiptLine:
    kind: LineKind
    text: str
    detail: str | None = None  # a second, quieter part ("no rows repeated")
    source: Origin | None = None  # for filters: where the condition came from
    status: Status | None = None  # for joins: checked and fine, repeats rows, or not checked
    count: int | None = None  # for counts: the number (None when it was not counted)
    table: str | None = None  # for rows left out: whose rows
    column: str | None = None  # for rows left out because a value is empty: which column
    choice_id: int | None = None  # for a saved choice: its id, so it can be forgotten


@dataclass(frozen=True)
class Receipt:
    lines: tuple[ReceiptLine, ...]
    complete: bool = True  # False when part of the query could not be described or counted

    def as_dict(self) -> dict[str, Any]:
        return {
            "complete": self.complete,
            "lines": [
                {k: v for k, v in asdict(line).items() if v is not None} for line in self.lines
            ],
        }


@dataclass(frozen=True)
class ReceiptContext:
    """What the question said, to tell where each filter came from."""

    question: str
    clarifications: tuple[str, ...] = ()
    values: tuple[ValueMatch, ...] = ()  # database values the question names
    terms: tuple[GlossaryTerm, ...] = ()  # business definitions the question uses
    today: date | None = None
    saved: tuple[SavedChoice, ...] = ()  # saved meanings of ambiguous terms the answer used


# --- naming things the way a person reads them -------------------------------------------------


Names = SelectShape | dict[str, str]  # how to name each alias: a SELECT's sources, or a mapping


def _names(names: Names) -> dict[str, str]:
    if isinstance(names, SelectShape):
        return {alias: source.name for alias, source in names.sources.items()}
    return names


def _display(node: exp.Expression, names: Names, dialect: str) -> str:
    """`node` as SQL, with table names instead of aliases and without quotes."""
    mapping = _names(names)
    copy = node.copy()
    for column in copy.find_all(exp.Column):
        if column.table in mapping:
            column.set("table", exp.to_identifier(mapping[column.table]))
    for identifier in copy.find_all(exp.Identifier):
        identifier.set("quoted", False)
    return copy.sql(dialect=dialect)


def _column_name(node: exp.Expression, names: Names) -> str | None:
    if not isinstance(node, exp.Column):
        return None
    mapping = _names(names)
    return f"{mapping.get(node.table, node.table)}.{node.name}" if node.table else node.name


def _literal(node: exp.Expression) -> str | None:
    if isinstance(node, exp.Literal):
        return f"'{node.this}'" if node.is_string else str(node.this)
    if isinstance(node, exp.Neg) and isinstance(node.this, exp.Literal):
        return f"-{node.this.this}"
    return None


_DATE = re.compile(r"^'?\d{4}-\d{2}-\d{2}")


def _comparison_words(op: type, value: str) -> str:
    dated = bool(_DATE.match(value))
    words = {
        exp.GT: ("is after", "is more than"),
        exp.GTE: ("is on or after", "is at least"),
        exp.LT: ("is before", "is less than"),
        exp.LTE: ("is on or before", "is at most"),
    }[op]
    return words[0] if dated else words[1]


def _tables_in(node: exp.Expression) -> str:
    names = sorted({t.name for t in node.find_all(exp.Table)})
    return ", ".join(names) or "a subquery"


def _inner_conditions(query: exp.Expression) -> tuple[list[exp.Expression], dict[str, str]]:
    """A subquery's own WHERE conditions (not the ones tying it to the outer query)."""
    names = {t.alias_or_name: t.name for t in query.find_all(exp.Table)}
    where = query.args.get("where") if isinstance(query, exp.Select) else None
    own = [
        c
        for c in conjuncts(where.this if where is not None else None)
        if all(col.table in names for col in c.find_all(exp.Column))
    ]
    return own, names


def describe_condition(node: exp.Expression, select: Names, dialect: str) -> str:
    """A condition in plain words when its shape is a common one, else its SQL."""
    negated = isinstance(node, exp.Not)
    inner = node.this if negated else node
    if isinstance(inner, exp.Paren):
        inner = inner.this
    name = _column_name(inner.this, select) if isinstance(inner, exp.Expression) else None
    if isinstance(inner, exp.Exists):
        word = "has no" if negated else "has a"
        text = f"{word} matching row in {_tables_in(inner)}"
        conditions, names = _inner_conditions(inner.this)
        if conditions:
            text += " where " + " and ".join(
                describe_condition(c, names, dialect) for c in conditions
            )
        return text
    if name is not None:
        if isinstance(inner, exp.Is) and isinstance(inner.expression, exp.Null):
            return f"{name} is {'not ' if negated else ''}empty"
        if isinstance(inner, exp.In):
            if inner.args.get("query") is not None:
                word = "is not" if negated else "is"
                return f"{name} {word} in a list from {_tables_in(inner.args['query'])}"
            values = [_literal(v) for v in inner.expressions]
            if values and all(values):
                return f"{name} is {'none' if negated else 'one'} of {', '.join(values)}"  # type: ignore[arg-type]
        if isinstance(inner, exp.Between):
            low, high = _literal(inner.args["low"]), _literal(inner.args["high"])
            if low and high:
                word = "is not" if negated else "is"
                if _DATE.match(low):
                    return f"{name} {word} from {low} to {high}"
                return f"{name} {word} between {low} and {high}"
        if isinstance(inner, exp.Like) and (value := _literal(inner.expression)):
            negate = negated != bool(inner.args.get("negate"))
            return f"{name} {'does not match' if negate else 'matches'} {value}"
        value = _literal(inner.expression) if isinstance(inner, exp.Binary) else None
        if value is not None and not negated:
            if isinstance(inner, exp.EQ):
                return f"{name} is {value}"
            if isinstance(inner, exp.NEQ):
                return f"{name} is not {value}"
            if isinstance(inner, (exp.GT, exp.GTE, exp.LT, exp.LTE)):
                return f"{name} {_comparison_words(type(inner), value)} {value}"
    return _display(node, select, dialect)


# --- where a condition came from ---------------------------------------------------------------


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text.lower().replace('"', "").replace("`", "")).strip()


def _unqualified(node: exp.Expression) -> str:
    copy = node.copy()
    for column in copy.find_all(exp.Column):
        column.set("table", None)
    return _squash(copy.sql())


def origin(node: exp.Expression, context: ReceiptContext) -> Origin:
    literals = [str(lit.this) for lit in node.find_all(exp.Literal)]
    texts = [lit for lit in literals if lit.strip()]
    lowered = [t.lower() for t in texts]
    if any(
        len(t) > 1 and not t.isdigit() and t in c.lower()
        for t in lowered
        for c in context.clarifications
    ):
        return "choice"
    question = context.question.lower()
    words = set(normalise(context.question).split())
    named = {normalise(v.value) for v in context.values}
    for text in texts:
        low = text.lower()
        if _DATE.match(text) and text[:4] in words:
            return "question"
        if not _DATE.match(text) and (
            (len(low) > 1 and low in question and not low.isdigit())
            or (low.isdigit() and low in words)
            or normalise(text) in named
        ):
            return "question"
    condition = _unqualified(node)
    chosen = {c.choice.lower() for c in context.saved}
    for term in context.terms:
        meaning = _squash(f"{term.sql} {term.definition}")
        if term.term.lower() in chosen and condition and condition in meaning:
            return "saved"
    for term in context.terms:
        if condition and condition in _squash(f"{term.sql} {term.definition}"):
            return "definition"
    today = context.today or date.today()
    resolved = {
        d.isoformat()
        for r in relative_ranges(today)
        if r.phrase in question
        for d in (r.start, r.end)
    }
    if any(t[:10] in resolved for t in texts if _DATE.match(t)):
        return "date"
    return "assumed"


# --- the receipt -------------------------------------------------------------------------------


_NEGATIVE = (exp.NEQ,)


def _nullable_column(
    node: exp.Expression, select: SelectShape, schema: Schema
) -> exp.Column | None:
    """The column a negative condition reads, when rows with it empty silently fail it."""
    negated = isinstance(node, exp.Not)
    inner = node.this if negated else node
    if isinstance(inner, exp.Paren):
        inner = inner.this
    negative = (
        isinstance(inner, _NEGATIVE)
        or (negated and isinstance(inner, (exp.In, exp.Like, exp.Between)))
        or (isinstance(inner, exp.Like) and bool(inner.args.get("negate")))
    )
    target = inner.this if negative and isinstance(inner, exp.Expression) else None
    if not isinstance(target, exp.Column) or not target.table:
        return None
    return target if _nullable(target, select, schema) else None


def _nullable(column: exp.Column, select: SelectShape, schema: Schema) -> bool:
    source = select.sources.get(column.table)
    if source is None:
        return False
    if source.table is None:
        return True
    table = schema.table(source.table)
    found = (
        next((c for c in table.columns if c.name.lower() == column.name.lower()), None)
        if table
        else None
    )
    return found is not None and not found.not_null and not found.primary_key


def _reads_only(node: exp.Expression, alias: str) -> bool:
    tables = {c.table for c in node.find_all(exp.Column)}
    return tables == {alias} and node.find(exp.Select) is None


def _is_null(column: exp.Column) -> exp.Expression:
    return exp.Is(this=column.copy(), expression=exp.Null())


class _Builder:
    def __init__(
        self,
        shape: QueryShape,
        schema: Schema,
        database: Database,
        context: ReceiptContext,
        budget: Budget,
    ) -> None:
        self.shape, self.schema, self.context, self.budget = shape, schema, context, budget
        self.dialect = shape.dialect
        self.lines: list[ReceiptLine] = []
        self.complete = True

    def count(self, query: exp.Expression) -> int | None:
        value = self.budget.number(query, self.dialect)
        if value is None:
            self.complete = False
            return None
        return int(value)

    def tables(self) -> None:
        names = []
        for table in self.shape.tree.find_all(exp.Table):
            found = self.schema.table(table.name)
            if found is not None and found.name not in names:
                names.append(found.name)
        if names:
            self.lines.append(ReceiptLine("tables", ", ".join(names)))

    def joins(self, select: SelectShape, check: JoinCheck | None) -> None:
        findings = {f.alias: f for f in check.joins} if check else {}
        before = {select.base} if select.base else set()
        for index, join in enumerate(select.joins):
            source = select.sources.get(join.source)
            name = source.name if source else join.source
            pairs = [
                f"{_column_name(exp.column(e.left.column, table=e.left.source), select)} = "
                f"{_column_name(exp.column(e.right.column, table=e.right.source), select)}"
                for e in join.edges
            ]
            near = sorted({select.sources[e.left.source].name for e in join.edges})
            near_name = " and ".join(near) or (
                select.sources[select.base].name if select.base else ""
            )
            keeps = {
                "inner": f"only {near_name} rows with a match",
                "left": f"every {near_name} row, matched or not",
                "right": f"every {name} row, matched or not",
                "full": "every row of both, matched or not",
                "cross": "every combination of rows",
            }[join.kind]
            text = f"{name} on {' and '.join(pairs)}" if pairs else f"{name}"
            finding = findings.get(join.source)
            status: Status | None = None
            detail = keeps
            if finding is not None and finding.status is not None:
                status = {"ok": "ok", "repeats": "warn", "unchecked": "unknown"}[finding.status]
                detail += {
                    "ok": "; no rows counted twice",
                    "repeats": "; repeats rows, so totals count some rows more than once",
                    "unchecked": "; not checked for repeated rows",
                }[finding.status]
            self.lines.append(ReceiptLine("join", text, detail=detail, status=status))
            if join.kind == "inner" and join.edges and not select.correlated:
                self.unmatched(select, index, before)
            before.add(join.source)

    def unmatched(self, select: SelectShape, index: int, before: set[str]) -> None:
        """Rows an inner join drops for lack of a match, on each side of it.

        The near side is what the query had before this join (with the filters on it); the far
        side is the joined table with its own filters. Either can lose rows: orders without a
        campaign, or campaigns without an order.
        """
        join = select.joins[index]
        nears = {e.left.source for e in join.edges}
        if len(nears) != 1 or join.source not in select.sources:
            return
        near = select.sources[next(iter(nears))]
        far = select.sources[join.source]
        matches = and_all(
            [
                *(
                    exp.EQ(
                        this=exp.column(e.right.column, table=e.right.source),
                        expression=exp.column(e.left.column, table=e.left.source),
                    )
                    for e in join.edges
                ),
                *join.other,
            ]
        )
        if matches is None:
            return

        # The near side: rows so far with no match in the joined table.
        partial = self._partial(select, index, before)
        far_rows = exp.select(exp.Literal.number(1)).from_(source_from(far)).where(matches)
        self._report(partial, near, far, exp.Not(this=exp.Exists(this=far_rows)))

        # The far side: joined-table rows (with their own conditions) that have no partner at all in
        # the near table, such as orders without a campaign. Rows that only miss the query's other
        # filters are not counted: the filter lines already say why those are gone.
        edges = and_all(
            exp.EQ(
                this=exp.column(e.right.column, table=e.right.source),
                expression=exp.column(e.left.column, table=e.left.source),
            )
            for e in join.edges
        )
        partner = exp.select(exp.Literal.number(1)).from_(source_from(near)).where(edges)
        far_only = [c.node for c in select.conditions_on({join.source})]
        far_only += [n for n in join.other if _reads_only(n, join.source)]
        lonely = exp.select("*").from_(source_from(far))
        where = and_all([*far_only, exp.Not(this=exp.Exists(this=partner))])
        if where is not None:
            lonely = lonely.where(where)
        self._report(lonely, far, near, None)

    def _partial(
        self,
        select: SelectShape,
        index: int,
        before: set[str],
        extra: exp.Expression | None = None,
    ) -> exp.Select:
        """The query's FROM and its joins before `index`, with the filters on those tables."""
        partial = select.node.copy()
        partial.set("joins", [j.node.copy() for j in select.joins[:index]])
        for arg in ("group", "having", "order", "limit", "offset", "distinct"):
            partial.set(arg, None)
        partial.set("expressions", [exp.Star()])
        kept = [c.node for c in select.conditions_on(before)]
        where = and_all([*kept, *([extra] if extra is not None else [])])
        partial.set("where", exp.Where(this=where) if where is not None else None)
        for key_arg in ("with_", "with"):
            partial.set(key_arg, None) if key_arg in partial.args else None
        return partial

    def _report(
        self,
        query: exp.Select,
        lost: Source,
        other: Source,
        condition: exp.Expression | None,
    ) -> None:
        """Count the distinct rows of `lost` in `query` (plus `condition`) and report them."""
        if condition is not None:
            where = query.args.get("where")
            combined = and_all([*([where.this] if where is not None else []), condition])
            query.set("where", exp.Where(this=combined) if combined is not None else None)
        keys = key_columns(lost, self.schema, self.dialect)
        if keys and len(keys) == 1:
            key = exp.column(keys[0], table=lost.alias)
            query.set("expressions", [exp.Count(this=exp.Distinct(expressions=[key]))])
        else:
            query.set("expressions", [exp.Count(this=exp.Star())])
        count = self.count(with_ctes(query, self.shape))
        if count:
            text = f"{count:,} {lost.name} rows have no matching {other.name}, so they are left out"
            self.lines.append(ReceiptLine("unmatched", text, count=count, table=lost.name))

    def filters(self, select: SelectShape) -> None:
        conditions: list[Condition] = [c for c in select.conditions if not c.outer]
        others = [
            Condition(n, frozenset(), outer=False)
            for j in select.joins
            if j.kind == "inner"
            for n in j.other
        ]
        shown = [*conditions, *others]
        for condition in shown[:MAX_FILTERS]:
            text = describe_condition(condition.node, select, self.dialect)
            if condition.clause == "having":
                text = f"after grouping: {text}"
            self.lines.append(
                ReceiptLine("filter", text, source=origin(condition.node, self.context))
            )
        if len(shown) > MAX_FILTERS:
            self.lines.append(ReceiptLine("note", f"{len(shown) - MAX_FILTERS} more conditions"))
            self.complete = False
        if select.correlated:
            return
        for condition in conditions:
            if condition.clause != "where":
                continue
            column = _nullable_column(condition.node, select, self.schema)
            if column is None:
                continue
            others_ = [c.node for c in conditions if c is not condition and c.clause == "where"]
            query = count_rows_of(_without_where(select), self.shape, *others_, _is_null(column))
            count = self.count(query)
            if count:
                name = _column_name(column, select)
                text = (
                    f"{count:,} rows have no {name}, so "
                    f"“{describe_condition(condition.node, select, self.dialect)}” leaves them out"
                )
                self.lines.append(
                    ReceiptLine(
                        "empty", text, count=count, table=name.split(".")[0], column=column.name
                    )
                )

    def measures(self, select: SelectShape) -> None:
        if select.group_by:
            names = [
                _column_name(g, select) or _display(g, select, self.dialect)
                for g in select.group_by
            ]
            self.lines.append(ReceiptLine("group", f"one row per {', '.join(names)}"))
        grain: str | None = None
        for aggregate in _top_aggregates(select):
            detail = None
            if (
                aggregate.counts_rows
                and aggregate.kind in ("count", "sum")
                and not aggregate.distinct
            ):
                if grain is None and not select.correlated:
                    alias = counted_row(select, self.shape, self.schema, self.budget)
                    grain = select.sources[alias].name if alias else ""
                if grain:
                    detail = f"counts one row per {grain} row"
            text = _display(aggregate.node, select, self.dialect)
            self.lines.append(ReceiptLine("measure", text, detail=detail))
            if select.correlated:
                continue
            for value in aggregate.values:
                column = exp.column(value.column, table=value.source)
                if not _nullable(column, select, self.schema):
                    continue
                count = self.count(count_rows_of(select, self.shape, _is_null(column)))
                if count:
                    name = _column_name(column, select) or value.column
                    text = f"{count:,} rows have no {name}, so {text} leaves them out"
                    self.lines.append(
                        ReceiptLine(
                            "empty",
                            text,
                            count=count,
                            table=name.split(".")[0],
                            column=value.column,
                        )
                    )

    def rows(self, select: SelectShape) -> None:
        if select.correlated:
            return
        count = self.count(count_rows_of(select, self.shape))
        if count is None:
            self.lines.append(ReceiptLine("rows", "rows used: not counted (it took too long)"))
            return
        before = " before grouping" if select.group_by else ""
        word = "row" if count == 1 else "rows"
        self.lines.append(
            ReceiptLine(
                "rows", f"{count:,} {word} matched the joins and filters{before}", count=count
            )
        )

    def order(self, select: SelectShape) -> None:
        node = select.node
        order = node.args.get("order")
        limit = node.args.get("limit")
        limit_value = _literal(limit.expression) if limit is not None and limit.expression else None
        if order is None and limit_value is None:
            return
        keys = []
        outputs = {
            p.alias: p.this for p in node.expressions if isinstance(p, exp.Alias) and p.alias
        }
        for ordered in order.expressions if order is not None else []:
            target = ordered.this
            if (
                isinstance(target, exp.Column)
                and not target.table
                and re.fullmatch(r"_col_\d+", target.name)
                and target.name in outputs
            ):
                target = outputs[target.name]  # ORDER BY 2: name what the second column holds
            name = _display(target, select, self.dialect)
            keys.append(f"{name}, {'highest' if ordered.args.get('desc') else 'lowest'} first")
        if limit_value and keys:
            text = f"top {limit_value} by {'; then '.join(keys)}"
        elif limit_value:
            text = f"first {limit_value} rows"
        else:
            text = f"sorted by {'; then '.join(keys)}"
        self.lines.append(ReceiptLine("order", text))


def _without_where(select: SelectShape) -> SelectShape:
    """`select` with no conditions, so a count can choose exactly which ones apply."""
    return SelectShape(
        select.node,
        select.root,
        select.correlated,
        select.base,
        select.sources,
        select.joins,
        [],
        select.aggregates,
        select.group_by,
    )


def _top_aggregates(select: SelectShape) -> list[Aggregate]:
    """Aggregates in the SELECT list (not in HAVING or ORDER BY), outermost only."""
    found = []
    for aggregate in select.aggregates:
        node = aggregate.node
        if node.find_ancestor(exp.Having, exp.Order) is not None:
            continue
        if any(
            node is not a.node and node.find_ancestor(type(a.node)) is a.node
            for a in select.aggregates
        ):
            continue
        found.append(aggregate)
    return found


def build_receipt(
    sql: str,
    database: Database,
    schema: Schema,
    context: ReceiptContext,
    join_check: JoinCheck | None = None,
    budget_s: float = DEFAULT_BUDGET_S,
) -> Receipt | None:
    """The receipt for `sql`, or None when the query cannot be read."""
    shape = (join_check.shape if join_check else None) or parse_shape(sql, schema, database.dialect)
    if shape is None:
        return None
    builder = _Builder(shape, schema, database, context, Budget(database, budget_s))
    builder.tables()
    for choice in context.saved:
        builder.lines.append(
            ReceiptLine(
                "saved",
                f"“{choice.term}” means {choice.choice}",
                detail="your saved choice for this database",
                choice_id=choice.id,
            )
        )
    select = shape.root
    if select is None:
        builder.lines.append(
            ReceiptLine("note", "this query combines several parts, so only its tables are listed")
        )
        return Receipt(tuple(builder.lines), complete=False)
    builder.joins(select, join_check)
    builder.filters(select)
    builder.measures(select)
    builder.rows(select)
    builder.order(select)
    if join_check is not None and not join_check.checked:
        builder.complete = False
    return Receipt(tuple(builder.lines), builder.complete)


def discloses(receipt: Receipt | None, kind: str, table: str | None, column: str | None) -> bool:
    """True when the receipt names rows left out: with `column` empty, or of `table` unmatched."""
    if receipt is None:
        return False
    for line in receipt.lines:
        if not line.count:
            continue
        if kind == "empty" and line.kind == "empty" and line.column == column:
            return True
        if kind == "unmatched" and line.kind == "unmatched" and line.table == table:
            return True
    return False


def receipt_text(receipt: Receipt) -> list[str]:
    """The receipt as plain lines, for the terminal."""
    labels = {
        "choice": "your choice",
        "question": "your words",
        "saved": "your saved choice",
        "definition": "definition",
        "date": "date resolved",
        "assumed": "assumed",
    }
    marks = {"ok": "ok", "warn": "WARNING", "unknown": "not checked"}
    out = []
    for line in receipt.lines:
        text = f"{line.kind}: {line.text}"
        if line.detail:
            text += f" ({line.detail})"
        if line.source:
            text += f" [{labels[line.source]}]"
        if line.status == "warn":
            text += f" [{marks['warn']}]"
        out.append(text)
    return out
