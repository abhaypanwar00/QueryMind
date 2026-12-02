"""Trap questions on the demo database: queries that run fine but answer wrongly, or leave rows out.

Each item is a question with a correct query and, for most, a plausible wrong one:

- `fanout`: a join repeats rows, so a total or count includes some things more than once;
- `chasm`: two one-to-many joins from the same table repeat each other's rows;
- `null`: rows with an empty value are silently left out of an average or by a condition;
- `unmatched`: an inner join drops rows that have no match in the other table;
- `safe`: a join that looks risky but repeats nothing (a false alarm here is a mistake).

The detector score needs no model: it runs the queries and asks whether a check flags each wrong
query and leaves each correct one alone, and whether the answer's receipt tells the user about the
rows left out. The end-to-end score asks the agent each question and compares its answer with the
correct query's. What matters most is a silent wrong answer: wrong, with no warning, and no receipt
line naming the rows it left out.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any, Literal

from querymind.critic import result_warnings
from querymind.sandbox import execute_readonly
from querymind.smoke import lenient_match

TrapKind = Literal["fanout", "chasm", "null", "unmatched", "safe"]
REPEATS = ("fanout", "chasm")  # kinds whose wrong query a check should flag
OMITS = ("null", "unmatched")  # kinds whose receipt should name the rows left out


@dataclass(frozen=True)
class Disclosure:
    """What the receipt must say: rows with an empty `column`, or rows of `table` with no match."""

    kind: Literal["empty", "unmatched"]
    column: str | None = None
    table: str | None = None


@dataclass(frozen=True)
class TrapItem:
    id: str
    kind: TrapKind
    question: str
    right_sql: str
    wrong_sql: str | None = None
    disclose: Disclosure | None = None

    @property
    def trap_sql(self) -> str:
        """The query the trap is about: the wrong one when there is one."""
        return self.wrong_sql or self.right_sql


def load_trap_items() -> list[TrapItem]:
    text = resources.files("querymind.data").joinpath("traps_retail.json").read_text()
    items = []
    for raw in json.loads(text):
        disclose = raw.pop("disclose", None)
        items.append(TrapItem(**raw, disclose=Disclosure(**disclose) if disclose else None))
    return items


# --- detector score (no model) -----------------------------------------------------------------

Flags = Callable[[str], bool]  # does a check flag this query?
Discloses = Callable[
    [str, Disclosure], bool
]  # does the receipt for this query name the rows left out?


@dataclass
class DetectorScore:
    caught: int = 0  # wrong fanout/chasm queries flagged
    repeats: int = 0  # wrong fanout/chasm queries in the set
    false_alarms: int = 0  # correct queries flagged
    correct: int = 0  # correct queries in the set
    disclosed: int = 0  # null/unmatched traps whose receipt names the rows left out
    omissions: int = 0  # null/unmatched traps in the set
    missed: list[str] = field(default_factory=list)  # ids of items scored as a failure

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def score_detector(items: Sequence[TrapItem], flags: Flags, discloses: Discloses) -> DetectorScore:
    score = DetectorScore()
    for item in items:
        if item.kind in REPEATS and item.wrong_sql:
            score.repeats += 1
            if flags(item.wrong_sql):
                score.caught += 1
            else:
                score.missed.append(item.id)
        score.correct += 1
        if flags(item.right_sql):
            score.false_alarms += 1
            score.missed.append(f"{item.id} (false alarm)")
        if item.kind in OMITS and item.disclose is not None:
            score.omissions += 1
            if discloses(item.trap_sql, item.disclose):
                score.disclosed += 1
            else:
                score.missed.append(f"{item.id} (not disclosed)")
    return score


def legacy_flags(db_path: Path) -> Flags:
    """The check that existed before the join check: exact duplicate rows after a join."""

    def flags(sql: str) -> bool:
        return bool(result_warnings(sql, execute_readonly(db_path, sql)))

    return flags


def no_disclosure(sql: str, disclosure: Disclosure) -> bool:
    """Before receipts, nothing told the user about rows left out."""
    return False


# --- end-to-end score (model) ------------------------------------------------------------------

Ask = Callable[[str], Any]  # question -> Prediction


@dataclass(frozen=True)
class TrapResult:
    id: str
    kind: TrapKind
    correct: bool  # the answer matches the correct query's result
    disclosed: bool | None  # null/unmatched traps: the receipt named the rows left out
    flagged: bool  # the answer came with a warning that not every check passed
    sql: str | None = None

    @property
    def unflagged_wrong(self) -> bool:
        """Wrong, with nothing in the answer saying so (as before receipts)."""
        return not self.correct and not self.flagged

    @property
    def silent(self) -> bool:
        """Wrong, not flagged, and the receipt does not name the rows it left out."""
        return self.unflagged_wrong and not self.disclosed


def run_trap(
    item: TrapItem, db_path: Path, ask: Ask, discloses: Callable[[Any, Disclosure], bool]
) -> TrapResult:
    prediction = ask(item.question)
    correct = False
    if prediction.sql:
        try:
            got = execute_readonly(db_path, prediction.sql).rows
            correct = lenient_match(got, execute_readonly(db_path, item.right_sql).rows)
        except Exception:
            correct = False
    disclosed = None
    if item.kind in OMITS and item.disclose is not None:
        disclosed = discloses(prediction, item.disclose)
    return TrapResult(
        item.id, item.kind, correct, disclosed, prediction.error is not None, prediction.sql
    )


def summarise_traps(results: Sequence[TrapResult]) -> dict[str, Any]:
    by_kind: dict[str, dict[str, int]] = {}
    for result in results:
        counts = by_kind.setdefault(result.kind, {"correct": 0, "total": 0})
        counts["total"] += 1
        counts["correct"] += result.correct
    omissions = [r for r in results if r.disclosed is not None]
    return {
        "correct": sum(r.correct for r in results),
        "total": len(results),
        "by_kind": by_kind,
        "disclosed": sum(bool(r.disclosed) for r in omissions),
        "omissions": len(omissions),
        "flagged": sum(r.flagged for r in results),
        "unflagged_wrong": sum(r.unflagged_wrong for r in results),
        "silent": sum(r.silent for r in results),
    }
