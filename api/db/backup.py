"""Database backups via SQLite ``VACUUM INTO``.

A backup is a standalone, transactionally consistent copy of the live
database, written into ``<db_path.parent>/backups/`` so test and eval
databases never share a directory or retention with the real database.
"""
from __future__ import annotations

import os
import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from api.db.connection import open_connection


BackupReason = Literal["periodic", "pre-reimport", "manual", "pre-restore"]

_BACKUP_REASONS: frozenset[str] = frozenset(
    {"periodic", "pre-reimport", "manual", "pre-restore"}
)

_MAX_NAME_ATTEMPTS = 100


class BackupError(RuntimeError):
    """Raised when a backup cannot be written or fails verification."""


def backups_dir(db_path: Path) -> Path:
    return Path(db_path).parent / "backups"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _integrity_check(path: Path) -> bool:
    try:
        conn = sqlite3.connect(str(path), timeout=5.0)
    except sqlite3.Error:
        return False
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        return len(rows) == 1 and rows[0][0] == "ok"
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _fsync_file(path: Path) -> None:
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _choose_destination(db_path: Path, reason: str, timestamp: str) -> Path:
    directory = backups_dir(db_path)
    directory.mkdir(parents=True, exist_ok=True)
    stem = Path(db_path).stem
    for _ in range(_MAX_NAME_ATTEMPTS):
        suffix = secrets.token_hex(3)
        candidate = directory / f"{stem}-{timestamp}-{reason}-{suffix}.db"
        if not candidate.exists():
            return candidate
    raise BackupError("could not allocate a collision-free backup filename")


def backup_now(db_path: Path, reason: BackupReason) -> Path:
    """Write a consistent backup of ``db_path`` into its backups directory.

    Names the file ``<db stem>-<UTC timestamp>-<reason>-<6 hex>.db`` so two
    backups in the same second never collide. Runs ``VACUUM INTO``, fsyncs
    the file, verifies it with ``PRAGMA integrity_check`` and deletes the
    file if verification fails.
    """
    if reason not in _BACKUP_REASONS:
        raise ValueError(f"unknown backup reason: {reason!r}")

    normalized_db = Path(db_path)
    if not normalized_db.is_file():
        raise BackupError(f"database does not exist: {normalized_db}")

    timestamp = _utc_now().strftime("%Y%m%dT%H%M%SZ")
    destination = _choose_destination(normalized_db, reason, timestamp)

    try:
        conn = sqlite3.connect(
            str(normalized_db),
            isolation_level=None,
            timeout=10.0,
        )
        try:
            conn.execute("VACUUM INTO ?", (str(destination),))
        finally:
            conn.close()
        _fsync_file(destination)
        if not _integrity_check(destination):
            raise BackupError(
                f"backup failed PRAGMA integrity_check: {destination.name}"
            )
    except Exception as exc:
        if destination.exists():
            try:
                destination.unlink()
            except OSError:
                pass
        if isinstance(exc, BackupError):
            raise
        raise BackupError(f"backup failed: {exc}") from exc

    return destination


def has_dependent_work(conn: sqlite3.Connection) -> bool:
    """True when the DB holds work that cannot be rebuilt from fixtures.

    Dependent work is: candidates, a ranking, tie-breaks, hidden combos,
    hidden recipes, per-sentence generation run items, or non-``CHAPTER_BUNDLE``
    snapshots.
    """
    queries: tuple[str, ...] = (
        "SELECT 1 FROM claude_candidates LIMIT 1",
        "SELECT 1 FROM rankings LIMIT 1",
        "SELECT 1 FROM tie_break_decisions LIMIT 1",
        "SELECT 1 FROM hidden_combos LIMIT 1",
        "SELECT 1 FROM hidden_recipes LIMIT 1",
        "SELECT 1 FROM generation_run_items WHERE sentence_id IS NOT NULL LIMIT 1",
        "SELECT 1 FROM source_snapshots WHERE source_set_id != 'CHAPTER_BUNDLE' LIMIT 1",
    )
    for query in queries:
        if conn.execute(query).fetchone() is not None:
            return True
    return False


def database_has_dependent_work(db_path: Path) -> bool:
    conn = open_connection(Path(db_path))
    try:
        return has_dependent_work(conn)
    finally:
        conn.close()
