import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from fakes import HashEmbedding
from querymind.retrieval import (
    SchemaRetriever,
    build_documents,
    fingerprint,
    join_tables,
    mentioned_tables,
)
from querymind.schema import load_schema


@pytest.fixture
def school_db(tmp_path: Path) -> Path:
    """students -> enrolments -> courses, plus an unrelated table."""
    path = tmp_path / "school.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE students (id INTEGER PRIMARY KEY, full_name TEXT, home_town TEXT);
            CREATE TABLE courses (id INTEGER PRIMARY KEY, title TEXT, credits INTEGER);
            CREATE TABLE enrolments (
                student_id INTEGER REFERENCES students(id),
                course_id INTEGER REFERENCES courses(id),
                grade TEXT
            );
            CREATE TABLE weather (day TEXT, rainfall REAL);
            INSERT INTO students VALUES
                (1, 'Ada Lovelace', 'London'), (2, 'Alan Turing', 'Wilmslow');
            INSERT INTO courses VALUES (1, 'Algebra', 5), (2, 'Poetry', 3);
            INSERT INTO enrolments VALUES (1, 1, 'A'), (2, 2, 'B');
            INSERT INTO weather VALUES ('2026-01-01', 1.5);
            """
        )
    return path


def test_documents_cover_every_table_and_column(school_db: Path) -> None:
    docs = build_documents(load_schema(school_db), school_db)
    assert len(docs) == 4 + 11
    by_id = {d.id: d.text for d in docs}
    assert by_id["t:courses"] == "Table courses. Columns: id, title, credits"
    assert by_id["c:students.home_town"] == (
        "students.home_town (TEXT). Example values: London, Wilmslow"
    )


def test_fingerprint_changes_with_the_schema(school_db: Path) -> None:
    before = fingerprint(build_documents(load_schema(school_db), school_db))
    assert before == fingerprint(build_documents(load_schema(school_db), school_db))
    with closing(sqlite3.connect(school_db)) as conn, conn:
        conn.execute("ALTER TABLE courses ADD COLUMN level TEXT")
    assert before != fingerprint(build_documents(load_schema(school_db), school_db))


def test_mentioned_tables_matches_names_in_the_question(school_db: Path) -> None:
    schema = load_schema(school_db)
    assert mentioned_tables(schema, "What is each student's home town?") == {"students"}
    assert mentioned_tables(schema, "Total rainfall and credits") == {"weather", "courses"}
    assert mentioned_tables(schema, "id of the day") == set()  # short names are ignored


def test_join_tables_adds_the_bridge_table(school_db: Path) -> None:
    schema = load_schema(school_db)
    assert join_tables(schema, {"students", "courses"}) == {"students", "courses", "enrolments"}
    assert join_tables(schema, {"students", "weather"}) == {"students", "weather"}


def test_retrieve_adds_mentioned_and_join_tables_in_schema_order(school_db: Path) -> None:
    retriever = SchemaRetriever(top_columns=0, top_tables=0, embedding_function=HashEmbedding())
    question = "Which course title did each full name take?"
    context = retriever.retrieve(load_schema(school_db), school_db, question)
    assert context.tables == ["courses", "enrolments", "students"]


def test_retrieve_uses_vector_search(school_db: Path) -> None:
    # No table or column is named in the question; only the example value 2026-01-01 matches.
    retriever = SchemaRetriever(top_columns=1, top_tables=0, embedding_function=HashEmbedding())
    context = retriever.retrieve(load_schema(school_db), school_db, "What about 2026-01-01?")
    assert context.tables == ["weather"]


def test_index_is_persisted_and_rebuilt_after_schema_change(
    tmp_path: Path, school_db: Path
) -> None:
    index = tmp_path / "index"
    for _ in range(2):
        retriever = SchemaRetriever(index, embedding_function=HashEmbedding())
        retriever.retrieve(load_schema(school_db), school_db, "rainfall")
    [before] = [c.name for c in retriever._client.list_collections()]

    with closing(sqlite3.connect(school_db)) as conn, conn:
        conn.execute("CREATE TABLE teachers (id INTEGER, name TEXT)")
    retriever = SchemaRetriever(index, embedding_function=HashEmbedding())
    retriever.retrieve(load_schema(school_db), school_db, "teachers")
    [after] = [c.name for c in retriever._client.list_collections()]  # the old index is deleted
    assert after != before


def test_values_the_question_mentions_are_returned_and_select_their_table(
    school_db: Path,
) -> None:
    retriever = SchemaRetriever(top_columns=0, top_tables=0, embedding_function=HashEmbedding())
    context = retriever.retrieve(load_schema(school_db), school_db, "Who took Poetry?")
    assert context.tables == ["courses"]
    assert [(m.table, m.column, m.value) for m in context.values] == [
        ("courses", "title", "Poetry")
    ]
    off = SchemaRetriever(
        top_columns=0, top_tables=0, embedding_function=HashEmbedding(), use_values=False
    )
    assert off.retrieve(load_schema(school_db), school_db, "Who took Poetry?").values == []


def test_drop_deletes_a_databases_stored_index(tmp_path: Path, school_db: Path) -> None:
    retriever = SchemaRetriever(tmp_path / "index", embedding_function=HashEmbedding())
    retriever.retrieve(load_schema(school_db), school_db, "rainfall")
    assert retriever._client.list_collections()
    retriever.drop(school_db)
    assert retriever._client.list_collections() == []


def test_each_database_has_its_own_index_even_with_identical_content(
    school_db: Path, tmp_path: Path
) -> None:
    # Two people uploading the same file must not share an index: deleting one person's database
    # would otherwise delete the index the other is still using.
    copy = tmp_path / "copy" / "school.sqlite"
    copy.parent.mkdir()
    copy.write_bytes(school_db.read_bytes())
    retriever = SchemaRetriever(tmp_path / "index", embedding_function=HashEmbedding())
    schema = load_schema(school_db)
    retriever.retrieve(schema, school_db, "Which students took Algebra?")
    retriever.retrieve(schema, copy, "Which students took Algebra?")
    assert len(retriever._client.list_collections()) == 2

    retriever.drop(school_db)
    assert len(retriever._client.list_collections()) == 1
    found = retriever.retrieve(schema, copy, "Which students took Algebra?")
    assert "students" in found.tables
