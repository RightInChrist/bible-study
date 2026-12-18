"""The runner end to end: a fake harness in the real sandbox, every outcome."""
from __future__ import annotations

import fcntl
import json
import os
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import pytest

from api.admin.alignment import normalize_text
from api.tests.readings_support import make_recipe, sha256_hex
from api.tests.run_fakes import FAKE_SCRIPT, FakeAdapter
from api.tests.run_support import SENTINEL, require_sandbox
from bible_readings.ids import recipe_id
from bible_readings.run import runner
from bible_readings.run.cli import main
from bible_readings.run.sandbox import SandboxLimits, SandboxResult, SandboxSpec
from bible_readings.schema import ModelSource, json_file_bytes
from bible_readings.store import ReadingStore, StoredReading
from bible_readings.validate import validate

PROMPT = """---
name: test
version: {version}
description: a test prompt
requires_greek: true
output_format: json
wants_context_window: {window}
compatible_source_sets:
  - BOTH_GREEK
  - BYZ_ONLY
---

Read the marked sentence.
"""


@dataclass
class Bench:
    """A readings root, a plan beside it and a fake harness."""

    base: Path
    db: Path
    adapter: FakeAdapter

    @property
    def root(self) -> Path:
        return self.base / "readings"

    @property
    def plan(self) -> Path:
        return self.base / "plan.json"

    def recipe(
        self, name: str = "listener", *, source_set: str = "BOTH_GREEK",
        listener: str | None = "a disciple", window: str = "true",
        harness: str = "fake",
    ) -> str:
        prompt = PROMPT.format(version=name, window=window).encode()
        (self.root / "prompts").mkdir(parents=True, exist_ok=True)
        (self.root / "recipes").mkdir(exist_ok=True)
        (self.root / "prompts" / f"{name}.md").write_bytes(prompt)
        recipe = make_recipe(
            prompt_sha256=sha256_hex(prompt), name=name, harness=harness,
            prompt_id=name, source_set_id=source_set, listener=listener,
        )
        rid = recipe_id(recipe)
        (self.root / "recipes" / f"{rid}.json").write_bytes(
            json_file_bytes(recipe)
        )
        return rid

    def write_plan(
        self, *recipes: str, sentences: tuple[str, ...] = ("mat-6-33",),
        repeats: int = 1,
    ) -> None:
        self.plan.write_text(json.dumps({"runs": [{
            "sentences": sentences, "recipes": recipes, "repeats": repeats,
        }]}))

    def run(self, *extra: str, limit: int = 100) -> int:
        return main(
            ["--plan", str(self.plan), "--to", str(self.root),
             "--db", str(self.db), "--limit", str(limit), *extra],
            adapters={"fake": lambda: self.adapter},
        )

    def reports(self) -> list[dict[str, object]]:
        paths = sorted(
            self.base.glob("plan.report.*.json"), key=lambda p: p.stat().st_mtime_ns
        )
        return [json.loads(path.read_text()) for path in paths]

    def records(self) -> list[dict[str, object]]:
        return self.reports()[-1]["runs"]  # type: ignore[return-value]

    def readings(self) -> list[StoredReading]:
        return ReadingStore(self.root).list()

    def files(self) -> dict[str, bytes]:
        return {
            str(path.relative_to(self.base)): path.read_bytes()
            for path in self.base.rglob("*") if path.is_file()
        }


@pytest.fixture
def bench(tmp_path: Path, readings_source_db: Path) -> Bench:
    require_sandbox()
    script = tmp_path / "fake.py"
    script.write_text(FAKE_SCRIPT)
    base = tmp_path / "bench"
    (base / "readings").mkdir(parents=True)
    return Bench(base, readings_source_db, FakeAdapter(script))


def sentence_row(db: Path, sentence_id: str) -> sqlite3.Row:
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        return conn.execute(
            "SELECT s.*, (SELECT manifest_hash FROM fixture_version) AS version "
            "FROM sentences s WHERE sentence_id = ?", (sentence_id,),
        ).fetchone()
    finally:
        conn.close()


def test_the_limit_must_cover_the_runs(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.write_plan(bench.recipe(), sentences=("mat-6-33", "mat-5-3"), repeats=2)
    before = bench.files()
    assert bench.run(limit=3) == 2
    assert "4 runs to start" in capsys.readouterr().out
    assert bench.adapter.launches == 0
    assert bench.files() == before


def test_dry_run_shows_the_input_and_starts_nothing(
    bench: Bench, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def never(*args: object, **kwargs: object) -> SandboxResult:
        raise AssertionError("a dry run started a sandbox")

    monkeypatch.setattr(runner, "run_sandboxed", never)
    rid = bench.recipe()
    bench.write_plan(rid)
    before = bench.files()
    assert bench.run("--dry-run", limit=0) == 0
    out = capsys.readouterr().out
    greek = str(sentence_row(bench.db, "mat-6-33")["text_sblgnt"])
    assert f"mat-6-33 x {rid} x 1" in out
    assert "Read the marked sentence." in out
    assert greek in out
    assert bench.files() == before


def test_a_valid_answer_becomes_one_reading(bench: Bench) -> None:
    rid = bench.recipe()
    bench.write_plan(rid)
    assert bench.run() == 0
    assert validate(bench.root) == []
    (reading,) = bench.readings()
    row = sentence_row(bench.db, "mat-6-33")
    run = reading.run
    assert reading.reading.english == "Put God's reign first."
    assert (run.harness, run.harness_version) == ("fake", "1.2.3")
    assert run.model_requested == run.model_reported == "deepseek-v4.1-flash"
    assert run.effort == "high"
    assert run.recipe_id == rid
    assert run.tokens is not None
    assert (run.tokens.input_tokens, run.tokens.output_tokens) == (11, 7)
    assert run.started_at is not None and run.ended_at is not None
    assert run.started_at < run.ended_at == run.generated_at
    assert run.latency_ms is not None and run.latency_ms > 0
    key = run.match_key
    assert key.sentence_id == "mat-6-33"
    assert normalize_text(key.text_sblgnt) == normalize_text(row["text_sblgnt"])
    assert key.fixture_version == row["version"]
    assert key.verse_range.start_verse == row["start_verse"]
    assert run.prompt_sha256 == reading.recipe.prompt_sha256
    assert run.source_sha256 == sha256_hex(reading.source_bytes)

    (record,) = bench.records()
    assert record["outcome"] == "finished"
    assert record["reading_id"] == reading.id
    assert record["attempts"] == 1
    assert record["flags"] == []
    assert record["model_reported"] == "deepseek-v4.1-flash"
    assert bench.reports()[-1]["harnesses"]["fake"]["sha256"] == sha256_hex(  # type: ignore[index]
        FAKE_SCRIPT.encode()
    )


def shown_text(bench: Bench) -> str:
    (log,) = (bench.base / "plan.logs").glob("*.stdout")
    for line in log.read_text().splitlines():
        event = json.loads(line)
        if event["type"] == "shown":
            return str(event["text"])
    raise AssertionError("the fake logged no input")


def test_the_model_is_shown_the_apps_bundle(bench: Bench) -> None:
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    text = shown_text(bench)
    (reading,) = bench.readings()
    bundle = text.split("## Source bundle\n\n```json\n")[1].split("\n```")[0]
    assert json.loads(bundle) == reading.source
    assert len(reading.source["adjacent_context"]["before"]) == 3  # type: ignore[index]
    assert "/out/answer.json" in text


def test_the_match_key_is_not_shown_when_the_source_set_lacks_it(
    bench: Bench,
) -> None:
    bench.write_plan(bench.recipe(source_set="BYZ_ONLY", window="false"))
    assert bench.run() == 0
    (reading,) = bench.readings()
    key = reading.run.match_key
    assert key.text_sblgnt
    assert "sblgnt" not in reading.source
    assert key.text_sblgnt not in shown_text(bench)


def test_invalid_output_is_retried_once(bench: Bench) -> None:
    bench.adapter.modes = ["invalid", "valid"]
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    assert len(bench.readings()) == 1
    assert bench.records()[0]["attempts"] == 2


@pytest.mark.parametrize("mode, error", [
    ("invalid", "invalid_answer"), ("empty", "empty_english"),
    ("no_grounds", "invalid_answer"), ("nothing", "no_answer"),
    ("paths_as_fields", "invalid_answer"),
])
def test_invalid_twice_is_a_failure_and_no_reading(
    bench: Bench, mode: str, error: str
) -> None:
    bench.adapter.modes = [mode]
    bench.write_plan(bench.recipe())
    assert bench.run() == 1
    assert bench.adapter.launches == 2
    assert bench.readings() == []
    assert not (bench.root / "data").exists()
    (record,) = bench.records()
    assert (record["outcome"], record["error"], record["attempts"]) == (
        "failed", error, 2
    )


def test_a_missing_listener_field_is_fine_for_other_recipes(bench: Bench) -> None:
    bench.adapter.modes = ["no_grounds"]
    bench.write_plan(bench.recipe(listener=None))
    assert bench.run() == 0


def test_long_english_is_kept_and_flagged(bench: Bench) -> None:
    bench.adapter.modes = ["long"]
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    (reading,) = bench.readings()
    assert reading.reading.maybe_more_than_the_sentence is True
    assert bench.records()[0]["flags"] == ["maybe_more_than_the_sentence"]
    assert validate(bench.root) == []


def test_another_model_is_kept_and_labelled(bench: Bench) -> None:
    bench.adapter.modes = ["other_model"]
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    run = bench.readings()[0].run
    assert run.model_requested == "deepseek-v4.1-flash"
    assert run.model_reported == "DeepSeek-V4.1-Flash-1214"
    assert bench.records()[0]["flags"] == ["model_differs"]


@pytest.mark.parametrize("source", ["provider", "harness_config"])
def test_the_reading_says_who_named_the_model(
    bench: Bench, source: ModelSource
) -> None:
    bench.adapter.reported_by = source
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    (reading,) = bench.readings()
    assert reading.run.model_reported_by == source
    stored = json.loads((reading.directory / "run.json").read_text())
    assert stored["model_reported_by"] == source
    assert bench.records()[0]["model_reported_by"] == source
    assert validate(bench.root) == []


def test_a_log_that_names_no_model_is_a_failure(bench: Bench) -> None:
    bench.adapter.modes = ["no_model"]
    bench.write_plan(bench.recipe())
    assert bench.run() == 1
    assert bench.readings() == []
    assert bench.records()[0]["error"] == "no_model_reported"


@pytest.mark.parametrize("mode, error, timeout", [
    ("timeout", "timed_out", "1"), ("crash", "harness_failed", "30"),
    ("crash_early", "harness_failed", "30"),
])
def test_a_timeout_or_crash_fails_at_once_and_leaves_nothing(
    bench: Bench, mode: str, error: str, timeout: str
) -> None:
    bench.adapter.modes = [mode]
    bench.write_plan(bench.recipe())
    assert bench.run("--timeout-seconds", timeout) == 1
    assert bench.adapter.launches == 1
    assert not (bench.root / "data").exists()
    assert validate(bench.root) == []
    assert bench.records()[0]["error"] == error


@pytest.mark.parametrize("option, value", [
    ("--timeout-seconds", "nan"), ("--timeout-seconds", "inf"),
    ("--timeout-seconds", "-inf"), ("--timeout-seconds", "0"),
    ("--timeout-seconds", "-1"), ("--timeout-seconds", "soon"),
    ("--concurrency", "0"), ("--concurrency", "-1"), ("--limit", "-1"),
])
def test_a_number_that_is_no_limit_is_refused(
    bench: Bench, capsys: pytest.CaptureFixture[str], option: str, value: str
) -> None:
    bench.write_plan(bench.recipe())
    with pytest.raises(SystemExit) as stopped:
        bench.run(f"{option}={value}")
    assert stopped.value.code == 2
    assert option in capsys.readouterr().err
    assert bench.adapter.launches == 0


def test_a_second_file_is_ignored_and_reported(bench: Bench) -> None:
    bench.adapter.modes = ["second_file"]
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    (reading,) = bench.readings()
    assert sorted(p.name for p in reading.directory.iterdir()) == [
        "reading.json", "run.json", "source.json",
    ]
    assert bench.records()[0]["extra_files"] == ["more", "second.json"]


def test_a_request_to_another_host_is_refused_and_reported(bench: Bench) -> None:
    bench.adapter.modes = ["reach_out"]
    bench.adapter.provider_host = "model.invalid"
    bench.write_plan(bench.recipe())
    assert bench.run() == 0
    assert bench.records()[0]["refused_requests"] == ["CONNECT evil.test:443"]


def test_an_answer_cannot_choose_its_path(bench: Bench) -> None:
    bench.adapter.modes = ["paths_in_text"]
    bench.write_plan(bench.recipe())
    before = set(bench.files())
    assert bench.run() == 0
    (reading,) = bench.readings()
    assert reading.directory.parent == bench.root / "data" / "6" / "mat-6-33"
    new = {name for name in set(bench.files()) - before if name.startswith("readings/")}
    assert {str(Path(name).parent) for name in new} == {
        f"readings/data/6/mat-6-33/{reading.id}"
    }
    assert validate(bench.root) == []


def test_a_second_invocation_runs_only_what_is_missing(bench: Bench) -> None:
    rid = bench.recipe()
    bench.write_plan(rid, sentences=("mat-6-33", "mat-5-3"))
    bench.adapter.modes = ["valid", "crash"]
    assert bench.run("--concurrency", "1") == 1
    assert bench.adapter.launches == 2
    bench.adapter.modes = ["valid"]
    assert bench.run("--concurrency", "1") == 0
    assert bench.adapter.launches == 3
    assert [r["outcome"] for r in bench.records()] == ["already_finished", "finished"]
    assert len(bench.readings()) == 2
    assert bench.run(limit=0) == 0
    assert bench.adapter.launches == 3


def test_resume_needs_only_the_files_in_the_root(bench: Bench) -> None:
    rid = bench.recipe()
    bench.write_plan(rid)
    assert bench.run() == 0
    for report in bench.base.glob("plan.report.*"):
        report.unlink()
    bench.write_plan(rid, repeats=3)
    assert bench.run(limit=2) == 0
    assert bench.adapter.launches == 3
    assert len({reading.id for reading in bench.readings()}) == 3


def test_a_reading_of_other_greek_does_not_count_as_finished(bench: Bench) -> None:
    rid = bench.recipe()
    bench.write_plan(rid)
    assert bench.run() == 0
    (reading,) = bench.readings()
    path = reading.directory / "run.json"
    run = json.loads(path.read_text())
    run["match_key"]["text_sblgnt"] = "ἄλλο τι"
    path.write_text(json.dumps(run))
    assert bench.run() == 0
    assert bench.adapter.launches == 2


def test_concurrency_never_exceeds_the_setting(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    lock = threading.Lock()
    running = peak = 0
    real = runner.run_sandboxed

    def counted(
        spec: SandboxSpec, limits: SandboxLimits,
        *, stop: threading.Event | None = None,
    ) -> SandboxResult:
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        try:
            return real(spec, limits, stop=stop)
        finally:
            with lock:
                running -= 1

    monkeypatch.setattr(runner, "run_sandboxed", counted)
    bench.adapter.modes = ["slow"]
    bench.write_plan(bench.recipe(), repeats=6)
    assert bench.run() == 0
    assert peak == 2
    assert len(bench.readings()) == 6


def _sentinel_places(bench: Bench) -> list[str]:
    return [
        name for name, data in bench.files().items()
        if SENTINEL.encode() in data and name != "auth.json"
    ]


@pytest.mark.parametrize("mode, code", [
    ("key_in_logs", 0), ("key_in_answer", 1), ("key_escaped", 1),
    ("key_in_field_name", 1), ("key_in_file_name", 0),
])
def test_the_key_is_in_no_file_and_no_output(
    bench: Bench, capfd: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch, mode: str, code: int,
) -> None:
    auth = bench.base / "auth.json"
    auth.write_text(json.dumps({"opencode-go": {"type": "api", "key": SENTINEL}}))
    monkeypatch.setenv("READINGS_AUTH_FILE", str(auth))
    bench.adapter.key_env = "FAKE_KEY"
    bench.adapter.modes = [mode]
    bench.write_plan(bench.recipe())
    assert bench.run() == code
    assert _sentinel_places(bench) == []
    captured = capfd.readouterr()
    assert SENTINEL not in captured.out + captured.err
    logs = b"".join(p.read_bytes() for p in (bench.base / "plan.logs").iterdir())
    assert (b"[redacted key]" in logs) == (mode == "key_in_logs")
    if mode in ("key_in_answer", "key_escaped"):
        assert bench.records()[0]["error"] == "key_in_answer"
        assert bench.adapter.launches == 1


def test_a_missing_key_stops_before_any_run(
    bench: Bench, capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("READINGS_AUTH_FILE", raising=False)
    monkeypatch.delenv("READINGS_AUTH_ENV", raising=False)
    bench.adapter.key_env = "FAKE_KEY"
    bench.write_plan(bench.recipe())
    assert bench.run() == 2
    assert "READINGS_AUTH_FILE" in capsys.readouterr().err
    assert bench.adapter.launches == 0


def test_bad_setups_stop_before_any_run(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    rid = bench.recipe()

    def refused(expected: str) -> None:
        assert bench.run() == 2
        assert expected in capsys.readouterr().err
        assert bench.adapter.launches == 0

    bench.write_plan(rid, sentences=("mat-6-999",))
    refused("mat-6-999")
    bench.write_plan("nobody-0123abcd")
    refused("nobody-0123abcd")
    bench.write_plan(bench.recipe("unknown", harness="sh"))
    refused("sh")
    bench.write_plan(bench.recipe("window", source_set="BYZ_ONLY"))
    refused("context window")
    bench.write_plan(rid)
    stray = bench.root / "stray.txt"
    stray.touch()
    refused("stray.txt")
    stray.unlink()
    # A prompt edited after its recipe was made no longer matches its hash.
    prompt = bench.root / "prompts" / "listener.md"
    prompt.write_bytes(prompt.read_bytes() + b"\nMore.\n")
    refused("hash mismatch")


def test_the_plan_may_not_sit_in_the_readings_root(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.write_plan(bench.recipe())
    inside = bench.root / "data" / "plan.json"
    inside.parent.mkdir()
    inside.write_bytes(bench.plan.read_bytes())
    code = main(
        ["--plan", str(inside), "--to", str(bench.root), "--db", str(bench.db),
         "--limit", "9"], adapters={"fake": lambda: bench.adapter},
    )
    assert code == 2
    assert "inside the readings root" in capsys.readouterr().err


def test_two_runners_cannot_share_a_root(
    bench: Bench, capsys: pytest.CaptureFixture[str]
) -> None:
    bench.write_plan(bench.recipe())
    handle = os.open(bench.root, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX)
        assert bench.run() == 2
    finally:
        os.close(handle)
    assert "another runner" in capsys.readouterr().err


def test_an_interrupt_stops_the_runs_and_still_reports(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    bench.adapter.modes = ["timeout"]
    bench.write_plan(bench.recipe(), repeats=4)
    real_wait = runner.wait_for

    def interrupted(*args: object) -> None:
        deadline = time.monotonic() + 20
        while bench.adapter.launches < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        monkeypatch.setattr(runner, "wait_for", real_wait)
        raise KeyboardInterrupt

    monkeypatch.setattr(runner, "wait_for", interrupted)
    started = time.monotonic()
    assert bench.run() == 130
    assert time.monotonic() - started < 30
    assert bench.adapter.launches == 2
    assert sorted(str(r["error"]) for r in bench.records()) == [
        "interrupted"] * 2 + ["not_started"] * 2
    assert validate(bench.root) == []
