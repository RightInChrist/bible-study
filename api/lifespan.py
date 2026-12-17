"""FastAPI lifespan hooks.

Startup background work lives here so more startup steps can be added
before the yield without touching the application factory. Shutdown
cancels the periodic backup task cleanly.
"""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI

from api.db.backup_task import periodic_backup_loop
from api.logging import get_logger
from api.runs.recovery import recover_interrupted_runs
from api.settings import get_settings


_logger = get_logger("bible_study.lifespan")


@contextlib.asynccontextmanager
async def app_lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    try:
        recover_interrupted_runs(settings.database_path_absolute)
    except Exception as exc:  # noqa: BLE001 - startup must continue
        _logger.error(
            "recovery.failed",
            extra={"error": str(exc)},
            exc_info=True,
        )
    backup_task = asyncio.create_task(
        periodic_backup_loop(
            settings.database_path_absolute,
            interval_seconds=float(settings.backup_interval_seconds),
            retention_count=settings.backup_retention_count,
            hard_cap=settings.backup_hard_cap,
            pre_reimport_keep=settings.backup_pre_reimport_keep,
        ),
        name="periodic-backup",
    )
    app.state.backup_task = backup_task
    try:
        yield
    finally:
        backup_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await backup_task
