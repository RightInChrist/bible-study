"""Periodic backup task run from the FastAPI lifespan.

The task wakes every ``BACKUP_INTERVAL_SECONDS``, skips when neither the
DB nor its WAL changed since the last successful backup, runs the backup
off the event loop, prunes according to retention, and logs failures so
they retry at the next interval. Cancellation at shutdown is clean.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from api.db import backup as backup_module
from api.db import backup_retention as retention_module
from api.logging import get_logger


_logger = get_logger("bible_study.backup")


def _db_signature(db_path: Path) -> tuple[int, int | None] | None:
    try:
        db_mtime = db_path.stat().st_mtime_ns
    except FileNotFoundError:
        return None
    wal_path = Path(f"{db_path}-wal")
    try:
        wal_mtime: int | None = wal_path.stat().st_mtime_ns
    except FileNotFoundError:
        wal_mtime = None
    return (db_mtime, wal_mtime)


def _take_periodic_backup(
    db_path: Path,
    *,
    retention_count: int,
    hard_cap: int,
    pre_reimport_keep: int,
) -> Path:
    path = backup_module.backup_now(db_path, "periodic")
    retention_module.prune_backups(
        db_path,
        retention_count=retention_count,
        hard_cap=hard_cap,
        pre_reimport_keep=pre_reimport_keep,
    )
    _logger.info("backup.completed", extra={"path": str(path), "reason": "periodic"})
    return path


async def periodic_backup_loop(
    db_path: Path,
    *,
    interval_seconds: float,
    retention_count: int,
    hard_cap: int,
    pre_reimport_keep: int,
) -> None:
    last_signature: tuple[int, int | None] | None = None
    while True:
        try:
            signature = _db_signature(db_path)
            if signature is not None and signature != last_signature:
                await asyncio.to_thread(
                    _take_periodic_backup,
                    db_path,
                    retention_count=retention_count,
                    hard_cap=hard_cap,
                    pre_reimport_keep=pre_reimport_keep,
                )
                last_signature = signature
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            _logger.error(
                "backup.failed",
                extra={"reason": "periodic", "error": str(exc)},
            )
        await asyncio.sleep(interval_seconds)
