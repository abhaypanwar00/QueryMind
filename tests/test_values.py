import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from querymind.schema import load_schema
from querymind.values import ValueIndex, ValueMatch, normalise, render_matches, tier


@pytest.fixture
def index(tmp_path: Path) -> ValueIndex:
    path = tmp_path / "meals.sqlite"
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.executescript(
            """
            CREATE TABLE programs (school TEXT, status TEXT, grade TEXT, county TEXT);
            INSERT INTO programs VALUES
                ('Oak High', 'Breakfast Provision 2', '12', 'Alameda'),
                ('Elm Middle', 'Lunch Provision 2', '8', 'Alameda'),
                ('Pine Academy', 'Multiple Provision Types', '12', 'Fresno'),
                ('Bay View', 'Provision 2', '9', 'San Mateo');
            CREATE TABLE notes (body TEXT);
            INSERT INTO notes VALUES ('This is a long note ' || hex(zeroblob(30)));
            """
        )
    return ValueIndex.build(load_schema(path), path)


def found(index: ValueIndex, text: str) -> list[tuple[str, str]]:
    return [(m.column, m.value) for m in index.match(text)]


def test_exact_multiword_value_ranks_first(index: ValueIndex) -> None:
    hits = found(index, "Which schools run Breakfast Provision 2?")
    assert hits[0] == ("status", "Breakfast Provision 2")


def test_phrase_also_finds_values_that_contain_it(index: ValueIndex) -> None:
    hits = found(index, "schools on provision 2")
    assert ("status", "Provision 2") in hits
    assert ("status", "Lunch Provision 2") in hits


def test_single_words_count_only_when_they_look_like_names(index: ValueIndex) -> None:
    assert ("county", "Alameda") in found(index, "schools in Alameda")
    assert found(index, "schools in alameda") == []  # ordinary lower-case word: too noisy
    assert ("county", "San Mateo") in found(index, "schools in San Mateo")


def test_numbers_match_exactly_and_rank_last(index: ValueIndex) -> None:
    matches = index.match("Alameda grade 12")
    assert [(m.column, m.value) for m in matches][-1] == ("grade", "12")
    assert ("grade", "8") not in [(m.column, m.value) for m in matches]


def test_long_text_and_stopword_phrases_are_ignored(index: ValueIndex) -> None:
    assert all(m.column != "body" for m in index.match("This is a long note"))
    assert found(index, "What is the and of it?") == []


def test_values_per_column_are_capped(index: ValueIndex) -> None:
    statuses = [v for c, v in found(index, "Provision") if c == "status"]
    assert len(statuses) == 3


def test_tiers_and_rendering() -> None:
    exact = ValueMatch("t", "c", "San Mateo", "san mateo", True)
    contains = ValueMatch("t", "c", "Lunch Provision 2", "provision 2", False)
    number = ValueMatch("t", "Grade Level", "12", "12", True)
    assert tier(exact) < tier(contains) < tier(number)
    assert render_matches([exact, contains, number]) == (
        '- "t"."c": \'San Mateo\', \'Lunch Provision 2\'\n- "t"."Grade Level": \'12\''
    )
    assert render_matches([ValueMatch("t", "c", "O'Neil", "o neil", True)]) == (
        "- \"t\".\"c\": 'O''Neil'"
    )


def test_normalise() -> None:
    assert normalise("  Bangalore,  INDIA ") == "bangalore india"
