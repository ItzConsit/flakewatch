"""Command-line interface."""

from __future__ import annotations

import argparse
import glob
import os
import shlex
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Sequence

from flakewatch import __version__
from flakewatch.analysis import FLAKY, SUSPECT, Thresholds, analyze
from flakewatch.junit import ERROR, FAILED, SKIPPED, JUnitParseError, TestResult, parse_file
from flakewatch.report import RENDERERS, ReportContext, counts, default_commit_url
from flakewatch.store import Store, StoreError

DEFAULT_DB = ".flakewatch/history.db"
PLACEHOLDER = "{junit}"


class UsageError(Exception):
    pass


# -- environment detection ------------------------------------------------


def _git(*args: str) -> Optional[str]:
    try:
        out = subprocess.run(
            ["git", *args], capture_output=True, text=True, timeout=5, check=True
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    return out or None


def detect_commit() -> Optional[str]:
    for var in (
        "FLAKEWATCH_COMMIT",
        "GITHUB_SHA",
        "CI_COMMIT_SHA",
        "BUILDKITE_COMMIT",
        "CIRCLE_SHA1",
        "GIT_COMMIT",
    ):
        if os.environ.get(var):
            return os.environ[var]
    return _git("rev-parse", "HEAD")


def detect_branch() -> Optional[str]:
    # On GitHub pull requests GITHUB_REF_NAME is "123/merge"; the head ref is
    # the useful value there.
    for var in (
        "FLAKEWATCH_BRANCH",
        "GITHUB_HEAD_REF",
        "GITHUB_REF_NAME",
        "CI_COMMIT_REF_NAME",
        "BUILDKITE_BRANCH",
        "CIRCLE_BRANCH",
        "GIT_BRANCH",
    ):
        if os.environ.get(var):
            return os.environ[var]
    branch = _git("rev-parse", "--abbrev-ref", "HEAD")
    return None if branch == "HEAD" else branch


def detect_run_id() -> Optional[str]:
    if os.environ.get("GITHUB_RUN_ID"):
        attempt = os.environ.get("GITHUB_RUN_ATTEMPT", "1")
        job = os.environ.get("GITHUB_JOB", "")
        return f"gh-{os.environ['GITHUB_RUN_ID']}-{attempt}-{job}".rstrip("-")
    for var in ("CI_JOB_ID", "BUILDKITE_JOB_ID", "CIRCLE_WORKFLOW_JOB_ID"):
        if os.environ.get(var):
            return f"{var.lower()}-{os.environ[var]}"
    return None


def expand_paths(patterns: Sequence[str]) -> list[Path]:
    """Accept files, directories (searched for *.xml) and glob patterns."""
    found: list[Path] = []
    for pattern in patterns:
        matches = glob.glob(pattern, recursive=True) if glob.has_magic(pattern) else [pattern]
        for match in sorted(matches):
            path = Path(match)
            if path.is_dir():
                found.extend(sorted(path.rglob("*.xml")))
            elif path.exists():
                found.append(path)
    seen, unique = set(), []
    for path in found:
        key = path.resolve()
        if key not in seen:
            seen.add(key)
            unique.append(path)
    return unique


def _load(paths: Sequence[Path]) -> list[TestResult]:
    results: list[TestResult] = []
    for path in paths:
        results.extend(parse_file(path))
    return results


def _describe(results: Sequence[TestResult]) -> str:
    failed = sum(1 for r in results if r.status in (FAILED, ERROR))
    skipped = sum(1 for r in results if r.status == SKIPPED)
    return f"{len(results)} results ({failed} failed, {skipped} skipped)"


# -- commands -------------------------------------------------------------


def cmd_ingest(args: argparse.Namespace) -> int:
    paths = expand_paths(args.paths)
    if not paths:
        if args.allow_empty:
            print("flakewatch: no report files found, nothing to ingest", file=sys.stderr)
            return 0
        raise UsageError(f"no report files match: {' '.join(args.paths)}")

    results = _load(paths)
    if not results and not args.allow_empty:
        raise UsageError("the report files contain no test cases")

    run_id = args.run_id or detect_run_id()
    with Store(args.db) as store:
        if run_id and store.has_run(run_id):
            print(f"flakewatch: run {run_id} is already recorded, skipping", file=sys.stderr)
            return 0
        internal = store.add_run(
            results,
            commit=args.commit or detect_commit(),
            branch=args.branch or detect_branch(),
            external_id=run_id,
        )
    print(f"Recorded run #{internal}: {_describe(results)} from {len(paths)} file(s)")
    return 0


def _thresholds(args: argparse.Namespace) -> Thresholds:
    return Thresholds(min_runs=args.min_runs)


def _exit_code(stats, fail_on: str) -> int:
    c = counts(stats)
    if fail_on == "flaky" and c[FLAKY]:
        return 1
    if fail_on == "suspect" and (c[FLAKY] or c[SUSPECT]):
        return 1
    return 0


def _write(text: str, output: Optional[str], append: bool) -> None:
    if not output or output == "-":
        sys.stdout.write(text)
        return
    Path(output).parent.mkdir(parents=True, exist_ok=True)
    with open(output, "a" if append else "w", encoding="utf-8") as fh:
        fh.write(text)


def cmd_report(args: argparse.Namespace) -> int:
    with Store(args.db) as store:
        run_ids = store.run_ids(
            branch=args.branch, window=args.window, include_reruns=args.include_reruns
        )
        history = store.history(run_ids)
    stats = analyze(history, _thresholds(args))
    ctx = ReportContext(
        runs_analyzed=len(run_ids),
        branch=args.branch,
        commit_url=args.commit_url or default_commit_url(),
        include_stable=args.all,
    )
    _write(RENDERERS[args.format](stats, ctx, args.limit), args.output, args.append)
    return _exit_code(stats, args.fail_on)


def _can_encode(text: str) -> bool:
    try:
        text.encode(sys.stdout.encoding or "ascii")
    except (UnicodeEncodeError, LookupError):
        return False
    return True


def cmd_show(args: argparse.Namespace) -> int:
    with Store(args.db) as store:
        run_ids = store.run_ids(branch=args.branch, window=args.window, include_reruns=True)
        history = store.history(run_ids, test_filter=args.test)
    if not history:
        print(f"No results for tests matching '{args.test}'.")
        return 1
    symbols = {"passed": "✓", "retried": "~", "failed": "✗", "error": "E", "skipped": "-"}
    if not _can_encode("✓✗"):
        # e.g. Windows with output redirected to a file or pipe (cp1252)
        symbols.update(passed="+", failed="x")
    for test_id, observations in sorted(history.items()):
        timeline = "".join(symbols.get(o.status, "?") for o in observations)
        print(test_id)
        print(f"  {timeline}")
        for obs in observations[-args.last :]:
            line = f"  {obs.started_at}  {(obs.commit or '-')[:7]:<7}  {obs.status:<8}"
            if obs.source != "ci":
                line += f"  [{obs.source}]"
            if obs.message and obs.status in (FAILED, ERROR):
                line += f"  {obs.message}"
            print(line.rstrip())
        print()
    return 0


def cmd_rerun(args: argparse.Namespace) -> int:
    command = list(args.command)
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        raise UsageError(
            "no command given, e.g.: flakewatch rerun -n 10 -- pytest --junitxml={junit}"
        )
    if not any(PLACEHOLDER in part for part in command):
        raise UsageError(
            f"the command must contain {PLACEHOLDER}, where the JUnit report is written"
        )
    if args.times < 2:
        raise UsageError("--times must be at least 2")

    commit = args.commit or detect_commit()
    branch = detect_branch()
    session = uuid.uuid4().hex[:12]
    run_ids: list[int] = []

    with Store(args.db) as store, tempfile.TemporaryDirectory(prefix="flakewatch-") as tmp:
        for attempt in range(1, args.times + 1):
            report = Path(tmp) / f"attempt-{attempt}.xml"
            argv = [part.replace(PLACEHOLDER, str(report)) for part in command]
            print(f"[{attempt}/{args.times}] {shlex.join(argv)}", file=sys.stderr, flush=True)
            proc = subprocess.run(
                argv,
                stdout=None if args.verbose else subprocess.DEVNULL,
                stderr=None if args.verbose else subprocess.DEVNULL,
            )
            if not report.exists():
                print(
                    f"  no report written (exit code {proc.returncode}), attempt ignored",
                    file=sys.stderr,
                )
                continue
            try:
                results = parse_file(report)
            except JUnitParseError as exc:
                print(f"  unreadable report: {exc}", file=sys.stderr)
                continue
            print(f"  {_describe(results)}", file=sys.stderr)
            run_ids.append(
                store.add_run(
                    results,
                    commit=commit,
                    branch=branch,
                    external_id=f"rerun-{session}-{attempt}",
                    source="rerun",
                )
            )
        if not run_ids:
            raise UsageError("none of the attempts produced a report")
        history = store.history(run_ids)

    stats = analyze(history, Thresholds(min_runs=2))
    ctx = ReportContext(runs_analyzed=len(run_ids), commit_url=default_commit_url())
    print(file=sys.stderr)
    sys.stdout.write(RENDERERS[args.format](stats, ctx, 0))
    return _exit_code(stats, args.fail_on)


def cmd_prune(args: argparse.Namespace) -> int:
    cutoff = datetime.now(timezone.utc) - timedelta(days=args.older_than)
    with Store(args.db) as store:
        removed = store.prune(cutoff.replace(microsecond=0).isoformat())
        remaining = store.counts()
    print(f"Removed {removed} run(s) older than {args.older_than} days; {remaining['runs']} left.")
    return 0


# -- parser ---------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="flakewatch",
        description="Find flaky tests by tracking JUnit XML results across CI runs.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--db",
        default=os.environ.get("FLAKEWATCH_DB", DEFAULT_DB),
        help=f"history database (default: $FLAKEWATCH_DB or {DEFAULT_DB})",
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser("ingest", parents=[common], help="record the results of one CI run")
    p.add_argument("paths", nargs="+", help="JUnit XML files, directories or glob patterns")
    p.add_argument("--commit", help="commit SHA (default: detected from CI or git)")
    p.add_argument("--branch", help="branch name (default: detected from CI or git)")
    p.add_argument("--run-id", help="unique ID of this CI run; a known ID is skipped")
    p.add_argument("--allow-empty", action="store_true", help="do not fail if no reports are found")
    p.set_defaults(func=cmd_ingest)

    p = sub.add_parser("report", parents=[common], help="analyze the recorded runs")
    p.add_argument("--format", choices=sorted(RENDERERS), default="text")
    p.add_argument("--output", "-o", help="write to a file instead of stdout")
    p.add_argument(
        "--append", action="store_true", help="append to --output instead of overwriting"
    )
    p.add_argument("--branch", help="only consider runs on this branch")
    p.add_argument("--window", type=int, default=200, help="analyze the last N runs (default: 200)")
    p.add_argument("--min-runs", type=int, default=3, help="runs needed for 'suspect' (default: 3)")
    p.add_argument(
        "--limit", type=int, default=25, help="max tests to list, 0 for all (default: 25)"
    )
    p.add_argument("--all", action="store_true", help="also list stable tests")
    p.add_argument(
        "--include-reruns", action="store_true", help="include runs from 'flakewatch rerun'"
    )
    p.add_argument(
        "--commit-url", help="link template for commits, e.g. https://host/repo/commit/{sha}"
    )
    p.add_argument(
        "--fail-on",
        choices=("never", "flaky", "suspect"),
        default="never",
        help="exit with code 1 if tests of this level (or worse) are found",
    )
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("show", parents=[common], help="show the run history of matching tests")
    p.add_argument("test", help="substring of the test ID")
    p.add_argument("--branch", help="only consider runs on this branch")
    p.add_argument("--window", type=int, default=200)
    p.add_argument("--last", type=int, default=10, help="detailed lines per test (default: 10)")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser(
        "rerun",
        parents=[common],
        help="run a test command several times and report tests with mixed results",
        description=(
            "Runs COMMAND repeatedly. Every occurrence of {junit} in COMMAND is replaced "
            "with the path where the JUnit report of that attempt must be written."
        ),
    )
    p.add_argument("--times", "-n", type=int, default=10, help="number of attempts (default: 10)")
    p.add_argument("--commit", help="commit SHA (default: detected from git)")
    p.add_argument("--format", choices=sorted(RENDERERS), default="text")
    p.add_argument("--verbose", "-v", action="store_true", help="show the output of the command")
    p.add_argument("--fail-on", choices=("never", "flaky", "suspect"), default="never")
    p.add_argument("command", nargs=argparse.REMAINDER, help="test command, after --")
    p.set_defaults(func=cmd_rerun)

    p = sub.add_parser("prune", parents=[common], help="delete old runs from the database")
    p.add_argument("--older-than", type=int, default=90, metavar="DAYS", help="default: 90")
    p.set_defaults(func=cmd_prune)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (UsageError, JUnitParseError, StoreError) as exc:
        print(f"flakewatch: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
