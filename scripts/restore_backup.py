"""Restore a database backup with the safe hot-WAL order.

Order (PLAN §4C):
  1. refuse while the API is up (health check on 127.0.0.1:$BIND_PORT);
  2. write a ``pre-restore`` backup from the live DB via ``VACUUM INTO``;
  3. delete the live ``-wal`` and ``-shm`` files;
  4. copy the requested backup over the live DB;
  5. run ``PRAGMA integrity_check``; if it fails, repeat steps 3-4 with
     the ``pre-restore`` file.
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from api.db import backup as backup_module
from api.settings import get_settings


@dataclass(frozen=True)
class RestoreResult:
    restored_from: Path
    pre_restore_path: Path | None
    fell_back_to_pre_restore: bool


class RestoreError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _api_is_up(port: int) -> bool:
    url = f"http://127.0.0.1:{port}/api/v1/health"
    try:
        httpx.get(url, timeout=1.0, trust_env=False)
        return True
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return False
    except httpx.RequestError:
        return True


def _integrity_check(db_path: Path) -> bool:
    if not db_path.is_file():
        return False
    try:
        conn = sqlite3.connect(str(db_path), timeout=5.0)
    except sqlite3.Error:
        return False
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        return len(rows) == 1 and rows[0][0] == "ok"
    except sqlite3.Error:
        return False
    finally:
        conn.close()


def _remove_wal_and_shm(db_path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)


def restore_backup(
    db_path: Path,
    backup_file: Path,
    *,
    health_port: int | None = None,
) -> RestoreResult:
    db_path = Path(db_path)
    backup_file = Path(backup_file)
    if not backup_file.is_file():
        raise RestoreError(
            "backup_not_found", f"backup file does not exist: {backup_file}"
        )

    port = health_port if health_port is not None else get_settings().bind_port
    if _api_is_up(port):
        raise RestoreError(
            "api_running",
            f"API appears to be running on 127.0.0.1:{port}/api/v1/health; "
            "stop it before restoring.",
        )

    pre_restore_path: Path | None = None
    if db_path.is_file():
        try:
            pre_restore_path = backup_module.backup_now(db_path, "pre-restore")
        except Exception as exc:
            raise RestoreError(
                "pre_restore_failed", f"could not write pre-restore backup: {exc}"
            ) from exc

    db_path.parent.mkdir(parents=True, exist_ok=True)
    _remove_wal_and_shm(db_path)
    shutil.copyfile(backup_file, db_path)

    if _integrity_check(db_path):
        return RestoreResult(
            restored_from=backup_file,
            pre_restore_path=pre_restore_path,
            fell_back_to_pre_restore=False,
        )

    if pre_restore_path is None:
        raise RestoreError(
            "integrity_check_failed",
            "restored backup failed PRAGMA integrity_check and no pre-restore backup exists",
        )

    _remove_wal_and_shm(db_path)
    shutil.copyfile(pre_restore_path, db_path)
    if not _integrity_check(db_path):
        raise RestoreError(
            "pre_restore_integrity_failed",
            "pre-restore backup failed PRAGMA integrity_check",
        )
    return RestoreResult(
        restored_from=pre_restore_path,
        pre_restore_path=pre_restore_path,
        fell_back_to_pre_restore=True,
    )


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m scripts.restore_backup <backup-file>", file=sys.stderr)
        return 1
    settings = get_settings()
    try:
        result = restore_backup(settings.database_path_absolute, Path(args[0]))
    except RestoreError as exc:
        print(f"restore failed ({exc.code}): {exc.message}", file=sys.stderr)
        return 1
    if result.fell_back_to_pre_restore:
        print(
            f"restored backup failed integrity_check; restored pre-restore backup "
            f"{result.pre_restore_path}"
        )
    else:
        print(
            f"restored {result.restored_from} to {settings.database_path_absolute}"
            + (
                f" (pre-restore backup at {result.pre_restore_path})"
                if result.pre_restore_path is not None
                else ""
            )
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
