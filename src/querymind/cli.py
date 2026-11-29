"""Command-line interface: `querymind <command>`."""

from __future__ import annotations

import argparse
import sys
import time
from importlib.metadata import version
from pathlib import Path

from querymind import bird
from querymind.config import ConfigError, load_settings
from querymind.demo_db import build_demo_db


def _cmd_demo_db(args: argparse.Namespace) -> int:
    path = args.path or load_settings().data_dir / "retail.sqlite"
    started = time.perf_counter()
    counts = build_demo_db(path, seed=args.seed, scale=args.scale)
    print(f"Built {path} in {time.perf_counter() - started:.1f}s")
    for table, n in counts.items():
        print(f"  {table:<12} {n:>8,}")
    return 0


def _subset_questions(data_dir: Path) -> list[bird.BirdQuestion]:
    ids = set(bird.load_subset_ids())
    return [q for q in bird.load_questions(bird.questions_path(data_dir)) if q.question_id in ids]


def _cmd_bird_download(args: argparse.Namespace) -> int:
    data_dir = load_settings().data_dir
    print("Downloading BIRD Mini-Dev questions...")
    bird.download_questions(data_dir)
    if args.questions_only:
        return 0
    questions = bird.load_questions(bird.questions_path(data_dir))
    db_ids = sorted({q.db_id for q in questions})
    print(f"Downloading {len(db_ids)} SQLite databases (only the needed parts of the archive)...")
    bird.extract_databases(data_dir, db_ids)
    return _cmd_bird_verify(args)


def _cmd_bird_verify(args: argparse.Namespace) -> int:
    data_dir = load_settings().data_dir
    questions = _subset_questions(data_dir)
    print(f"Verifying databases with the gold SQL of {len(questions)} evaluation questions...")
    failures = bird.verify_databases(data_dir, questions)
    for f in failures:
        print(f"  question {f.question_id} ({f.db_id}): {f.reason}")
    if failures:
        print(f"{len(failures)} of {len(questions)} checks failed.")
        return 1
    print(f"All {len(questions)} gold queries ran and returned rows.")
    return 0


def _cmd_llm_check(args: argparse.Namespace) -> int:
    from querymind.llm import get_llm

    settings = load_settings()
    llm = get_llm(settings)
    print(f"Primary model:  {settings.primary_model}")
    print(f"Fallback model: {settings.fallback_model or 'none'}")
    started = time.perf_counter()
    reply = llm.invoke("Reply with exactly the word: ready")
    print(f"Reply: {reply.text.strip()!r} ({time.perf_counter() - started:.1f}s)")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="querymind", description=__doc__)
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('querymind')}")
    commands = parser.add_subparsers(dest="command", required=True)

    demo = commands.add_parser("demo-db", help="build the demo retail database")
    demo.add_argument("--path", type=Path, help="output file (default: data/retail.sqlite)")
    demo.add_argument("--seed", type=int, default=42, help="random seed (default: 42)")
    demo.add_argument("--scale", type=float, default=1.0, help="size multiplier (default: 1.0)")
    demo.set_defaults(func=_cmd_demo_db)

    bird_cmd = commands.add_parser("bird", help="BIRD Mini-Dev benchmark data")
    bird_sub = bird_cmd.add_subparsers(dest="bird_command", required=True)
    download = bird_sub.add_parser("download", help="download questions and SQLite databases")
    download.add_argument(
        "--questions-only",
        action="store_true",
        help="skip the databases (350 MB download, 1.5 GB on disk)",
    )
    download.set_defaults(func=_cmd_bird_download)
    verify = bird_sub.add_parser("verify", help="check databases against the evaluation subset")
    verify.set_defaults(func=_cmd_bird_verify)

    llm = commands.add_parser("llm", help="language model utilities")
    llm_sub = llm.add_subparsers(dest="llm_command", required=True)
    check = llm_sub.add_parser("check", help="send one test request to the configured model")
    check.set_defaults(func=_cmd_llm_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ConfigError, bird.BirdError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
