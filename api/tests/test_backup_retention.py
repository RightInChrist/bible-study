from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.db.backup_retention import prune_backups


def _make_backup_files(
    db_path: Path, reason: str, count: int, *, end: datetime, step_minutes: int = 1
) -> list[Path]:
    backups_dir = db_path.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []
    for index in range(count):
        stamp = end - timedelta(minutes=step_minutes * (count - 1 - index))
        name = (
            f"{db_path.stem}-{stamp.strftime('%Y%m%dT%H%M%SZ')}-"
            f"{reason}-{index:06x}.db"
        )
        path = backups_dir / name
        path.write_bytes(b"placeholder")
        paths.append(path)
    return paths


def test_retention_never_exceeds_hard_cap_for_periodic_files(tmp_path: Path) -> None:
    db = tmp_path / "bible_study.db"
    now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=UTC)
    files = _make_backup_files(db, "periodic", 40, end=now, step_minutes=1)

    prune_backups(
        db,
        retention_count=24,
        hard_cap=32,
        pre_reimport_keep=20,
        now=now,
    )

    remaining = sorted((db.parent / "backups").glob("*.db"))
    assert len(remaining) <= 32
    assert len(remaining) == 24
    assert files[0] not in remaining
    assert files[-1] in remaining

    capped = prune_backups(
        db,
        retention_count=24,
        hard_cap=10,
        pre_reimport_keep=20,
        now=now,
    )
    remaining_after_cap = sorted((db.parent / "backups").glob("*.db"))
    assert len(remaining_after_cap) == 10
    assert len(capped) == 14
    assert files[-1] in remaining_after_cap


def test_retention_keeps_newest_count_plus_newest_per_day_for_14_days(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bible_study.db"
    now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=UTC)
    backups_dir = db.parent / "backups"
    backups_dir.mkdir(parents=True, exist_ok=True)

    created: list[tuple[Path, datetime]] = []
    for day_offset in range(20):
        day = now - timedelta(days=day_offset)
        for hour in (1, 5, 9):
            stamp = day.replace(hour=hour, minute=0, second=0, microsecond=0)
            name = (
                f"bible_study-{stamp.strftime('%Y%m%dT%H%M%SZ')}-"
                f"periodic-{day_offset:02x}{hour:02x}00.db"
            )
            path = backups_dir / name
            path.write_bytes(b"placeholder")
            created.append((path, stamp))

    prune_backups(
        db,
        retention_count=2,
        hard_cap=32,
        pre_reimport_keep=20,
        now=now,
    )

    remaining_names = {p.name for p in backups_dir.glob("*.db")}

    by_day: dict[str, list[tuple[Path, datetime]]] = {}
    for path, stamp in created:
        by_day.setdefault(stamp.date().isoformat(), []).append((path, stamp))

    all_sorted = sorted(created, key=lambda item: item[1], reverse=True)
    expected = {p.name for p, _ in all_sorted[:2]}
    cutoff = now - timedelta(days=14)
    for _, items in by_day.items():
        newest = max(items, key=lambda item: item[1])
        if newest[1] >= cutoff:
            expected.add(newest[0].name)

    assert remaining_names == expected
    assert len(remaining_names) <= 32


def test_retention_keeps_newest_pre_reimport_files_only(tmp_path: Path) -> None:
    db = tmp_path / "bible_study.db"
    now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=UTC)
    files = _make_backup_files(db, "pre-reimport", 30, end=now, step_minutes=5)

    prune_backups(
        db,
        retention_count=24,
        hard_cap=32,
        pre_reimport_keep=20,
        now=now,
    )

    remaining = set((db.parent / "backups").glob("*.db"))
    assert len(remaining) == 20
    assert remaining == set(files[-20:])
    assert files[0] not in remaining


def test_retention_never_prunes_manual_or_pre_restore(tmp_path: Path) -> None:
    db = tmp_path / "bible_study.db"
    now = datetime(2026, 9, 23, 12, 0, 0, tzinfo=UTC)
    manuals = _make_backup_files(db, "manual", 45, end=now, step_minutes=1)
    pre_restores = _make_backup_files(db, "pre-restore", 10, end=now, step_minutes=1)
    _make_backup_files(db, "periodic", 50, end=now, step_minutes=1)

    prune_backups(
        db,
        retention_count=2,
        hard_cap=4,
        pre_reimport_keep=5,
        now=now,
    )

    remaining = set((db.parent / "backups").glob("*.db"))
    for path in manuals:
        assert path in remaining
    for path in pre_restores:
        assert path in remaining
    periodic = [p for p in remaining if "-periodic-" in p.name]
    assert len(periodic) <= 4
