"""BIRD Mini-Dev benchmark: download, a fixed evaluation subset, and database verification.

BIRD Mini-Dev (https://bird-bench.github.io) is licensed CC BY-SA 4.0. Nothing from it is
bundled here; the questions and databases are downloaded on demand. The repository only
stores the IDs of the questions in the evaluation subset.
"""

from __future__ import annotations

import hashlib
import io
import json
import random
import sqlite3
import time
import urllib.request
import zipfile
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib import resources
from pathlib import Path, PurePosixPath

HF_REVISION = "5b256b5a9c17478f06ed6912612e9a14d17065c8"
QUESTIONS_URL = (
    "https://huggingface.co/datasets/birdsql/bird_mini_dev/resolve/"
    f"{HF_REVISION}/data/mini_dev_sqlite.jsonl"
)
QUESTIONS_SHA256 = "926af2a0d1b47e5d0d15a7aa8a34d4721007f4550a881555b6a89496b54a2606"
DATABASES_URL = "https://bird-bench.oss-cn-beijing.aliyuncs.com/minidev.zip"
DATABASES_PREFIX = "minidev/MINIDEV/dev_databases/"

SUBSET_SEED = 2026
SUBSET_SIZE = 50

Progress = Callable[[str], None]


class BirdError(RuntimeError):
    """Raised when benchmark data is missing, corrupted or inconsistent."""


@dataclass(frozen=True)
class BirdQuestion:
    question_id: int
    db_id: str
    question: str
    evidence: str
    gold_sql: str
    difficulty: str


def benchmark_dir(data_dir: Path) -> Path:
    return data_dir / "benchmarks" / "bird_minidev"


def questions_path(data_dir: Path) -> Path:
    return benchmark_dir(data_dir) / "mini_dev_sqlite.jsonl"


def database_path(data_dir: Path, db_id: str) -> Path:
    return benchmark_dir(data_dir) / "databases" / db_id / f"{db_id}.sqlite"


# --- questions -------------------------------------------------------------------------------


def download_questions(
    data_dir: Path, url: str = QUESTIONS_URL, sha256: str = QUESTIONS_SHA256
) -> Path:
    """Download the SQLite questions file and verify its checksum. Skips if already present."""
    dest = questions_path(data_dir)
    if dest.is_file() and _sha256(dest.read_bytes()) == sha256:
        return dest
    with urllib.request.urlopen(url, timeout=60) as response:
        payload = response.read()
    actual = _sha256(payload)
    if actual != sha256:
        raise BirdError(f"Checksum mismatch for {url}: expected {sha256}, got {actual}.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(payload)
    return dest


def load_questions(path: Path) -> list[BirdQuestion]:
    if not path.is_file():
        raise BirdError(f"{path} not found. Run `querymind bird download` first.")
    questions = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        row = json.loads(line)
        questions.append(
            BirdQuestion(
                question_id=int(row["question_id"]),
                db_id=row["db_id"],
                question=row["question"],
                evidence=row.get("evidence") or "",
                gold_sql=row["SQL"],
                difficulty=row["difficulty"],
            )
        )
    return questions


# --- evaluation subset -----------------------------------------------------------------------


def select_subset(
    questions: Iterable[BirdQuestion], size: int = SUBSET_SIZE, seed: int = SUBSET_SEED
) -> list[int]:
    """Pick a reproducible, stratified sample of question IDs.

    Each difficulty level gets a share proportional to its size (largest-remainder rounding,
    at least one question per level). Within a level, questions are drawn round-robin across
    databases so that every database is represented.
    """
    by_difficulty: dict[str, list[BirdQuestion]] = defaultdict(list)
    for q in sorted(questions, key=lambda q: q.question_id):
        by_difficulty[q.difficulty].append(q)
    total = sum(len(qs) for qs in by_difficulty.values())
    if size > total:
        raise ValueError(f"Subset size {size} exceeds the {total} available questions.")

    levels = sorted(by_difficulty)
    exact = {lvl: size * len(by_difficulty[lvl]) / total for lvl in levels}
    quota = {lvl: max(1, int(exact[lvl])) for lvl in levels}
    for lvl in sorted(levels, key=lambda lvl: exact[lvl] - int(exact[lvl]), reverse=True):
        if sum(quota.values()) >= size:
            break
        quota[lvl] += 1
    while sum(quota.values()) > size:  # the max(1, ...) floor can overshoot
        quota[max(levels, key=lambda lvl: quota[lvl])] -= 1

    rng = random.Random(seed)
    chosen: list[int] = []
    for lvl in levels:
        by_db: dict[str, list[BirdQuestion]] = defaultdict(list)
        for q in by_difficulty[lvl]:
            by_db[q.db_id].append(q)
        queues = [by_db[db] for db in sorted(by_db)]
        for queue in queues:
            rng.shuffle(queue)
        rng.shuffle(queues)
        picked = 0
        while picked < quota[lvl]:
            for queue in queues:
                if queue and picked < quota[lvl]:
                    chosen.append(queue.pop().question_id)
                    picked += 1
    return sorted(chosen)


def load_subset_ids() -> list[int]:
    """The committed evaluation subset (question IDs only)."""
    text = resources.files("querymind.data").joinpath("bird_subset.json").read_text("utf-8")
    return list(json.loads(text)["question_ids"])


def subset_manifest(question_ids: list[int]) -> dict:
    return {
        "benchmark": "BIRD Mini-Dev (SQLite)",
        "source": QUESTIONS_URL,
        "source_sha256": QUESTIONS_SHA256,
        "seed": SUBSET_SEED,
        "size": len(question_ids),
        "question_ids": question_ids,
    }


# --- databases -------------------------------------------------------------------------------


class _HttpRangeFile(io.RawIOBase):
    """Read-only, seekable view of a remote file using HTTP range requests.

    Lets `zipfile` read the archive's table of contents and individual members without
    downloading the whole archive.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self.pos = 0
        request = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(request, timeout=60) as response:
            self.size = int(response.headers["Content-Length"])

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def tell(self) -> int:
        return self.pos

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        base = {io.SEEK_SET: 0, io.SEEK_CUR: self.pos, io.SEEK_END: self.size}[whence]
        self.pos = base + offset
        return self.pos

    def readinto(self, buffer: bytearray | memoryview) -> int:  # type: ignore[override]
        if self.pos >= self.size or len(buffer) == 0:
            return 0
        end = min(self.pos + len(buffer), self.size) - 1
        request = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{end}"})
        with urllib.request.urlopen(request, timeout=120) as response:
            data = response.read()
        buffer[: len(data)] = data
        self.pos += len(data)
        return len(data)


def _open_archive(source: str | Path) -> zipfile.ZipFile:
    if isinstance(source, Path):
        return zipfile.ZipFile(source)
    return zipfile.ZipFile(io.BufferedReader(_HttpRangeFile(source), buffer_size=8 << 20))


def extract_databases(
    data_dir: Path,
    db_ids: Iterable[str],
    source: str | Path = DATABASES_URL,
    progress: Progress = print,
) -> list[Path]:
    """Extract `<db_id>.sqlite` for each requested database from the BIRD archive.

    `source` is a URL (only the needed members are fetched) or a local zip path. Existing
    databases are kept. Member paths are validated, so a malformed archive can't write
    outside the benchmark folder.
    """
    wanted = set(db_ids)
    written: list[Path] = []
    with _open_archive(source) as archive:
        members = {}
        for info in archive.infolist():
            path = PurePosixPath(info.filename)
            if (
                info.filename.startswith(DATABASES_PREFIX)
                and len(path.parts) == len(PurePosixPath(DATABASES_PREFIX).parts) + 2
                and path.suffix == ".sqlite"
                and path.stem == path.parent.name
                and path.stem in wanted
            ):
                members[path.stem] = info
        missing = wanted - members.keys()
        if missing:
            raise BirdError(f"Databases not found in archive: {', '.join(sorted(missing))}.")

        for db_id in sorted(wanted):
            dest = database_path(data_dir, db_id)
            if dest.is_file() and dest.stat().st_size == members[db_id].file_size:
                progress(f"  {db_id}: already present")
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(".sqlite.part")
            progress(f"  {db_id}: {members[db_id].compress_size / 1e6:.0f} MB to download")
            with archive.open(members[db_id]) as src, tmp.open("wb") as out:
                while chunk := src.read(8 << 20):
                    out.write(chunk)
            tmp.replace(dest)
            written.append(dest)
    return written


@dataclass(frozen=True)
class VerificationFailure:
    question_id: int
    db_id: str
    reason: str


def verify_databases(
    data_dir: Path, questions: Iterable[BirdQuestion], timeout_s: float = 30.0
) -> list[VerificationFailure]:
    """Run each question's gold SQL read-only; every query must succeed and return rows.

    This confirms the downloaded databases match the pinned question revision.
    """
    failures = []
    for q in questions:
        path = database_path(data_dir, q.db_id)
        if not path.is_file():
            failures.append(VerificationFailure(q.question_id, q.db_id, "database missing"))
            continue
        try:
            rows = _run_readonly(path, q.gold_sql, timeout_s)
        except sqlite3.Error as exc:
            failures.append(VerificationFailure(q.question_id, q.db_id, f"error: {exc}"))
            continue
        if not rows:
            failures.append(VerificationFailure(q.question_id, q.db_id, "no rows returned"))
    return failures


def _run_readonly(path: Path, sql: str, timeout_s: float) -> list[tuple]:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    deadline = time.monotonic() + timeout_s
    conn.set_progress_handler(lambda: int(time.monotonic() > deadline), 10_000)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
