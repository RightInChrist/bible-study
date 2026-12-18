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

import os
import secrets
import shutil
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import httpx

from api.db import backup as backup_module
from api.settings import get_settings


@dataclass(frozen=True)
class RestoreResult:
    restored_from: Path
    pre_restore_path: Path | None
    fell_back_to_pre_restore: bool
    quarantined_path: Path | None = None


class RestoreError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def api_is_up(port: int) -> bool:
    url = f"http://127.0.0.1:{port}/api/v1/health"
    try:
        httpx.get(url, timeout=1.0, trust_env=False)
        return True
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return False
    except httpx.RequestError:
        return True


def _api_is_up(port: int) -> bool:
    return api_is_up(port)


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


def _fsync_file(path: Path) -> None:
    fd = os.open(str(path), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _atomic_copy(source: Path, destination: Path) -> None:
    temp = Path(f"{destination}.restore-tmp")
    try:
        shutil.copyfile(source, temp)
        _fsync_file(temp)
        os.replace(temp, destination)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


def _save_sidecar(source: Path) -> Path:
    for _ in range(100):
        saved = source.parent / (
            f".{source.name}.restore-save-{secrets.token_hex(3)}"
        )
        if saved.exists():
            continue
        shutil.copyfile(source, saved)
        return saved
    raise OSError(f"could not allocate a temp path for {source}")


def _quarantine_live_files(
    db_path: Path, saved_sidecars: list[tuple[str, Path]]
) -> Path:
    directory = backup_module.backups_dir(db_path)
    directory.mkdir(parents=True, exist_ok=True)
    stem = db_path.stem
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    destination: Path | None = None
    for _ in range(100):
        suffix = secrets.token_hex(3)
        candidate = directory / f"{stem}-{timestamp}-pre-restore-{suffix}.db"
        if not candidate.exists():
            destination = candidate
            break
    if destination is None:
        raise OSError("could not allocate a collision-free quarantine filename")
    db_path.replace(destination)
    for sidecar_suffix, saved in saved_sidecars:
        Path(f"{db_path}{sidecar_suffix}").unlink(missing_ok=True)
        saved.replace(Path(f"{destination}{sidecar_suffix}.corrupt"))
    for sidecar_suffix in ("-wal", "-shm"):
        sidecar = Path(f"{db_path}{sidecar_suffix}")
        if sidecar.exists():
            sidecar.replace(Path(f"{destination}{sidecar_suffix}.corrupt"))
    return destination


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
    quarantined_path: Path | None = None
    if db_path.is_file():
        saved_sidecars: list[tuple[str, Path]] = []
        try:
            for sidecar_suffix in ("-wal", "-shm"):
                sidecar = Path(f"{db_path}{sidecar_suffix}")
                if sidecar.exists():
                    saved_sidecars.append(
                        (sidecar_suffix, _save_sidecar(sidecar))
                    )
            try:
                pre_restore_path = backup_module.backup_now(
                    db_path, "pre-restore"
                )
            except Exception as exc:
                try:
                    quarantined_path = _quarantine_live_files(
                        db_path, saved_sidecars
                    )
                except OSError as move_exc:
                    raise RestoreError(
                        "pre_restore_failed",
                        f"could not write pre-restore backup ({exc}) and could "
                        f"not move damaged live files aside ({move_exc})",
                    ) from move_exc
                print(
                    f"pre-restore backup failed ({exc}); moved damaged live "
                    f"files to {quarantined_path} and continuing with restore"
                )
        finally:
            for _, saved in saved_sidecars:
                saved.unlink(missing_ok=True)

    db_path.parent.mkdir(parents=True, exist_ok=True)
    _remove_wal_and_shm(db_path)
    _atomic_copy(backup_file, db_path)

    if _integrity_check(db_path):
        return RestoreResult(
            restored_from=backup_file,
            pre_restore_path=pre_restore_path,
            fell_back_to_pre_restore=False,
            quarantined_path=quarantined_path,
        )

    if pre_restore_path is None:
        message = (
            "restored backup failed PRAGMA integrity_check and no pre-restore "
            "backup exists"
        )
        if quarantined_path is not None:
            message += (
                f"; the original live database was set aside at {quarantined_path}"
            )
        raise RestoreError("integrity_check_failed", message)

    _remove_wal_and_shm(db_path)
    _atomic_copy(pre_restore_path, db_path)
    if not _integrity_check(db_path):
        raise RestoreError(
            "pre_restore_integrity_failed",
            "pre-restore backup failed PRAGMA integrity_check",
        )
    return RestoreResult(
        restored_from=pre_restore_path,
        pre_restore_path=pre_restore_path,
        fell_back_to_pre_restore=True,
        quarantined_path=quarantined_path,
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
