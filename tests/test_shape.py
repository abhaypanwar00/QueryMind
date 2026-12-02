import pytest

from querymind.schema import Column, ForeignKey, Schema, Table
from querymind.shape import ColumnRef, parse_shape


def _table(name: str, *columns: str, pk: str = "id") -> Table:
    cols = tuple(Column(c, "INTEGER", c == pk, False) for c in columns)
    return Table(name, cols, (), "", ())


SCHEMA = Schema(
    (
        _table("orders", "id", "customer_id", "fee", "status"),
        _table("items", "id", "order_id", "qty"),
        Table(
            "payments",
            (Column("id", "INTEGER", True, False), Column("order_id", "INTEGER", False, False)),
            (ForeignKey("order_id", "orders", "id"),),
            "",
            (),
        ),
        _table("customers", "id", "segment"),
    )
)


def test_tables_aliases_joins_and_conditions() -> None:
    shape = parse_shape(
        "SELECT SUM(o.fee) FROM orders o JOIN items i ON i.order_id = o.id "
        "WHERE i.qty > 1 AND o.status = 'paid'",
        SCHEMA,
    )
    assert shape is not None and not shape.union
    root = shape.root
    assert root is not None and root.base == "o"
    assert {a: s.name for a, s in root.sources.items()} == {"o": "orders", "i": "items"}
    [join] = root.joins
    assert (join.source, join.kind) == ("i", "inner")
    [edge] = join.edges
    assert (edge.left, edge.right) == (ColumnRef("o", "id"), ColumnRef("i", "order_id"))
    [agg] = root.aggregates
    assert (agg.kind, agg.distinct, agg.columns) == ("sum", False, (ColumnRef("o", "fee"),))
    assert agg.repeat_sensitive
    assert [sorted(c.sources) for c in root.conditions] == [["i"], ["o"]]
    assert [c.node.sql() for c in root.conditions_on({"o"})] == ["o.status = 'paid'"]


def test_unaliased_tables_and_using() -> None:
    root = parse_shape("SELECT COUNT(*) FROM orders JOIN items USING (id)", SCHEMA).root
    assert root.base == "orders"
    [join] = root.joins
    assert [(e.left.column, e.right.column) for e in join.edges] == [("id", "id")]
    [agg] = root.aggregates
    assert agg.kind == "count" and agg.columns == ()


def test_comma_joins_take_their_keys_from_where() -> None:
    root = parse_shape(
        "SELECT SUM(fee) FROM orders o, items i WHERE i.order_id = o.id", SCHEMA
    ).root
    [join] = root.joins
    assert join.kind == "inner" and join.edges[0].right == ColumnRef("i", "order_id")


def test_left_join_keeps_other_on_conditions() -> None:
    root = parse_shape(
        "SELECT o.id, COUNT(i.id) FROM orders o LEFT JOIN items i ON i.order_id = o.id "
        "AND i.qty > 2 GROUP BY o.id",
        SCHEMA,
    ).root
    [join] = root.joins
    assert join.kind == "left" and [n.sql() for n in join.other] == ["i.qty > 2"]
    assert [e.sql() for e in root.group_by] == ["o.id"]


def test_distinct_and_min_max_do_not_count_repeats() -> None:
    root = parse_shape(
        "SELECT COUNT(DISTINCT o.id), MAX(o.fee), MIN(i.qty) FROM orders o "
        "JOIN items i ON i.order_id = o.id",
        SCHEMA,
    ).root
    assert [a.repeat_sensitive for a in root.aggregates] == [False, False, False]


def test_window_functions_are_not_aggregates() -> None:
    root = parse_shape("SELECT id, SUM(fee) OVER (PARTITION BY status) FROM orders", SCHEMA).root
    assert root.aggregates == []


def test_subquery_grouped_by_its_join_key_is_unique() -> None:
    shape = parse_shape(
        "SELECT SUM(o.fee), SUM(t.n) FROM orders o JOIN "
        "(SELECT order_id, SUM(qty) AS n FROM items GROUP BY order_id) t ON t.order_id = o.id",
        SCHEMA,
    )
    root = shape.root
    derived = root.sources["t"]
    assert derived.table is None and derived.unique_keys == (frozenset({"order_id"}),)
    assert len(shape.selects) == 2


def test_cte_with_distinct_and_single_row_aggregates() -> None:
    root = parse_shape(
        "WITH a AS (SELECT DISTINCT order_id FROM items), b AS (SELECT COUNT(*) AS n FROM items) "
        "SELECT COUNT(*) FROM orders o JOIN a ON a.order_id = o.id CROSS JOIN b",
        SCHEMA,
    ).root
    assert root.sources["a"].unique_keys == (frozenset({"order_id"}),)
    assert root.sources["b"].unique_keys == (frozenset(),)
    assert [j.kind for j in root.joins] == ["inner", "cross"]


def test_correlated_subqueries_are_marked() -> None:
    shape = parse_shape(
        "SELECT SUM(o.fee) FROM orders o WHERE EXISTS "
        "(SELECT 1 FROM items i WHERE i.order_id = o.id AND i.qty > 1)",
        SCHEMA,
    )
    inner = next(s for s in shape.selects if not s.root)
    assert inner.correlated
    assert [c.outer for c in inner.conditions] == [True, False]
    root = shape.root
    assert not root.correlated and [c.sources for c in root.conditions] == [frozenset({"o"})]


def test_union_is_flagged_and_has_no_root() -> None:
    shape = parse_shape("SELECT id FROM orders UNION SELECT id FROM items", SCHEMA)
    assert shape.union and shape.root is None and len(shape.selects) == 2


@pytest.mark.parametrize(
    ("dialect", "sql"),
    [
        ("mysql", "SELECT SUM(`o`.`fee`) FROM `orders` AS `o` JOIN items i ON i.order_id = o.id"),
        (
            "postgres",
            'SELECT SUM("o"."fee") FROM "orders" AS "o" JOIN items i ON i.order_id = o.id',
        ),
    ],
)
def test_live_dialects(dialect: str, sql: str) -> None:
    root = parse_shape(sql, SCHEMA, dialect).root
    assert root.joins[0].edges[0].right == ColumnRef("i", "order_id")


@pytest.mark.parametrize("sql", ["SELECT FROM WHERE", "SELECT 1; SELECT 2", "DELETE FROM orders"])
def test_unreadable_queries_give_none(sql: str) -> None:
    assert parse_shape(sql, SCHEMA) is None
