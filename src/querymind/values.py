"""Value linking: find database values that the question mentions.

Questions name things the way people say them ("Breakfast Provision 2", "India"), and the model
has to guess which column holds them and how they are spelled. This index stores every distinct
short text value in the database and matches phrases from the question against it, so the
generator can be told, for example, that 'Breakfast Provision 2' is a value of
frpm."NSLP Provision Status".

Phrases are word n-grams. Multi-word phrases match values equal to them or containing them;
single words only count when they look like names or codes (capitalised, or containing a
digit), because ordinary words would match thousands of values.
"""

from __future__ import annotations

import re
from collections import defaultdict
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from querymind.sandbox import connect_readonly
from querymind.schema import Schema, quote_identifier

MAX_VALUE_LENGTH = 60
MAX_DISTINCT_PER_COLUMN = 20_000  # columns with more distinct values are mostly free text
MAX_PHRASE_WORDS = 5
DEFAULT_LIMIT = 8
VALUES_PER_COLUMN = 3

_WORD = re.compile(r"[A-Za-z0-9]+")
_STOPWORDS = frozenset(
    """a about above after all also an and any are as at be been before being below between both
    but by can could did do does each either for from had has have how i if in into is it its
    just me more most my no not of on or other our out over per same so some such than that the
    their them then there these they this those through to too under up very was we were what
    when where which while who whom whose why will with within would you your
    find list show give tell return calculate compute count please many much""".split()
)


def normalise(text: str) -> str:
    return " ".join(w.lower() for w in _WORD.findall(text))


@dataclass(frozen=True)
class ValueMatch:
    table: str
    column: str
    value: str
    phrase: str
    exact: bool


def _phrases(text: str) -> list[str]:
    """Candidate phrases, longest first."""
    words = _WORD.findall(text)
    found: dict[str, None] = {}
    for n in range(min(MAX_PHRASE_WORDS, len(words)), 0, -1):
        for i in range(len(words) - n + 1):
            gram = words[i : i + n]
            first, last = gram[0].lower(), gram[-1].lower()
            if first in _STOPWORDS or last in _STOPWORDS:
                continue
            if any(len(w) == 1 and w.isalpha() for w in (first, last)):
                continue  # the "s" of "school's", initials
            if n == 1:
                word = gram[0]
                looks_like_name = word[0].isupper() or any(ch.isdigit() for ch in word)
                if not looks_like_name or len(word) < 2:
                    continue
            found[normalise(" ".join(gram))] = None
    return list(found)


def tier(m: ValueMatch) -> int:
    """0 = strongest evidence that the question refers to this value."""
    multiword = " " in m.phrase
    if not any(ch.isalpha() for ch in m.phrase):
        return 4  # numbers like "12" exist in many columns, so they are the weakest signal
    if m.exact:
        return 0 if multiword else 1
    return 2 if multiword else 3


STRONG_TIER = 2  # matches at or below this tier also make their table part of the context


class ValueIndex:
    """Distinct short text values of every column, searchable by phrase."""

    def __init__(self, entries: list[tuple[str, str, str]]) -> None:
        self.entries = entries  # (table, column, value)
        self._normalised = [normalise(v) for _, _, v in entries]
        self._by_word: dict[str, set[int]] = defaultdict(set)
        for i, norm in enumerate(self._normalised):
            for word in norm.split():
                self._by_word[word].add(i)

    @classmethod
    def build(cls, schema: Schema, db_path: Path) -> ValueIndex:
        entries = []
        with closing(connect_readonly(db_path)) as conn:
            for table in schema.tables:
                for column in table.columns:
                    col = quote_identifier(column.name)
                    sql = (
                        f"SELECT DISTINCT {col} FROM {quote_identifier(table.name)} "
                        f"WHERE typeof({col}) = 'text' AND length({col}) <= {MAX_VALUE_LENGTH} "
                        f"LIMIT {MAX_DISTINCT_PER_COLUMN + 1}"
                    )
                    values = [v for (v,) in conn.execute(sql) if v.strip()]
                    if len(values) <= MAX_DISTINCT_PER_COLUMN:
                        entries += [(table.name, column.name, v) for v in values]
        return cls(entries)

    def match(self, text: str, limit: int = DEFAULT_LIMIT) -> list[ValueMatch]:
        """Values mentioned in `text`, grouped so each column appears at most once in the limit."""
        matches: list[ValueMatch] = []
        covered: set[int] = set()
        for phrase in _phrases(text):
            words = phrase.split()
            candidates = set.intersection(*(self._by_word.get(w, set()) for w in words))
            padded = f" {phrase} "
            for i in sorted(candidates - covered):
                norm = self._normalised[i]
                exact = norm == phrase
                if not exact and (len(words) == 1 and not words[0][0].isalpha()):
                    continue  # bare numbers only match exactly
                if exact or padded in f" {norm} ":
                    table, column, value = self.entries[i]
                    matches.append(ValueMatch(table, column, value, phrase, exact))
                    covered.add(i)
        # Best evidence first: exact names, then values containing the phrase, then bare numbers.
        matches.sort(key=lambda m: (tier(m), -len(m.phrase.split()), len(m.value)))
        per_column: dict[tuple[str, str], list[ValueMatch]] = {}
        for m in matches:
            group = per_column.setdefault((m.table, m.column), [])
            if len(group) < VALUES_PER_COLUMN:
                group.append(m)
        groups = list(per_column.values())[:limit]
        return [m for group in groups for m in group]


def render_matches(matches: list[ValueMatch]) -> str:
    """One line per column, e.g.  frpm."NSLP Provision Status": 'Breakfast Provision 2'"""
    lines: dict[tuple[str, str], list[str]] = {}
    for m in matches:
        quoted = "'" + m.value.replace("'", "''") + "'"
        lines.setdefault((m.table, m.column), []).append(quoted)
    return "\n".join(
        f"- {quote_identifier(table)}.{quote_identifier(column)}: {', '.join(values)}"
        for (table, column), values in lines.items()
    )
