from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.db import backup as backup_module
from api.db import backup_task


def _create_db(path: Path) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, value TEXT)")
        conn.execute("INSERT INTO items (id, value) VALUES (1, 'one')")
        conn.commit()
    finally:
        conn.close()


async def _wait_for(predicate: Callable[[], bool], timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition did not become true before timeout")


def _backup_files(db: Path) -> list[Path]:
    backups_dir = db.parent / "backups"
    if not backups_dir.exists():
        return []
    return sorted(backups_dir.glob("*.db"))


async def test_periodic_loop_skips_unchanged_db_and_wal(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bible_study.db"
    _create_db(db)

    task = asyncio.create_task(
        backup_task.periodic_backup_loop(
            db,
            interval_seconds=0.03,
            retention_count=24,
            hard_cap=32,
            pre_reimport_keep=20,
        )
    )
    try:
        await _wait_for(lambda: len(_backup_files(db)) == 1)
        await asyncio.sleep(0.15)
        assert len(_backup_files(db)) == 1

        conn = sqlite3.connect(str(db))
        try:
            conn.execute("INSERT INTO items (id, value) VALUES (2, 'two')")
            conn.commit()
        finally:
            conn.close()

        await _wait_for(lambda: len(_backup_files(db)) >= 2)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def test_periodic_loop_logs_failure_and_retries_next_interval(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    db = tmp_path / "bible_study.db"
    _create_db(db)
    attempts: list[int] = []
    real_backup = backup_module.backup_now

    def flaky_backup(db_path: Path, reason: str) -> Path:
        attempts.append(len(attempts) + 1)
        if len(attempts) == 1:
            raise backup_module.BackupError("simulated disk full")
        return real_backup(db_path, reason)

    monkeypatch.setattr(backup_module, "backup_now", flaky_backup)
    caplog.set_level(logging.ERROR)

    task = asyncio.create_task(
        backup_task.periodic_backup_loop(
            db,
            interval_seconds=0.02,
            retention_count=24,
            hard_cap=32,
            pre_reimport_keep=20,
        )
    )
    try:
        await _wait_for(lambda: len(attempts) >= 2)
        await _wait_for(lambda: len(_backup_files(db)) == 1)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    assert len(attempts) == 2
    failed_records = [
        record for record in caplog.records if record.getMessage() == "backup.failed"
    ]
    assert failed_records, "periodic backup failure must be logged"


async def test_periodic_loop_does_not_block_event_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "bible_study.db"
    _create_db(db)
    started = False

    def slow_backup(db_path: Path, reason: str) -> Path:
        nonlocal started
        started = True
        time.sleep(0.2)
        return tmp_path / "backups" / "slow.db"

    monkeypatch.setattr(backup_module, "backup_now", slow_backup)

    async def ticker_loop(stop: asyncio.Event, counter: list[int]) -> None:
        while not stop.is_set():
            counter[0] += 1
            await asyncio.sleep(0.01)

    stop = asyncio.Event()
    counter = [0]
    ticker = asyncio.create_task(ticker_loop(stop, counter))
    task = asyncio.create_task(
        backup_task.periodic_backup_loop(
            db,
            interval_seconds=60.0,
            retention_count=24,
            hard_cap=32,
            pre_reimport_keep=20,
        )
    )
    try:
        await _wait_for(lambda: started)
        await _wait_for(lambda: counter[0] >= 5, timeout=1.0)
    finally:
        stop.set()
        await ticker
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


async def test_periodic_loop_cancels_cleanly(tmp_path: Path) -> None:
    db = tmp_path / "bible_study.db"
    _create_db(db)
    task = asyncio.create_task(
        backup_task.periodic_backup_loop(
            db,
            interval_seconds=3600.0,
            retention_count=24,
            hard_cap=32,
            pre_reimport_keep=20,
        )
    )
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert task.cancelled()


def test_lifespan_runs_periodic_backup_and_cancels_at_shutdown(
    tmp_path: Path,
    configured_settings: None,
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _create_db(db_path)
    fake_settings = SimpleNamespace(
        database_path_absolute=db_path,
        backup_interval_seconds=0.05,
        backup_retention_count=24,
        backup_hard_cap=32,
        backup_pre_reimport_keep=20,
    )
    from api import lifespan as lifespan_module

    monkeypatch.setattr(lifespan_module, "get_settings", lambda: fake_settings)
    from api.main import create_app

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        assert test_client.get("/api/v1/health").status_code == 200
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and not _backup_files(db_path):
            time.sleep(0.01)
        assert _backup_files(db_path), "lifespan must start the periodic backup task"


async def test_periodic_loop_restart_skips_unchanged_db(tmp_path: Path) -> None:
    db = tmp_path / "bible_study.db"
    _create_db(db)

    async def run_once(interval: float) -> None:
        task = asyncio.create_task(
            backup_task.periodic_backup_loop(
                db,
                interval_seconds=interval,
                retention_count=24,
                hard_cap=32,
                pre_reimport_keep=20,
            )
        )
        try:
            await asyncio.sleep(interval * 5)
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    await run_once(0.02)
    assert len(_backup_files(db)) == 1

    await run_once(0.02)
    assert len(_backup_files(db)) == 1
