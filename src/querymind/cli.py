"""Command-line interface: `querymind <command>`."""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

from querymind import bird
from querymind.config import ConfigError, Settings, load_settings
from querymind.demo_db import build_demo_db, refresh_demo_docs, write_demo_docs
from querymind.pipeline import SYSTEMS

if TYPE_CHECKING:
    from querymind.clarify import Clarification
    from querymind.conversation import HistoryTurn
    from querymind.evaluate import QuestionResult
    from querymind.pipeline import Prediction, TextToSQL
    from querymind.sandbox import QueryResult
    from querymind.verified import VerifiedStore


def _cmd_demo_db(args: argparse.Namespace) -> int:
    path = args.path or load_settings().data_dir / "retail.sqlite"
    started = time.perf_counter()
    counts = build_demo_db(path, seed=args.seed, scale=args.scale)
    docs = write_demo_docs(path)
    print(f"Built {path} in {time.perf_counter() - started:.1f}s (docs and glossary: {docs})")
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


def _build_system(
    name: str, abstain: bool = False, mode: str = "benchmark"
) -> tuple[TextToSQL, Settings]:
    """`mode` is "ask" (every feature), "smoke" (clarify, no explanations) or "benchmark"."""
    from querymind.agent import build_system
    from querymind.drift import SchemaRegistry
    from querymind.llm import get_llm

    settings = load_settings()
    index_dir = settings.cache_dir / "index" if settings.cache_dir else None
    on_failure = "abstain" if abstain else "answer"
    extras: dict[str, object] = {"clarify": mode in ("ask", "smoke"), "explain": mode == "ask"}
    if mode == "ask":
        state = settings.cache_dir / "schema_state.json" if settings.cache_dir else None
        extras["verified"] = _verified_store(settings)
        extras["registry"] = SchemaRegistry(state) if state else None
    llm = get_llm(settings, use_fallback=mode == "ask")
    return build_system(name, llm, index_dir, on_failure, **extras), settings


def _verified_store(settings: Settings) -> VerifiedStore:
    from querymind.store import AppStore
    from querymind.verified import VerifiedStore

    store = AppStore(settings.app_db_url)
    store.import_legacy(settings.data_dir)
    return VerifiedStore(store)


_STATUS_LABELS = {
    "correct": "correct",
    "wrong_result": "wrong result",
    "sql_error": "SQL error",
    "abstained": "abstained",
}


def _cmd_eval_smoke(args: argparse.Namespace) -> int:
    import json

    from querymind.agent import AgentPipeline
    from querymind.smoke import SmokeResult, load_smoke_items, run_smoke, summarise

    settings = load_settings()
    db_path = settings.data_dir / "retail.sqlite"
    if not db_path.is_file():
        raise ConfigError(f"{db_path} not found. Build the demo database with `querymind demo-db`.")
    system, settings = _build_system(args.system, args.abstain, mode="smoke")
    system = _without_join_check(system, args.no_join_check)
    if not isinstance(system, AgentPipeline):
        raise ConfigError("The smoke suite needs an agent system (rag, critic or agent).")
    items = load_smoke_items()[: args.limit or None]
    print(f"Smoke suite: {len(items)} questions on {db_path} with {system.name}", flush=True)

    def predict(
        question: str, clarifications: Sequence[str], history: Sequence[HistoryTurn]
    ) -> Prediction:
        return system.predict(question, db_path, clarifications=clarifications, history=history)

    def show(result: SmokeResult) -> None:
        mark = "pass" if result.passed else "FAIL"
        detail = f"  {result.detail}" if result.detail else ""
        print(
            f"  {mark}  {result.id:<32} expected {result.expect:<8} {result.outcome}{detail}",
            flush=True,
        )

    results = run_smoke(items, db_path, predict, on_result=show)
    summary = summarise(results)
    print()
    for kind, counts in summary.items():
        print(f"{kind:<8} {counts['passed']}/{counts['total']}")
    passed = sum(r.passed for r in results)
    print(f"Total    {passed}/{len(results)}")
    output = args.output or Path("eval") / "runs" / f"smoke_{system.name}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps({"summary": summary, "results": [r.__dict__ for r in results]}, indent=2)
    )
    print(f"\nPer-question results: {output}")
    return 0 if passed == len(results) else 1


def _without_join_check(system: TextToSQL, off: bool) -> TextToSQL:
    """`system` with the join check switched off (to measure what it adds), when `off`."""
    from dataclasses import replace

    from querymind.agent import AgentPipeline

    if off and isinstance(system, AgentPipeline):
        system.config = replace(system.config, use_join_check=False)
    return system


def _cmd_eval_traps(args: argparse.Namespace) -> int:
    import json
    from dataclasses import replace

    from querymind.agent import AgentPipeline
    from querymind.engines import SQLiteDatabase
    from querymind.fanout import check_joins
    from querymind.receipt import ReceiptContext, build_receipt, discloses
    from querymind.traps import (
        TrapResult,
        legacy_flags,
        load_trap_items,
        no_disclosure,
        run_trap,
        score_detector,
        summarise_traps,
    )

    settings = load_settings()
    db_path = settings.data_dir / "retail.sqlite"
    if not db_path.is_file():
        raise ConfigError(f"{db_path} not found. Build the demo database with `querymind demo-db`.")
    items = load_trap_items()[: args.limit or None]
    database = SQLiteDatabase(db_path)
    schema = database.load_schema()
    questions = {item.trap_sql: item.question for item in items}

    def flags(sql: str) -> bool:
        return bool(check_joins(sql, database, schema).repetitions)

    def receipt_discloses(sql: str, disclosure) -> bool:  # type: ignore[no-untyped-def]
        receipt = build_receipt(sql, database, schema, ReceiptContext(questions[sql]))
        return discloses(receipt, disclosure.kind, disclosure.table, disclosure.column)

    before = score_detector(items, legacy_flags(db_path), no_disclosure)
    after = score_detector(items, flags, receipt_discloses)
    print(f"Trap questions: {len(items)} on {db_path}\n")
    print("Checks alone (no model)        before   after")
    rows = [
        ("Repeated rows caught", "caught", "repeats"),
        ("False alarms on right SQL", "false_alarms", "correct"),
        ("Rows left out, disclosed", "disclosed", "omissions"),
    ]
    for name, part, whole in rows:
        then = f"{getattr(before, part)}/{getattr(before, whole)}"
        now = f"{getattr(after, part)}/{getattr(after, whole)}"
        print(f"  {name:<28} {then:<8} {now}")
    report: dict[str, object] = {"detector": {"before": before.as_dict(), "after": after.as_dict()}}
    if args.detector_only:
        print(json.dumps(report["detector"]["after"]["missed"]))  # type: ignore[index]
        return 0

    system, settings = _build_system(args.system, args.abstain, mode="benchmark")
    if not isinstance(system, AgentPipeline):
        raise ConfigError("The trap suite needs an agent system (rag, critic or agent).")
    system.config = replace(system.config, receipt=True, show_values=True)
    system = _without_join_check(system, args.no_join_check)
    label = "without the join check" if args.no_join_check else "with the join check"
    print(f"\nAsking {system.name} ({label}) with {settings.primary_model}", flush=True)

    def ask(question: str):  # type: ignore[no-untyped-def]
        return system.predict(question, db_path)

    def answer_discloses(prediction, disclosure) -> bool:  # type: ignore[no-untyped-def]
        return discloses(prediction.receipt, disclosure.kind, disclosure.table, disclosure.column)

    results: list[TrapResult] = []
    for item in items:
        result = run_trap(item, db_path, ask, answer_discloses)
        results.append(result)
        mark = "pass" if result.correct else "FAIL"
        told = (
            ""
            if result.disclosed is None
            else ("  disclosed" if result.disclosed else "  not disclosed")
        )
        flagged = "  flagged" if result.flagged else ""
        print(f"  {mark}  {item.id:<34} {item.kind:<9}{told}{flagged}", flush=True)
    summary = summarise_traps(results)
    print(f"\nCorrect answers  {summary['correct']}/{summary['total']}")
    for kind, counts in summary["by_kind"].items():
        print(f"  {kind:<10} {counts['correct']}/{counts['total']}")
    print(f"Flagged as not passing every check  {summary['flagged']}")
    print(f"Wrong with no warning               {summary['unflagged_wrong']}")
    print(f"...and not named on the receipt     {summary['silent']}")
    report["answers"] = {"summary": summary, "results": [r.__dict__ for r in results]}
    suffix = "_no-join-check" if args.no_join_check else ""
    output = args.output or Path("eval") / "runs" / f"traps_{system.name}{suffix}.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2))
    print(f"\nPer-question results: {output}")
    return 0


def _cmd_eval(args: argparse.Namespace) -> int:
    from querymind.evaluate import evaluate, format_summary, save_report

    if args.suite == "smoke":
        return _cmd_eval_smoke(args)
    if args.suite == "traps":
        return _cmd_eval_traps(args)

    questions = _subset_questions(load_settings().data_dir)  # fail early if not downloaded
    system, settings = _build_system(args.system)
    system = _without_join_check(system, args.no_join_check)
    questions.sort(key=lambda q: q.question_id)
    if args.limit:
        questions = questions[: args.limit]
    total = len(questions)
    print(
        f"Evaluating {system.name} with {settings.primary_model} on {total} BIRD questions",
        flush=True,
    )
    if settings.fallback_model:
        print(f"(The fallback model {settings.fallback_model} is not used for evaluation.)")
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


def _database(args: argparse.Namespace, settings: Settings) -> Path:
    db_path = args.db or settings.data_dir / "retail.sqlite"
    if not db_path.is_file():
        hint = " Build the demo database with `querymind demo-db`." if args.db is None else ""
        raise ConfigError(f"Database not found: {db_path}.{hint}")
    if args.db is None:
        _refresh_demo_notes(db_path)
    return db_path


def _refresh_demo_notes(db_path: Path) -> None:
    """Update the demo database's notes when they come from an earlier version of QueryMind."""
    if refresh_demo_docs(db_path):
        print(f"Updated the demo database's notes ({db_path.with_suffix('.docs.toml')}).")


def _choose(clarification: Clarification) -> str | None:
    """Ask the user to pick an option (or type an answer). None when not in a terminal."""
    print(clarification.question)
    for i, option in enumerate(clarification.options, start=1):
        detail = f": {option.description}" if option.description else ""
        print(f"  {i}. {option.label}{detail}")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None
    reply = input(f"Choose 1-{len(clarification.options)}, or type your own answer: ").strip()
    if reply.isdigit() and 1 <= int(reply) <= len(clarification.options):
        return clarification.options[int(reply) - 1].label
    return reply or None


def _print_answer(prediction: Prediction, result: QueryResult) -> None:
    from querymind.sandbox import format_table

    badge = "  [verified]" if prediction.verified else ""
    print(f"SQL{badge}\n{prediction.sql}\n")
    print(format_table(result.columns, result.rows))
    more = " (more rows not shown)" if result.truncated else ""
    print(f"\n{len(result.rows)} row(s){more}")
    explanation = prediction.explanation
    if explanation is not None:
        print(f"\n{explanation.summary}")
        if explanation.steps:
            print("\nHow it was answered:")
            print("\n".join(f"  {i}. {step}" for i, step in enumerate(explanation.steps, 1)))
        if explanation.assumptions:
            print("\nAssumptions:")
            print("\n".join(f"  - {a}" for a in explanation.assumptions))
    if prediction.receipt is not None:
        from querymind.receipt import receipt_text

        print("\nReceipt:")
        print("\n".join(f"  {line}" for line in receipt_text(prediction.receipt)))
    if prediction.error:  # answered, but no query passed every check
        print(f"\nNote: not every check passed ({prediction.error}).")
    for warning in prediction.warnings:
        print(f"\nWarning: {warning}")


def _cmd_ask(args: argparse.Namespace) -> int:
    from querymind.agent import AgentPipeline
    from querymind.clarify import MAX_CLARIFICATIONS, with_clarifications
    from querymind.sandbox import SQLExecutionError, execute_readonly

    system, settings = _build_system(args.system, args.abstain, mode="ask")
    db_path = _database(args, settings)
    clarifications = list(args.clarify)
    while True:
        if isinstance(system, AgentPipeline):
            prediction = system.predict(args.question, db_path, clarifications=clarifications)
        else:
            prediction = system.predict(args.question, db_path)
        if prediction.clarification is None:
            break
        choice = _choose(prediction.clarification)
        if choice is None:
            print(f'\nAnswer with: querymind ask "{args.question}" --clarify "<your choice>"')
            return 3
        clarifications.append(choice)
        if len(clarifications) > MAX_CLARIFICATIONS:
            break

    if prediction.abstained:
        print(f"I couldn't answer this reliably: {prediction.error}")
        return 1
    if prediction.sql is None:
        print(f"No answer: {prediction.error}")
        return 1
    try:
        result = execute_readonly(db_path, prediction.sql, max_rows=args.rows)
    except SQLExecutionError as exc:
        print(f"{prediction.sql}\n\nThe query failed: {exc}")
        return 1
    _print_answer(prediction, result)
    if args.save and isinstance(system, AgentPipeline) and not prediction.verified:
        question = with_clarifications(args.question, clarifications)
        fingerprint = system.context_for(db_path).fingerprint
        query_id = _verified_store(settings).add(db_path, question, prediction.sql, fingerprint)
        print(f"\nSaved as verified query #{query_id}.")
    return 0


def _cmd_verified_list(args: argparse.Namespace) -> int:
    settings = load_settings()
    queries = _verified_store(settings).list(args.db)
    if not queries:
        print("No verified queries yet. Save one with `querymind ask ... --save`.")
    for q in queries:
        print(f"#{q.id}  {q.question}\n     {' '.join(q.sql.split())}\n     {q.db}")
    return 0


def _cmd_verified_add(args: argparse.Namespace) -> int:
    from querymind.critic import check_query
    from querymind.drift import structure_fingerprint
    from querymind.schema import load_schema

    settings = load_settings()
    db_path = _database(args, settings)
    schema = load_schema(db_path)
    problems = check_query(db_path, args.sql, schema)
    if problems:
        print("Not saved: " + "; ".join(problems), file=sys.stderr)
        return 1
    store = _verified_store(settings)
    query_id = store.add(db_path, args.question, args.sql, structure_fingerprint(schema))
    print(f"Saved as verified query #{query_id}.")
    return 0


def _cmd_verified_remove(args: argparse.Namespace) -> int:
    if _verified_store(load_settings()).remove(args.id):
        print(f"Removed verified query #{args.id}.")
        return 0
    print(f"No verified query #{args.id}.", file=sys.stderr)
    return 1


def _cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from querymind.api import build_service, create_app

    settings = load_settings()
    paths = args.db or [settings.data_dir / "retail.sqlite"]
    if not args.db and not paths[0].is_file():
        raise ConfigError(
            f"{paths[0]} not found. Build the demo database with `querymind demo-db`."
        )
    if not args.db:
        _refresh_demo_notes(paths[0])
    service = build_service(settings, paths)
    ui_dir = args.ui
    if ui_dir is None and (Path("frontend") / "dist" / "index.html").is_file():
        ui_dir = Path("frontend") / "dist"
    if ui_dir is not None and not (ui_dir / "index.html").is_file():
        raise ConfigError(f"{ui_dir} has no index.html. Build the UI with `npm run build`.")
    names = ", ".join(service.databases)
    where = f"http://{args.host}:{args.port}"
    print(f"QueryMind on {where} ({'web app at /, ' if ui_dir else ''}API docs at /docs)")
    print(f"Databases: {names}")
    app = create_app(service, ui_dir=ui_dir, allowed_hosts=settings.allowed_hosts)
    # Behind a hosting platform's HTTPS proxy (QUERYMIND_TRUST_PROXY=on), its X-Forwarded-*
    # headers give the real scheme and visitor; otherwise only a proxy on this machine is trusted.
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="warning",
        proxy_headers=True,
        forwarded_allow_ips="*" if settings.trust_proxy else None,
    )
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
    ask.add_argument(
        "--clarify",
        action="append",
        default=[],
        metavar="ANSWER",
        help="answer a clarifying question in advance (repeatable)",
    )
    ask.add_argument("--save", action="store_true", help="save the answer as a verified query")
    ask.set_defaults(func=_cmd_ask)

    ev = commands.add_parser("eval", help="measure accuracy on the BIRD evaluation subset")
    ev.add_argument(
        "--system", choices=SYSTEMS, default="agent", help="pipeline to evaluate (default: agent)"
    )
    ev.add_argument("--abstain", action="store_true", help=abstain_help)
    ev.add_argument(
        "--suite",
        choices=["bird", "smoke", "traps"],
        default="bird",
        help="bird: benchmark accuracy; smoke: answer/clarify/decline behaviour on the demo DB; "
        "traps: queries that run but count rows twice or leave rows out, on the demo DB",
    )
    ev.add_argument(
        "--no-join-check",
        action="store_true",
        help="switch off the check for joins that repeat rows (to measure what it adds)",
    )
    ev.add_argument(
        "--detector-only",
        action="store_true",
        help="traps: score the checks on the trap queries without asking the model",
    )
    ev.add_argument("--limit", type=int, help="evaluate only the first N questions")
    ev.add_argument(
        "--penalty",
        type=float,
        default=1.0,
        help="reliability-score cost of a wrong answer (default: 1)",
    )
    ev.add_argument("--output", type=Path, help="where to write per-question results (JSON)")
    ev.set_defaults(func=_cmd_eval)

    serve = commands.add_parser("serve", help="run the HTTP API")
    serve.add_argument(
        "--db",
        type=Path,
        action="append",
        help="SQLite database to serve (repeatable; default: data/retail.sqlite)",
    )
    serve.add_argument("--host", default="127.0.0.1", help="interface (default: 127.0.0.1)")
    serve.add_argument("--port", type=int, default=8000, help="port (default: 8000)")
    serve.add_argument(
        "--ui", type=Path, help="built web app to serve at / (default: frontend/dist if built)"
    )
    serve.set_defaults(func=_cmd_serve)

    verified = commands.add_parser("verified", help="manage approved question-to-SQL pairs")
    verified_sub = verified.add_subparsers(dest="verified_command", required=True)
    v_list = verified_sub.add_parser("list", help="list verified queries")
    v_list.add_argument("--db", type=Path, help="only this database")
    v_list.set_defaults(func=_cmd_verified_list)
    v_add = verified_sub.add_parser("add", help="approve a question and its SQL")
    v_add.add_argument("question")
    v_add.add_argument("sql")
    v_add.add_argument("--db", type=Path, help="SQLite database (default: data/retail.sqlite)")
    v_add.set_defaults(func=_cmd_verified_add)
    v_remove = verified_sub.add_parser("remove", help="delete a verified query")
    v_remove.add_argument("id", type=int)
    v_remove.set_defaults(func=_cmd_verified_remove)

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
