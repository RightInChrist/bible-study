"""``python -m bible_readings.run``: make readings, or seed a root."""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import math
import os
import re
import sys
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from bible_readings.run.adapters import KEY_PROVIDER, real_adapters
from bible_readings.run.adapters.base import HarnessAdapter
from bible_readings.run.answer import printable
from bible_readings.run.credential import (
    Credential,
    CredentialError,
    load_credential,
)
from bible_readings.run.errors import SetupError
from bible_readings.run.inputs import open_source_db, resolve_input
from bible_readings.run.plan import RunKey, load_plan
from bible_readings.run.recipes import load_recipe
from bible_readings.run.report import (
    HarnessRecord,
    Report,
    ReportFile,
    RunRecord,
    claimed_readings,
)
from bible_readings.run.resume import finished_runs
from bible_readings.run.runner import (
    Job,
    ReadyHarness,
    RunSettings,
    pending_record,
    run_jobs,
    utc_text,
)
from bible_readings.run.sandbox import (
    SandboxError,
    SandboxLimits,
    SandboxSpec,
    run_sandboxed,
    sandbox_problem,
)
from bible_readings.run.seeding import seed_root
from bible_readings.validate import validate

AdapterFactories = Mapping[str, Callable[[], HarnessAdapter]]

_MAX_CONCURRENCY = 8
_VERSION_RE = re.compile(r"\d+\.\d+\.\d+[0-9A-Za-z.+-]{0,40}")


def _seconds(text: str) -> float:
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError("must be a number more than 0")
    return value


def _run_count(text: str) -> int:
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bible_readings.run",
        description="Run every sentence x recipe x repeat in a plan file, "
        "each in its own sandbox. 'seed --to <root>' adds the listener "
        "prompts and recipes to a readings root.",
    )
    parser.add_argument("--plan", required=True, type=Path, help="plan file")
    parser.add_argument(
        "--to", dest="root", required=True, type=Path, help="readings root"
    )
    parser.add_argument(
        "--db", required=True, type=Path, help="the app's SQLite database"
    )
    parser.add_argument(
        "--limit", type=_run_count, default=0,
        help="the most runs you allow to start",
    )
    parser.add_argument(
        "--concurrency", type=int, default=2,
        choices=range(1, _MAX_CONCURRENCY + 1), metavar="1-8",
    )
    parser.add_argument(
        "--timeout-seconds", type=_seconds, default=600.0,
        help="the time limit for each attempt",
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="print each run and what it would be shown; start nothing",
    )
    return parser


def _seed_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m bible_readings.run seed",
        description="Add the listener prompts and recipes that are missing.",
    )
    parser.add_argument(
        "--to", dest="root", required=True, type=Path, help="readings root"
    )
    return parser


def _seed(root: Path) -> int:
    added = seed_root(root)
    for name in added:
        print(name)
    print(f"added {len(added)} file{'' if len(added) == 1 else 's'}")
    return 0


def _checked_root(root: Path, plan_path: Path) -> None:
    if plan_path.resolve().is_relative_to(root.resolve()):
        raise SetupError(
            "the plan is inside the readings root; its report would be too"
        )
    problems = validate(root)
    if problems:
        shown = "\n".join(f"  {problem}" for problem in problems[:10])
        raise SetupError(
            f"{root} doesn't pass check ({len(problems)} problems):\n{shown}"
        )


def _load_jobs(args: argparse.Namespace) -> list[Job]:
    keys = load_plan(args.plan)
    recipes = {
        rid: load_recipe(args.root, rid)
        for rid in sorted({key.recipe_id for key in keys})
    }
    with open_source_db(args.db) as conn:
        inputs = {
            pair: resolve_input(conn, pair[0], recipes[pair[1]])
            for pair in sorted({(key.sentence_id, key.recipe_id) for key in keys})
        }
    return [
        Job(key, recipes[key.recipe_id], inputs[(key.sentence_id, key.recipe_id)])
        for key in keys
    ]


@contextmanager
def _only_runner(root: Path) -> Iterator[None]:
    # A lock on the directory itself: a lock file there would fail `check`.
    handle = os.open(root, os.O_RDONLY)
    try:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SetupError(f"another runner is writing to {root}") from None
        yield
    finally:
        os.close(handle)


def _ready_harness(name: str, adapter: HarnessAdapter) -> ReadyHarness:
    """Start its ``--version`` with no network and no key."""
    if not adapter.binary.is_file():
        raise SetupError(f"{name}: no program at {adapter.binary}")
    launch = adapter.version_launch()
    with tempfile.TemporaryDirectory(prefix="readings-") as out_dir:
        result = run_sandboxed(
            SandboxSpec(
                command=launch.command, out_dir=Path(out_dir),
                read_only=launch.read_only, env=launch.env,
            ),
            SandboxLimits(timeout_seconds=60),
        )
    text = result.stdout.decode("utf-8", "replace")
    match = _VERSION_RE.search(text)
    if result.exit_code != 0 or match is None:
        raise SetupError(
            f"{name} doesn't start in the sandbox: exit code "
            f"{result.exit_code}: {printable(result.stderr.decode('utf-8', 'replace'))}"
        )
    return ReadyHarness(adapter, match.group(0))


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _chosen_adapters(
    jobs: Sequence[Job], factories: AdapterFactories
) -> dict[str, HarnessAdapter]:
    names = sorted({job.loaded.recipe.harness for job in jobs})
    unknown = [name for name in names if name not in factories]
    if unknown:
        raise SetupError(f"no such harness here: {', '.join(unknown)}")
    return {name: factories[name]() for name in names}


def _credential(adapters: Mapping[str, HarnessAdapter]) -> Credential | None:
    if all(adapter.key_env is None for adapter in adapters.values()):
        return None
    auth_file = os.environ.get("READINGS_AUTH_FILE")
    return load_credential(
        KEY_PROVIDER,
        Path(auth_file) if auth_file else None,
        os.environ.get("READINGS_AUTH_ENV") or None,
    )


def _line(record: RunRecord) -> str:
    parts = [record.outcome if record.error is None
             else f"{record.outcome} ({record.error}: {record.detail})"]
    parts.append(f"{record.duration_ms / 1000:.0f} s")
    if record.attempts > 1:
        parts.append(f"{record.attempts} attempts")
    parts += record.flags
    return f"{record.key}: {', '.join(parts)}"


def _execute(
    args: argparse.Namespace,
    jobs: Sequence[Job],
    finished: Mapping[RunKey, str],
    factories: AdapterFactories,
) -> int:
    pending = [job for job in jobs if job.key not in finished]
    adapters = _chosen_adapters(pending, factories)
    credential = _credential(adapters)
    problem = sandbox_problem()
    if problem is not None:
        raise SetupError(f"the sandbox can't start, so nothing runs: {problem}")
    harnesses = {
        name: _ready_harness(name, adapter) for name, adapter in adapters.items()
    }
    records = [pending_record(job) for job in jobs]
    for record in records:
        if record.key in finished:
            record.outcome, record.error = "already_finished", None
            record.reading_id = finished[record.key]
    report = ReportFile(args.plan, Report(
        started_at=utc_text(datetime.now(UTC)),
        concurrency=args.concurrency,
        harnesses={
            name: HarnessRecord(
                version=ready.version, sha256=_sha256(ready.adapter.binary)
            )
            for name, ready in harnesses.items()
        },
        runs=records,
    ))

    def on_record(record: RunRecord) -> None:
        report.update(record)
        if record.outcome != "not_started":
            print(_line(record), flush=True)

    completed = run_jobs(
        pending,
        RunSettings(
            root=args.root,
            log_dir=args.plan.with_name(f"{args.plan.stem}.logs"),
            limits=SandboxLimits(timeout_seconds=args.timeout_seconds),
            harnesses=harnesses,
            credential=credential,
        ),
        args.concurrency,
        on_record,
    )
    report.finish(utc_text(datetime.now(UTC)))
    outcomes = [record.outcome for record in report.report.runs]
    print(
        f"{outcomes.count('finished')} finished, {outcomes.count('failed')} "
        f"failed, {outcomes.count('not_started')} not started, "
        f"{outcomes.count('already_finished')} finished earlier. "
        f"Report: {report.path}"
    )
    if not completed:
        return 130
    return 1 if "failed" in outcomes else 0


def _run(args: argparse.Namespace, factories: AdapterFactories) -> int:
    _checked_root(args.root, args.plan)
    with _only_runner(args.root):
        jobs = _load_jobs(args)
        finished = finished_runs(
            args.root,
            [job.key for job in jobs],
            {job.key.sentence_id: job.input.match_key.text_sblgnt for job in jobs},
            claimed_readings(args.plan),
        )
        pending = [job for job in jobs if job.key not in finished]
        print(
            f"{len(jobs)} runs in the plan, {len(finished)} already finished, "
            f"{len(pending)} runs to start (each makes at most 2 attempts)."
        )
        if args.dry_run:
            for job in pending:
                recipe = job.loaded.recipe
                print(
                    f"\n===== {job.key} ({recipe.harness}, {recipe.model}, "
                    f"{recipe.effort})\n{job.input.text}"
                )
            return 0
        if len(pending) > args.limit:
            print(f"Stopped: --limit {args.limit} doesn't cover them.")
            return 2
        if not pending:
            return 0
        return _execute(args, jobs, finished, factories)


def main(
    argv: Sequence[str] | None = None,
    *,
    adapters: AdapterFactories | None = None,
) -> int:
    """``adapters`` is replaced only by tests."""
    arguments = sys.argv[1:] if argv is None else list(argv)
    factories = real_adapters(os.environ) if adapters is None else adapters
    try:
        if arguments[:1] == ["seed"]:
            return _seed(_seed_parser().parse_args(arguments[1:]).root)
        return _run(_parser().parse_args(arguments), factories)
    except (SetupError, CredentialError, SandboxError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
