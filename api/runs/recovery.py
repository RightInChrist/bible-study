"""Startup recovery for generation runs cut off by a restart (slice C15).

A run left ``pending`` or ``running`` when the process stopped can never
finish: its in-process dispatcher is gone. Marking it and its unfinished
items ``interrupted`` unblocks the UI and slice D's reimport precondition.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from api.db.connection import open_connection
from api.logging import get_logger


_logger = get_logger("bible_study.recovery")


@dataclass(frozen=True)
class RecoveryCounts:
    runs: int
    items: int


def _now_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def recover_interrupted_runs(db_path: Path | None = None) -> RecoveryCounts:
    """Mark stale active runs and items ``interrupted`` in one transaction.

    A no-op leaves the database untouched and writes nothing.
    """
    conn = open_connection(db_path)
    try:
        runs_to_mark = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM generation_runs WHERE status IN ('pending', 'running')"
            ).fetchone()["n"]
        )
        items_to_mark = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM generation_run_items "
                "WHERE status IN ('pending', 'running')"
            ).fetchone()["n"]
        )
        if runs_to_mark == 0 and items_to_mark == 0:
            return RecoveryCounts(runs=0, items=0)

        completed_at = _now_iso()
        conn.execute("BEGIN IMMEDIATE")
        try:
            runs_updated = conn.execute(
                """
                UPDATE generation_runs
                SET status='interrupted', completed_at=?
                WHERE status IN ('pending', 'running')
                """,
                (completed_at,),
            ).rowcount
            items_updated = conn.execute(
                """
                UPDATE generation_run_items
                SET status='interrupted', candidate_id=NULL, error_code=NULL,
                    completed_at=?
                WHERE status IN ('pending', 'running')
                """,
                (completed_at,),
            ).rowcount
            conn.execute("COMMIT")
        except sqlite3.Error:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    counts = RecoveryCounts(runs=int(runs_updated), items=int(items_updated))
    _logger.info(
        "recovery.completed",
        extra={"runs": counts.runs, "items": counts.items},
    )
    return counts


__all__ = ["RecoveryCounts", "recover_interrupted_runs"]
