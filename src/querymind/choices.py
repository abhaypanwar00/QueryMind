"""Saved choices: what a person said an ambiguous glossary term means, kept per database.

When QueryMind asks 'By "revenue", do you mean gross revenue or net revenue?', the answer can be
saved, so the question is not asked again. A saved choice only stands in for an answer the question
does not give: naming the other option ("gross revenue") or choosing in the same chat always wins.
It is checked against the glossary each time, so a choice whose term or option has since been
renamed or removed is ignored instead of guessed at.

Saved choices are kept apart from the answers given in a chat: the agent treats any answer in the
chat as "already clarified", and a saved choice for one term must not stop it asking about another.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from querymind.docs import GlossaryTerm, SchemaDocs, unresolved_ambiguities

MAX_SAVED_CHOICES = 200  # per person, across databases


@dataclass(frozen=True)
class SavedChoice:
    term: str  # an ambiguous glossary term, e.g. "revenue"
    choice: str  # one of its options, e.g. "net revenue"
    id: int | None = None  # its row in the app database, when stored


def _option(term: GlossaryTerm, choice: str) -> str | None:
    """`choice` spelled as the glossary spells the option, or None when it is not an option."""
    wanted = choice.strip().lower()
    return next((o for o in term.options if o.strip().lower() == wanted), None)


def check_choice(docs: SchemaDocs, term: str, choice: str) -> SavedChoice | None:
    """The choice in the glossary's own spelling, or None when the glossary does not offer it."""
    found = docs.term(term)
    if found is None or not found.ambiguous:
        return None
    option = _option(found, choice)
    return SavedChoice(found.term, option) if option and docs.term(option) else None


def applicable(docs: SchemaDocs, text: str, saved: Sequence[SavedChoice]) -> list[SavedChoice]:
    """The saved choices that answer an ambiguity `text` leaves open, in the glossary's spelling."""
    open_terms = {t.term.lower(): t for t in unresolved_ambiguities(docs, text)}
    applied = []
    for choice in saved:
        term = open_terms.get(choice.term.strip().lower())
        option = _option(term, choice.choice) if term else None
        if term is not None and option is not None and docs.term(option) is not None:
            applied.append(SavedChoice(term.term, option, choice.id))
    return applied


def choice_lines(applied: Sequence[SavedChoice]) -> list[str]:
    """How applied choices read to the model, next to the answers given in the chat."""
    return [f'"{c.term}" means {c.choice} (a choice the user saved earlier)' for c in applied]
