"""``make nuke-db`` entry point — back up then delete the live database.

Refuses unless ``--confirm 1`` is passed.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from api.db.backup import BackupError, backup_now
from api.settings import get_settings
from scripts.restore_backup import api_is_up


def nuke_database(
    db_path: Path, confirm: str, *, health_port: int | None = None
) -> int:
    if confirm != "1":
        print("refusing to delete the database without CONFIRM=1")
        return 1
    port = health_port if health_port is not None else get_settings().bind_port
    if api_is_up(port):
        print(
            f"refusing to delete the database: API appears to be running on "
            f"127.0.0.1:{port}/api/v1/health; stop it before nuking."
        )
        return 1
    db_path = Path(db_path)
    if not db_path.exists():
        print(f"no database at {db_path}")
        return 0
    try:
        backup_path = backup_now(db_path, "manual")
    except BackupError as exc:
        print(f"refusing to delete {db_path}: backup failed: {exc}")
        print(
            "restore a backup with `make restore FILE=<backup>`, or remove the "
            "unreadable file by hand."
        )
        return 1
    print(f"backed up to {backup_path}")
    for suffix in ("", "-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    print(f"deleted {db_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirm", default="")
    args = parser.parse_args(argv)
    settings = get_settings()
    return nuke_database(settings.database_path_absolute, str(args.confirm))


if __name__ == "__main__":
    raise SystemExit(main())
