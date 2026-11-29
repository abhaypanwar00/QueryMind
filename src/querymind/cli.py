"""Command-line interface: `querymind <command>`."""

from __future__ import annotations

import argparse
import sys
import time
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

from querymind import bird
from querymind.config import ConfigError, Settings, load_settings
from querymind.demo_db import build_demo_db
from querymind.pipeline import SYSTEMS

if TYPE_CHECKING:
    from querymind.evaluate import QuestionResult
    from querymind.pipeline import TextToSQL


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


def _build_system(name: str, abstain: bool = False) -> tuple[TextToSQL, Settings]:
    from querymind.agent import build_system
    from querymind.llm import get_llm

    settings = load_settings()
    index_dir = settings.cache_dir / "index" if settings.cache_dir else None
    on_failure = "abstain" if abstain else "answer"
    return build_system(name, get_llm(settings), index_dir, on_failure), settings


_STATUS_LABELS = {
    "correct": "correct",
    "wrong_result": "wrong result",
    "sql_error": "SQL error",
    "abstained": "abstained",
}


def _cmd_eval(args: argparse.Namespace) -> int:
    from querymind.evaluate import evaluate, format_summary, save_report

    questions = _subset_questions(load_settings().data_dir)  # fail early if not downloaded
    system, settings = _build_system(args.system)
    questions.sort(key=lambda q: q.question_id)
    if args.limit:
        questions = questions[: args.limit]
    total = len(questions)
    print(
        f"Evaluating {system.name} with {settings.primary_model} on {total} BIRD questions",
        flush=True,
    )
    done = 0

    def report_progress(result: QuestionResult) -> None:
        nonlocal done
        done += 1
        print(
            f"[{done:>{len(str(total))}}/{total}] #{result.question_id:<4} "
            f"{result.difficulty:<11} {result.db_id:<24} "
            f"{_STATUS_LABELS[result.status]:<12} {result.latency_s:5.1f}s",
            flush=True,  # stream progress even when output is redirected to a file
        )

    try:
        report = evaluate(
            system,
            questions,
            settings.data_dir,
            model=str(settings.primary_model),
            on_result=report_progress,
        )
    except Exception as exc:
        if isinstance(exc, (ConfigError, bird.BirdError)):
            raise
        print(
            f"error: the model request failed ({type(exc).__name__}: {exc}).\n"
            "Answers finished so far are cached, so rerunning the command resumes from here.",
            file=sys.stderr,
        )
        return 1
    stamp = report.started_at.replace(":", "").replace("-", "")
    suffix = "_abstain" if args.abstain else ""
    output = args.output or Path("eval") / "runs" / f"{stamp}_{system.name}{suffix}.json"
    save_report(report, output, penalty=args.penalty)
    print()
    print(format_summary(report.summary(args.penalty)))
    print(f"\nPer-question results: {output}")
    return 0


def _cmd_ask(args: argparse.Namespace) -> int:
    from querymind.sandbox import SQLExecutionError, execute_readonly, format_table

    system, settings = _build_system(args.system, args.abstain)
    db_path = args.db or settings.data_dir / "retail.sqlite"
    if not db_path.is_file():
        hint = " Build the demo database with `querymind demo-db`." if args.db is None else ""
        raise ConfigError(f"Database not found: {db_path}.{hint}")
    prediction = system.predict(args.question, db_path)
    if prediction.abstained:
        print(f"I couldn't answer this reliably: {prediction.error}")
        return 1
    if prediction.sql is None:
        print(f"No answer: {prediction.error}")
        return 1
    print(prediction.sql)
    print()
    try:
        result = execute_readonly(db_path, prediction.sql, max_rows=args.rows)
    except SQLExecutionError as exc:
        print(f"The query failed: {exc}")
        return 1
    print(format_table(result.columns, result.rows))
    more = " (more rows not shown)" if result.truncated else ""
    print(f"\n{len(result.rows)} row(s){more}")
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

    abstain_help = "decline to answer when no query passes every check"
    ask = commands.add_parser("ask", help="answer a question with SQL")
    ask.add_argument("question", help="the question, in plain English")
    ask.add_argument("--db", type=Path, help="SQLite database (default: data/retail.sqlite)")
    ask.add_argument("--rows", type=int, default=20, help="rows to show (default: 20)")
    ask.add_argument("--system", choices=SYSTEMS, default="agent", help="pipeline (default: agent)")
    ask.add_argument("--abstain", action="store_true", help=abstain_help)
    ask.set_defaults(func=_cmd_ask)

    ev = commands.add_parser("eval", help="measure accuracy on the BIRD evaluation subset")
    ev.add_argument(
        "--system", choices=SYSTEMS, default="agent", help="pipeline to evaluate (default: agent)"
    )
    ev.add_argument("--abstain", action="store_true", help=abstain_help)
    ev.add_argument("--limit", type=int, help="evaluate only the first N questions")
    ev.add_argument(
        "--penalty",
        type=float,
        default=1.0,
        help="reliability-score cost of a wrong answer (default: 1)",
    )
    ev.add_argument("--output", type=Path, help="where to write per-question results (JSON)")
    ev.set_defaults(func=_cmd_eval)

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
