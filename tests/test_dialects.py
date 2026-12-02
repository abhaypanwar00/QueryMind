from pathlib import Path

import pytest

from querymind.critic import read_only_problem, review_prompt, static_issues
from querymind.pipeline import SYSTEM_PROMPT, build_messages, system_prompt
from querymind.schema import load_schema, quote_identifier
from querymind.values import ValueMatch, render_matches


def test_sqlite_prompts_are_unchanged_and_others_name_their_engine() -> None:
    assert system_prompt() == SYSTEM_PROMPT
    assert "SQLite" in SYSTEM_PROMPT and "double quotes." in SYSTEM_PROMPT
    mysql = system_prompt("mysql")
    assert "writes MySQL queries" in mysql and "in backticks" in mysql and "DATE_FORMAT" in mysql
    assert "PostgreSQL" in system_prompt("postgres") and "::numeric" in system_prompt("postgres")
    assert review_prompt("mysql").startswith("You review MySQL queries")
    assert build_messages("q", "schema", dialect="postgres")[0].content == system_prompt("postgres")


def test_identifiers_are_quoted_per_dialect() -> None:
    assert quote_identifier("order lines") == '"order lines"'
    assert quote_identifier("order`s", "mysql") == "`order``s`"
    match = ValueMatch("order lines", "note", "first", "first", True)
    assert render_matches([match], "mysql") == "- `order lines`.`note`: 'first'"


@pytest.mark.parametrize("dialect", ["mysql", "postgres"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT name FROM customers",
        "WITH c AS (SELECT city FROM customers) SELECT COUNT(*) FROM c",
        "SELECT c.name, SUM(o.amount) FROM customers c JOIN orders o ON o.customer_id = c.id "
        "GROUP BY c.name ORDER BY 2 DESC LIMIT 5",
    ],
)
def test_ordinary_queries_pass_on_live_databases(shop: Path, dialect: str, sql: str) -> None:
    assert static_issues(sql, load_schema(shop), dialect) == []


@pytest.mark.parametrize(
    ("dialect", "sql", "message"),
    [
        ("mysql", "SELECT * INTO OUTFILE '/tmp/x' FROM customers", "could not be read"),
        ("mysql", "SELECT name FROM customers; DELETE FROM customers", "exactly one"),
        ("mysql", "CALL refresh()", "read-only SELECT"),
        ("mysql", "SHOW TABLES", "read-only SELECT"),
        ("postgres", "SET search_path TO other", "read-only SELECT"),
        ("postgres", "LOCK TABLE customers", "read-only SELECT"),
        ("postgres", "COPY customers TO STDOUT", "read-only SELECT"),
        ("postgres", "SELECT name INTO copy FROM customers", "INTO"),
        ("mysql", "SELECT name FROM customers FOR UPDATE", "Row locks"),
        ("mysql", "SELECT SLEEP(10)", "sleep()"),
        ("mysql", "SELECT LOAD_FILE('/etc/passwd')", "load_file()"),
        ("postgres", "SELECT pg_terminate_backend(42)", "pg_terminate_backend()"),
        ("postgres", "SELECT pg_advisory_lock(1)", "pg_advisory_lock()"),
        (
            "postgres",
            "SELECT name FROM customers WHERE lo_import('/etc/passwd') > 0",
            "lo_import()",
        ),
        ("postgres", "SELECT * FROM (SELECT set_config('a', 'b', false)) s", "set_config()"),
    ],
)
def test_live_databases_refuse_anything_but_plain_reads(
    shop: Path, dialect: str, sql: str, message: str
) -> None:
    problems = static_issues(sql, load_schema(shop), dialect)
    assert len(problems) == 1 and message in problems[0], problems


@pytest.mark.parametrize(
    ("dialect", "sql", "name"),
    [
        # dblink opens a second, ordinary connection: it could write despite READ ONLY.
        ("postgres", "SELECT dblink_exec('dbname=shop', 'DROP TABLE orders')", "dblink_exec"),
        ("postgres", "SELECT * FROM dblink_connect('host=10.0.0.1')", "dblink_connect"),
        ("postgres", "SELECT public.dblink_exec('x', 'DELETE FROM orders')", "dblink_exec"),
        ("postgres", "SELECT \"dblink_exec\"('x', 'y')", "dblink_exec"),
        # These run SQL written inside a string, out of sight of every other check.
        (
            "postgres",
            "SELECT query_to_xml('SELECT pg_read_file(''/etc/passwd'')', true, false, '')",
            "query_to_xml",
        ),
        (
            "postgres",
            "SELECT QUERY_TO_XML_AND_XMLSCHEMA('SELECT 1', true, false, '')",
            "query_to_xml_and_xmlschema",
        ),
        ("postgres", "SELECT cursor_to_xml('c', 1, true, false, '')", "cursor_to_xml"),
        # Server files and directories, and server administration.
        ("postgres", "SELECT pg_ls_logdir()", "pg_ls_logdir"),
        ("postgres", "SELECT * FROM pg_catalog.pg_ls_waldir()", "pg_ls_waldir"),
        ("postgres", "SELECT pg_read_binary_file('/etc/passwd')", "pg_read_binary_file"),
        ("postgres", "SELECT pg_file_write('/tmp/x', 'y', false)", "pg_file_write"),
        ("postgres", "SELECT pg_logdir_ls()", "pg_logdir_ls"),
        ("postgres", "SELECT pg_signal_backend(1, 15)", "pg_signal_backend"),
        ("postgres", "SELECT pg_promote()", "pg_promote"),
        (
            "postgres",
            "SELECT pg_create_logical_replication_slot('s', 'p')",
            "pg_create_logical_replication_slot",
        ),
        ("postgres", "SELECT pg_drop_replication_slot('s')", "pg_drop_replication_slot"),
        ("postgres", "SELECT pg_replication_origin_create('o')", "pg_replication_origin_create"),
        ("mysql", "SELECT sys_exec('id')", "sys_exec"),
        ("mysql", "SELECT sys_eval('id')", "sys_eval"),
    ],
)
def test_functions_that_reach_outside_a_read_only_query_are_refused(
    dialect: str, sql: str, name: str
) -> None:
    problem = read_only_problem(sql, dialect)
    assert problem is not None and f"{name}()" in problem, problem


def test_ordinary_functions_with_similar_names_still_work() -> None:
    assert read_only_problem("SELECT lower(name), length(name) FROM customers", "postgres") is None
    assert read_only_problem("SELECT xmlelement(name x, 'y')", "postgres") is None


def test_unknown_names_are_reported_in_mysql_syntax(shop: Path) -> None:
    schema = load_schema(shop)
    assert "does not exist" in static_issues("SELECT `nme` FROM customers", schema, "mysql")[0]
    assert static_issues("SELECT `name` FROM `customers`", schema, "mysql") == []


@pytest.fixture
def shop(tmp_path: Path) -> Path:
    import sqlite3
    from contextlib import closing

    path = tmp_path / "shop.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            "CREATE TABLE customers (id INTEGER PRIMARY KEY, name TEXT, city TEXT);"
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, customer_id INTEGER, amount REAL);"
        )
    return path
