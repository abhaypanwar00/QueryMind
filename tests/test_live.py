"""Live MySQL and PostgreSQL databases, against real servers.

Set QUERYMIND_TEST_MYSQL_URL and/or QUERYMIND_TEST_PG_URL to an admin URL (CI does), for example
mysql+pymysql://root@127.0.0.1:3306/ or postgresql+psycopg://postgres:postgres@localhost/querymind.
Each test gets a fresh database (MySQL) or schema (PostgreSQL), dropped afterwards. The tests
connect as the admin user on purpose: writes must fail even for a user that is allowed to write.
"""

import os
import re
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text

from fakes import HashEmbedding, RecordingModel
from querymind.agent import AgentConfig, AgentPipeline
from querymind.live import ConnectionInfo, LiveDatabase
from querymind.llm import LLM
from querymind.retrieval import SchemaRetriever
from querymind.sandbox import SQLExecutionError

SERVERS = {
    "mysql": os.environ.get("QUERYMIND_TEST_MYSQL_URL"),
    "postgres": os.environ.get("QUERYMIND_TEST_PG_URL"),
}

SHOP = [
    "CREATE TABLE customers (id INTEGER PRIMARY KEY, name VARCHAR(50) NOT NULL, city VARCHAR(50))",
    # A table-level FOREIGN KEY: MySQL before 9.0 ignores a REFERENCES clause on the column itself.
    "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, amount DECIMAL(10, 2), "
    "placed DATE, FOREIGN KEY (customer_id) REFERENCES customers(id))",
    "INSERT INTO customers VALUES (1, 'Ada', 'Leeds'), (2, 'Grace', NULL), (3, 'Alan', 'Bath')",
    "INSERT INTO orders VALUES (1, 1, 10.50, '2025-01-03'), (2, 1, 4.50, '2025-02-01'), "
    "(3, 2, 20.00, '2025-03-09')",
]


def _info(url: str, dialect: str, name: str, **changes: str) -> ConnectionInfo:
    parsed = make_url(url)
    values = {
        "dialect": dialect,
        "host": parsed.host or "localhost",
        "port": parsed.port or (3306 if dialect == "mysql" else 5432),
        "database": name if dialect == "mysql" else parsed.database,
        "username": parsed.username or "",
        "password": parsed.password or "",
        "schema": "" if dialect == "mysql" else name,
        "ssl": "disable",
    }
    return ConnectionInfo(**(values | changes))


@pytest.fixture(
    params=[d for d, url in SERVERS.items() if url]
    or [pytest.param("none", marks=pytest.mark.skip(reason="no live test servers configured"))]
)
def live(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[LiveDatabase]:
    dialect, url = request.param, SERVERS[request.param]
    name = f"qm_{uuid.uuid4().hex[:10]}"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f"CREATE {'DATABASE' if dialect == 'mysql' else 'SCHEMA'} {name}"))
    target = url.rstrip("/") + f"/{name}" if dialect == "mysql" else url
    setup = create_engine(target)
    with setup.begin() as conn:
        if dialect == "postgres":
            conn.execute(text(f"SET search_path TO {name}"))
        for statement in SHOP:
            conn.execute(text(statement))
    setup.dispose()
    database = LiveDatabase(
        _info(url, dialect, name), key=f"test:{name}", label=name, docs_path=tmp_path / "n.toml"
    )
    database.test_admin_url = url  # type: ignore[attr-defined]
    database.test_name = name  # type: ignore[attr-defined]
    try:
        yield database
    finally:
        database.dispose()
        with admin.connect() as conn:
            kind = "DATABASE" if dialect == "mysql" else "SCHEMA"
            conn.execute(text(f"DROP {kind} {name}{' CASCADE' if dialect == 'postgres' else ''}"))
        admin.dispose()


def test_schema_keys_samples_and_values(live: LiveDatabase) -> None:
    schema = live.load_schema()
    assert [t.name for t in schema.tables] == ["customers", "orders"]
    customers, orders = schema.tables
    assert [(c.name, c.primary_key, c.not_null) for c in customers.columns][:2] == [
        ("id", True, True),
        ("name", False, True),
    ]
    assert [(fk.column, fk.ref_table, fk.ref_column) for fk in orders.foreign_keys] == [
        ("customer_id", "customers", "id")
    ]
    assert orders.ddl.startswith("CREATE TABLE") and "FOREIGN KEY" in orders.ddl
    assert (1, 1, 10.5, "2025-01-03") in orders.sample_rows  # plain numbers and ISO dates
    with live.reader() as reader:
        assert sorted(reader.distinct_values("customers", "city", 10, text_only=True)) == [
            "Bath",
            "Leeds",
        ]
        assert reader.distinct_values("orders", "amount", 10, text_only=True) == []
        assert len(reader.distinct_values("orders", "amount", 10)) == 3
    assert set(live.table_rows(["customers", "orders"])) == {"customers", "orders"}


def test_queries_run_and_rows_are_capped(live: LiveDatabase) -> None:
    result = live.execute("SELECT SUM(amount) AS total FROM orders")
    assert result.columns == ("total",) and result.rows == [(35,)]
    capped = live.execute("SELECT id FROM orders ORDER BY id", max_rows=2)
    assert capped.rows == [(1,), (2,)] and capped.truncated


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO customers VALUES (9, 'Eve', NULL)",
        "UPDATE customers SET city = 'X'",
        "DELETE FROM orders",
        "DROP TABLE orders",
        "SELECT 1; DELETE FROM orders",
        "SET autocommit = 1",
    ],
)
def test_writes_are_refused_before_they_run(live: LiveDatabase, sql: str) -> None:
    with pytest.raises(SQLExecutionError):
        live.execute(sql)
    assert live.execute("SELECT COUNT(*) FROM orders").rows == [(3,)]


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO customers VALUES (9, 'Eve', NULL)",
        "UPDATE customers SET city = 'X'",
        "DELETE FROM orders",
        "CREATE TABLE stolen (a INTEGER)",
        "DROP TABLE orders",
    ],
)
def test_the_server_refuses_writes_even_without_the_check(live: LiveDatabase, sql: str) -> None:
    with pytest.raises(SQLExecutionError):
        live._run(sql, 5, None)  # skipping the SELECT-only check on purpose
    assert live.execute("SELECT COUNT(*) FROM orders").rows == [(3,)]
    assert live.execute("SELECT COUNT(*) FROM customers WHERE city = 'X'").rows == [(0,)]
    assert [t.name for t in live.load_schema(0).tables] == ["customers", "orders"]


def test_slow_queries_time_out(live: LiveDatabase) -> None:
    slow = (
        "SELECT COUNT(*) FROM information_schema.COLUMNS a, information_schema.COLUMNS b, "
        "information_schema.COLUMNS c"
        if live.dialect == "mysql"
        else "SELECT COUNT(*) FROM generate_series(1, 500000000)"
    )
    with pytest.raises(SQLExecutionError, match=r"timed out after 0\.5s"):
        live.execute(slow, timeout_s=0.5)
    assert live.execute("SELECT 1").rows == [(1,)]  # the connection is still usable


def test_check_warns_when_the_user_can_write(live: LiveDatabase) -> None:
    report = live.check()
    assert report["tables"] == 2 and re.fullmatch(r"\d+(\.\d+)+", report["version"])
    assert any("can change data" in w for w in report["warnings"])


def test_check_is_quiet_for_a_read_only_user(live: LiveDatabase, tmp_path: Path) -> None:
    url, name = live.test_admin_url, live.test_name  # type: ignore[attr-defined]
    user, password = f"r_{name}", "reader-pass"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        if live.dialect == "mysql":
            conn.execute(text(f"CREATE USER '{user}'@'%' IDENTIFIED BY '{password}'"))
            conn.execute(text(f"GRANT SELECT ON {name}.* TO '{user}'@'%'"))
        else:
            conn.execute(text(f"CREATE ROLE {user} LOGIN PASSWORD '{password}'"))
            conn.execute(text(f"GRANT USAGE ON SCHEMA {name} TO {user}"))
            conn.execute(text(f"GRANT SELECT ON ALL TABLES IN SCHEMA {name} TO {user}"))
    reader = LiveDatabase(
        _info(url, live.dialect, name, username=user, password=password),
        key="test:reader",
        label="reader",
        docs_path=tmp_path / "r.toml",
    )
    try:
        assert reader.check()["warnings"] == []
    finally:
        reader.dispose()
        with admin.connect() as conn:
            if live.dialect == "mysql":
                conn.execute(text(f"DROP USER '{user}'@'%'"))
            else:
                conn.execute(text(f"DROP OWNED BY {user}"))
                conn.execute(text(f"DROP ROLE {user}"))
        admin.dispose()


def test_wrong_passwords_are_reported_without_the_password(live: LiveDatabase) -> None:
    url, name = live.test_admin_url, live.test_name  # type: ignore[attr-defined]
    wrong = LiveDatabase(
        _info(url, live.dialect, name, password="not-the-password-123"),
        key="test:wrong",
        label="wrong",
        docs_path=Path("unused"),
    )
    try:
        with pytest.raises(SQLExecutionError) as caught:
            wrong.check()
        assert "not-the-password-123" not in str(caught.value)
    finally:
        wrong.dispose()


def test_the_agent_answers_from_a_live_database(live: LiveDatabase) -> None:
    sql = "SELECT SUM(amount) AS total FROM orders WHERE customer_id = 1"
    agent = AgentPipeline(
        LLM(RecordingModel(responses=[f"```sql\n{sql}\n```"])),
        AgentConfig(use_llm_critic=False),
        retriever=SchemaRetriever(embedding_function=HashEmbedding()),
    )
    prediction = agent.predict("How much did Ada spend?", live)
    assert prediction.sql == sql and prediction.error is None
    assert live.execute(prediction.sql).rows == [(15,)]


def test_the_join_check_runs_on_live_databases(live: LiveDatabase) -> None:
    from querymind.fanout import check_joins

    schema = live.load_schema()
    repeated = check_joins(
        "SELECT SUM(LENGTH(c.name)) FROM customers c JOIN orders o ON o.customer_id = c.id",
        live,
        schema,
    )
    [rep] = repeated.repetitions
    assert (rep.measure, rep.via, rep.rows, rep.distinct) == ("customers", "orders", 3, 2)
    assert rep.honest_total == 8  # Ada and Grace once each
    safe = check_joins(
        "SELECT c.city, SUM(o.amount) FROM orders o JOIN customers c ON c.id = o.customer_id "
        "GROUP BY c.city",
        live,
        schema,
    )
    assert safe.repetitions == [] and safe.checked


def test_receipt_counts_run_on_live_databases(live: LiveDatabase) -> None:
    from querymind.receipt import ReceiptContext, build_receipt, discloses

    receipt = build_receipt(
        "SELECT c.city, COUNT(o.id) FROM customers c JOIN orders o ON o.customer_id = c.id "
        "WHERE c.city <> 'Leeds' GROUP BY c.city ORDER BY 2 DESC LIMIT 3",
        live,
        live.load_schema(),
        ReceiptContext("orders per city outside Leeds"),
    )
    assert receipt is not None and receipt.complete
    texts = {line.kind: line.text for line in receipt.lines}
    assert texts["rows"] == "0 rows matched the joins and filters before grouping"
    assert texts["order"] == "top 3 by COUNT(orders.id), highest first"
    assert discloses(receipt, "unmatched", "customers", None)  # Alan (Bath) has no orders...
    assert discloses(receipt, "empty", None, "city")  # ...and Grace has no city
