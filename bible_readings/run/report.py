"""The report each invocation leaves beside its plan file."""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from bible_readings.ids import new_reading_id
from bible_readings.run.plan import RunKey
from bible_readings.schema import ModelSource

Outcome = Literal["finished", "failed", "already_finished", "not_started"]


class RunRecord(BaseModel):
    """What happened to one sentence x recipe x repeat."""

    model_config = ConfigDict(extra="forbid")

    sentence_id: str
    recipe_id: str
    repeat: int
    outcome: Outcome
    reading_id: str | None = None
    error: str | None = None
    detail: str | None = None
    attempts: int = 0
    duration_ms: int = 0
    flags: list[str] = Field(default_factory=list)
    model_requested: str
    model_reported: str | None = None
    model_reported_by: ModelSource | None = None
    extra_files: list[str] = Field(default_factory=list)
    refused_requests: list[str] = Field(default_factory=list)

    @property
    def key(self) -> RunKey:
        return RunKey(self.sentence_id, self.recipe_id, self.repeat)


class HarnessRecord(BaseModel):
    """Which program ran, so a changed binary shows up later."""

    model_config = ConfigDict(extra="forbid")

    version: str
    sha256: str


class Report(BaseModel):
    model_config = ConfigDict(extra="forbid")

    started_at: str
    ended_at: str | None = None
    concurrency: int
    harnesses: dict[str, HarnessRecord]
    runs: list[RunRecord]


class ReportFile:
    """Rewritten whole after every run, so a killed runner loses nothing."""

    def __init__(self, plan_path: Path, report: Report) -> None:
        self.path = plan_path.with_name(
            f"{plan_path.stem}.report.{new_reading_id()}.json"
        )
        self.report = report
        self._index = {
            record.key: number for number, record in enumerate(report.runs)
        }
        self._lock = threading.Lock()
        self._write()

    def update(self, record: RunRecord) -> None:
        with self._lock:
            self.report.runs[self._index[record.key]] = record
            self._write()

    def finish(self, ended_at: str) -> None:
        with self._lock:
            self.report.ended_at = ended_at
            self._write()

    def _write(self) -> None:
        partial = self.path.with_suffix(".partial")
        partial.write_text(
            self.report.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        os.replace(partial, self.path)


def claimed_readings(plan_path: Path) -> dict[RunKey, str]:
    """Which reading each run made, by this plan's earlier reports."""
    claims: dict[RunKey, str] = {}
    prefix = f"{plan_path.stem}.report."
    for path in sorted(plan_path.parent.iterdir()):
        if not (path.name.startswith(prefix) and path.name.endswith(".json")):
            continue
        try:
            report = Report.model_validate_json(path.read_bytes())
        except (OSError, ValidationError):
            continue  # The readings themselves still count; see resume.py.
        for record in report.runs:
            if record.reading_id is not None:
                claims[record.key] = record.reading_id
    return claims
