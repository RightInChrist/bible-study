from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from api.db import backup as backup_module
from api.db.backup import backup_now


def _create_db(path: Path, rows: int) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, value TEXT)")
        conn.executemany(
            "INSERT INTO items (id, value) VALUES (?, ?)",
            [(i, f"v{i}") for i in range(1, rows + 1)],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _count_items(path: Path) -> int:
    conn = sqlite3.connect(str(path))
    try:
        return int(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0])
    finally:
        conn.close()


def _integrity(path: Path) -> str:
    conn = sqlite3.connect(str(path))
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return str(row[0])
    finally:
        conn.close()


def test_backup_file_opens_passes_integrity_and_matches_row_counts(
    tmp_path: Path,
) -> None:
    db = _create_db(tmp_path / "bible_study.db", 7)
    result = backup_now(db, "manual")

    assert result.exists()
    assert _integrity(result) == "ok"
    assert _count_items(result) == 7


def test_backup_directory_is_derived_from_db_path(tmp_path: Path) -> None:
    db = _create_db(tmp_path / "nested" / "place" / "custom.db", 1)
    result = backup_now(db, "manual")

    assert result.parent == tmp_path / "nested" / "place" / "backups"
    assert result.name.startswith("custom-")
    assert "-manual-" in result.name


def test_two_backups_in_the_same_second_both_succeed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixed = datetime(2026, 9, 23, 12, 34, 56, tzinfo=UTC)
    monkeypatch.setattr(backup_module, "_utc_now", lambda: fixed)
    db = _create_db(tmp_path / "bible_study.db", 2)

    first = backup_now(db, "manual")
    second = backup_now(db, "manual")

    assert first.exists()
    assert second.exists()
    assert first != second
    assert first.name.startswith("bible_study-20260923T123456Z-manual-")
    assert second.name.startswith("bible_study-20260923T123456Z-manual-")


def test_failed_integrity_check_deletes_backup_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _create_db(tmp_path / "bible_study.db", 1)
    monkeypatch.setattr(backup_module, "_integrity_check", lambda _path: False)

    with pytest.raises(backup_module.BackupError):
        backup_now(db, "periodic")

    backups_dir = db.parent / "backups"
    assert list(backups_dir.glob("*.db")) == []


def test_pre_restore_reason_is_allowed_in_filename(tmp_path: Path) -> None:
    db = _create_db(tmp_path / "bible_study.db", 1)
    result = backup_now(db, "pre-restore")
    assert "-pre-restore-" in result.name
    assert result.exists()
