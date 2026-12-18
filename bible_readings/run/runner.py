"""Run each job in a sandbox of its own and store what it made."""
from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from bible_readings.ids import new_reading_id
from bible_readings.run.adapters.base import EventSummary, HarnessAdapter
from bible_readings.run.answer import (
    AnswerError,
    collect_answer,
    more_than_the_sentence,
    parse_answer,
    printable,
)
from bible_readings.run.credential import Credential
from bible_readings.run.inputs import RunInput
from bible_readings.run.plan import RunKey
from bible_readings.run.proxy import AllowlistProxy
from bible_readings.run.recipes import LoadedRecipe
from bible_readings.run.report import RunRecord
from bible_readings.run.sandbox import (
    PROXY_URL,
    SandboxError,
    SandboxLimits,
    SandboxResult,
    SandboxSpec,
    run_sandboxed,
)
from bible_readings.schema import Run
from bible_readings.store import (
    ReadingEntry,
    ReadingStore,
    ReadingStoreError,
    reading_directory_files,
)

_MAX_ATTEMPTS = 2
_MAX_LOG_BYTES = 8 * 1024 * 1024
_LONG_FLAG = "maybe_more_than_the_sentence"


@dataclass(frozen=True)
class Job:
    key: RunKey
    loaded: LoadedRecipe
    input: RunInput


@dataclass(frozen=True)
class ReadyHarness:
    adapter: HarnessAdapter
    version: str


@dataclass(frozen=True)
class RunSettings:
    root: Path
    log_dir: Path
    limits: SandboxLimits
    harnesses: Mapping[str, ReadyHarness]
    credential: Credential | None


@dataclass(frozen=True)
class _Attempt:
    result: SandboxResult
    answer: bytes | None
    problem: AnswerError | None
    extra_files: tuple[str, ...]
    refused: tuple[str, ...]
    started: datetime
    ended: datetime


def utc_text(moment: datetime) -> str:
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _environment(
    adapter: HarnessAdapter, launch_env: Mapping[str, str],
    credential: Credential | None,
) -> dict[str, str]:
    env = dict(launch_env)
    if adapter.provider_host is not None:
        env |= {"HTTPS_PROXY": PROXY_URL, "https_proxy": PROXY_URL,
                "NO_PROXY": "127.0.0.1,localhost"}
    if adapter.key_env is not None:
        if credential is None:
            raise SandboxError("this harness needs a key and none is loaded")
        # The only place the key leaves its wrapper.
        env[adapter.key_env] = credential.reveal()
    return env


def _attempt(job: Job, settings: RunSettings, stop: threading.Event) -> _Attempt:
    recipe = job.loaded.recipe
    adapter = settings.harnesses[recipe.harness].adapter
    launch = adapter.launch(model=recipe.model, effort=recipe.effort)
    with tempfile.TemporaryDirectory(
        prefix="readings-", ignore_cleanup_errors=True
    ) as name:
        work = Path(name)
        out_dir = work / "out"
        out_dir.mkdir()
        input_file = work / "input.md"
        input_file.write_text(job.input.text, encoding="utf-8")
        spec = SandboxSpec(
            command=launch.command,
            out_dir=out_dir,
            input_file=input_file,
            read_only=launch.read_only,
            env=_environment(adapter, launch.env, settings.credential),
        )
        started = datetime.now(UTC)
        refused: tuple[str, ...] = ()
        if adapter.provider_host is None:
            result = run_sandboxed(spec, settings.limits, stop=stop)
        else:
            socket_path = work / "p.sock"
            with AllowlistProxy(socket_path, adapter.provider_host) as proxy:
                result = run_sandboxed(
                    replace(spec, proxy_socket=socket_path),
                    settings.limits, stop=stop,
                )
                refused = proxy.refused
        ended = datetime.now(UTC)
        collected = collect_answer(out_dir)
    return _Attempt(
        result, collected.raw, collected.problem, collected.extra_files,
        refused, started, ended,
    )


def _write_logs(
    job: Job, settings: RunSettings, attempt: _Attempt, number: int
) -> None:
    settings.log_dir.mkdir(exist_ok=True)
    key = job.key
    stem = (
        f"{key.sentence_id}.{key.recipe_id}.{key.repeat}."
        f"{new_reading_id(now=attempt.started)}.attempt-{number}"
    )
    for suffix, data in (
        ("stdout", attempt.result.stdout), ("stderr", attempt.result.stderr)
    ):
        if settings.credential is not None:
            data = settings.credential.redact(data)
        path = settings.log_dir / f"{stem}.{suffix}"
        path.write_bytes(data[-_MAX_LOG_BYTES:])


def _holds_key(credential: Credential | None, *parts: bytes) -> bool:
    return credential is not None and any(
        credential.appears_in(part) for part in parts
    )


def _store(
    job: Job, settings: RunSettings, attempt: _Attempt, answer: bytes
) -> tuple[str, list[str], EventSummary]:
    """Check the answer and add it. Returns id, flags and the log's summary."""
    recipe = job.loaded.recipe
    harness = settings.harnesses[recipe.harness]
    if _holds_key(settings.credential, answer):
        raise AnswerError("key_in_answer", "the answer held the provider key")
    reading = parse_answer(answer, recipe)
    events = harness.adapter.read_events(
        attempt.result.stdout, attempt.result.stderr
    )
    if events.model_reported is None:
        raise AnswerError(
            "no_model_reported", "the harness's log names no model"
        )
    flags: list[str] = []
    if more_than_the_sentence(reading.english, job.input.match_key.text_sblgnt):
        reading = reading.model_copy(update={_LONG_FLAG: True})
        flags.append(_LONG_FLAG)
    if events.model_reported != recipe.model:
        flags.append("model_differs")
    run = Run(
        recipe_id=job.loaded.id,
        harness=recipe.harness,
        harness_version=harness.version,
        model_requested=recipe.model,
        model_reported=events.model_reported,
        model_reported_by=events.model_reported_by,
        effort=recipe.effort,
        started_at=utc_text(attempt.started),
        ended_at=utc_text(attempt.ended),
        generated_at=utc_text(attempt.ended),
        latency_ms=attempt.result.duration_ms,
        tokens=events.tokens,
        prompt_sha256=recipe.prompt_sha256,
        source_sha256=job.input.source_sha256,
        match_key=job.input.match_key,
    )
    # The bytes about to be written, so an escaped key is caught as well.
    files = reading_directory_files(reading, job.input.source, run)
    if _holds_key(settings.credential, *files.values()):
        raise AnswerError("key_in_answer", "the answer held the provider key")
    reading_id = ReadingStore(settings.root).add(
        ReadingEntry(
            reading=reading, source=job.input.source, run=run, recipe=recipe,
            id=new_reading_id(now=attempt.ended),
        )
    )
    return reading_id, flags, events


def _run_attempts(
    job: Job, settings: RunSettings, stop: threading.Event, record: RunRecord
) -> None:
    retryable = {"invalid_answer", "empty_english", "no_answer"}
    for number in range(1, _MAX_ATTEMPTS + 1):
        if stop.is_set():
            return
        record.attempts = number
        attempt = _attempt(job, settings, stop)
        result = attempt.result
        record.duration_ms += result.duration_ms
        record.extra_files = list(attempt.extra_files)
        record.refused_requests = list(attempt.refused)
        _write_logs(job, settings, attempt, number)
        try:
            if result.stopped:
                raise AnswerError("interrupted", "the runner was stopped")
            if result.timed_out:
                raise AnswerError("timed_out", "killed at the time limit")
            if result.exit_code != 0:
                raise AnswerError(
                    "harness_failed", f"exit code {result.exit_code}; see its log"
                )
            if attempt.problem is not None:
                raise attempt.problem
            assert attempt.answer is not None
            record.reading_id, record.flags, events = _store(
                job, settings, attempt, attempt.answer
            )
            record.model_reported = events.model_reported
            record.model_reported_by = events.model_reported_by
        except AnswerError as exc:
            record.error, record.detail = exc.code, exc.detail
            if exc.code not in retryable:
                return
            continue
        record.outcome, record.error, record.detail = "finished", None, None
        return


def _redacted(record: RunRecord, credential: Credential | None) -> RunRecord:
    # File names, hosts and error text in a record can come from inside the
    # sandbox.
    if credential is None:
        return record
    return RunRecord.model_validate_json(
        credential.redact(record.model_dump_json().encode("utf-8"))
    )


def run_job(
    job: Job, settings: RunSettings, stop: threading.Event
) -> RunRecord:
    record = pending_record(job)
    if stop.is_set():
        return record
    record.outcome, record.error = "failed", None
    try:
        _run_attempts(job, settings, stop, record)
    except (SandboxError, ReadingStoreError, OSError) as exc:
        record.error = "not_saved" if isinstance(
            exc, ReadingStoreError) else "runner_error"
        record.detail = printable(str(exc))
    return _redacted(record, settings.credential)


def pending_record(job: Job) -> RunRecord:
    return RunRecord(
        sentence_id=job.key.sentence_id,
        recipe_id=job.key.recipe_id,
        repeat=job.key.repeat,
        outcome="not_started",
        error="not_started",
        model_requested=job.loaded.recipe.model,
    )


def wait_for(futures: Sequence[Future[None]]) -> None:
    wait(futures)
    for future in futures:
        future.result()


def run_jobs(
    jobs: Sequence[Job],
    settings: RunSettings,
    concurrency: int,
    on_record: Callable[[RunRecord], None],
) -> bool:
    """Run every job, ``concurrency`` at a time. False when interrupted."""
    stop = threading.Event()

    def work(job: Job) -> None:
        on_record(run_job(job, settings, stop))

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futures = [pool.submit(work, job) for job in jobs]
        try:
            wait_for(futures)
        except BaseException as exc:
            # Stops the running sandboxes; leaving the pool waits for them.
            stop.set()
            if not isinstance(exc, KeyboardInterrupt):
                raise
            return False
    return True
