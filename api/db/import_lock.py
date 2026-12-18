"""Inter-process import lock (plan §4D-iv step 1).

An ``fcntl.flock`` on ``<db_path>.import.lock``, taken non-blocking so the
API and ``make import`` exclude each other. The lock file is never deleted:
unlinking a lock file while another process holds or waits on it allows a
second inode to be created and both processes to hold "the lock".
"""
from __future__ import annotations

import fcntl
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from api.errors import DomainError


class ImportInProgressError(DomainError):
    status_code = 409
    code = "import_in_progress"

    def __init__(self) -> None:
        super().__init__("An import is already running.")


def import_lock_path(db_path: Path) -> Path:
    return Path(f"{Path(db_path)}.import.lock")


@contextmanager
def acquire_import_lock(db_path: Path) -> Iterator[None]:
    """Hold the import lock for the duration of the block.

    Raises :class:`ImportInProgressError` when another process or request
    already holds it. The lock file stays on disk after release.
    """
    path = import_lock_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ImportInProgressError() from exc
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


@contextmanager
def acquire_run_creation_lock(db_path: Path) -> Iterator[None]:
    """Hold a shared, non-blocking flock around run creation.

    Several run creations can hold LOCK_SH at once, but never together with
    an import (which takes LOCK_EX). Raises ImportInProgressError if an
    import holds the exclusive lock.
    """
    path = import_lock_path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ImportInProgressError() from exc
        try:
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def import_lock_is_held(db_path: Path) -> bool:
    """Probe the import lock without leaving it held; creates no lock file."""
    path = import_lock_path(db_path)
    if not path.exists():
        return False
    fd = os.open(str(path), os.O_RDWR)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


__all__ = [
    "ImportInProgressError",
    "acquire_import_lock",
    "acquire_run_creation_lock",
    "import_lock_is_held",
    "import_lock_path",
]
