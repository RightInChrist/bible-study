"""Retention pruning for backup files.

Periodic backups are capped at ``BACKUP_RETENTION_COUNT`` newest files plus
the newest file per day for the last 14 days, with ``BACKUP_HARD_CAP``
winning over both. ``pre-reimport`` backups keep the newest
``BACKUP_PRE_REIMPORT_KEEP``. ``manual`` and ``pre-restore`` backups are
never pruned automatically.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.db.backup import backups_dir
from api.settings import get_settings


_DAILY_RETENTION_DAYS = 14


@dataclass(frozen=True)
class BackupFile:
    path: Path
    timestamp: datetime
    reason: str


def _pattern(db_path: Path) -> re.Pattern[str]:
    stem = re.escape(Path(db_path).stem)
    return re.compile(
        rf"^{stem}-(\d{{8}}T\d{{6}}Z)-([a-z]+(?:-[a-z]+)*)-([0-9a-f]{{6}})\.db$"
    )


def parse_backup_file(db_path: Path, path: Path) -> BackupFile | None:
    match = _pattern(db_path).match(path.name)
    if match is None:
        return None
    try:
        timestamp = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(
            tzinfo=UTC
        )
    except ValueError:
        return None
    return BackupFile(path=path, timestamp=timestamp, reason=match.group(2))


def list_backups(db_path: Path) -> list[BackupFile]:
    directory = backups_dir(db_path)
    if not directory.is_dir():
        return []
    parsed: list[BackupFile] = []
    for path in directory.glob("*.db"):
        item = parse_backup_file(db_path, path)
        if item is not None:
            parsed.append(item)
    parsed.sort(key=lambda item: (item.timestamp, item.path.name), reverse=True)
    return parsed


def prune_backups(
    db_path: Path,
    *,
    retention_count: int | None = None,
    hard_cap: int | None = None,
    pre_reimport_keep: int | None = None,
    now: datetime | None = None,
) -> list[Path]:
    """Delete backups that fall outside the retention policy.

    Returns the paths that were deleted.
    """
    settings = get_settings()
    if retention_count is None:
        retention_count = settings.backup_retention_count
    if hard_cap is None:
        hard_cap = settings.backup_hard_cap
    if pre_reimport_keep is None:
        pre_reimport_keep = settings.backup_pre_reimport_keep
    current = now if now is not None else datetime.now(UTC)

    backups = list_backups(db_path)
    periodic = [item for item in backups if item.reason == "periodic"]

    keep: dict[Path, BackupFile] = {}
    for item in periodic[: max(retention_count, 0)]:
        keep[item.path] = item

    cutoff = current - timedelta(days=_DAILY_RETENTION_DAYS)
    seen_days: set[object] = set()
    for item in periodic:
        if item.timestamp < cutoff:
            continue
        day = item.timestamp.date()
        if day in seen_days:
            continue
        seen_days.add(day)
        keep[item.path] = item

    cap = max(hard_cap, 0)
    if len(keep) > cap:
        newest = sorted(
            keep.values(),
            key=lambda item: (item.timestamp, item.path.name),
            reverse=True,
        )[:cap]
        keep = {item.path: item for item in newest}

    to_delete: list[Path] = [
        item.path for item in periodic if item.path not in keep
    ]

    pre_reimport = [item for item in backups if item.reason == "pre-reimport"]
    for item in pre_reimport[max(pre_reimport_keep, 0) :]:
        to_delete.append(item.path)

    deleted: list[Path] = []
    for path in to_delete:
        try:
            path.unlink()
            deleted.append(path)
        except FileNotFoundError:
            continue
    return deleted
