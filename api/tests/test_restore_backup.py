from __future__ import annotations

import http.server
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from api.db.backup import backup_now
from scripts.restore_backup import RestoreError, restore_backup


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
        return str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        conn.close()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _hot_wal_db(db: Path, extra_rows: int) -> None:
    script = """
import os, sqlite3, sys
db = sys.argv[1]
extra = int(sys.argv[2])
conn = sqlite3.connect(db, isolation_level=None)
conn.execute("PRAGMA journal_mode = WAL")
conn.execute("PRAGMA wal_autocheckpoint = 0")
conn.execute("BEGIN")
for i in range(2, extra + 2):
    conn.execute("INSERT INTO items (id, value) VALUES (?, ?)", (i, "v"))
conn.execute("COMMIT")
os._exit(0)
"""
    subprocess.run(
        [sys.executable, "-c", script, str(db), str(extra_rows)],
        check=True,
        cwd=str(db.parent),
    )
    assert Path(f"{db}-wal").exists(), "simulation must leave a hot WAL"


def test_restore_with_hot_wal_restores_backup_rows_and_pre_restore_holds_live(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bible_study.db"
    _create_db(db, 1)
    backup_file = backup_now(db, "manual")

    _hot_wal_db(db, 1997)

    result = restore_backup(db, backup_file, health_port=_free_port())

    assert result.fell_back_to_pre_restore is False
    assert _integrity(db) == "ok"
    assert _count_items(db) == 1
    assert result.pre_restore_path is not None
    assert result.pre_restore_path.exists()
    assert _count_items(result.pre_restore_path) == 1998
    assert "-pre-restore-" in result.pre_restore_path.name


def test_restore_refuses_while_api_is_up(tmp_path: Path) -> None:
    db = _create_db(tmp_path / "bible_study.db", 3)
    backup_file = backup_now(db, "manual")
    conn = sqlite3.connect(str(db))
    try:
        conn.executemany(
            "INSERT INTO items (id, value) VALUES (?, ?)",
            [(4, "v4"), (5, "v5")],
        )
        conn.commit()
    finally:
        conn.close()

    class _Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"status":"ok"}')

        def log_message(self, format: str, *args: object) -> None:
            return

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = int(server.server_address[1])
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.raises(RestoreError) as exc_info:
            restore_backup(db, backup_file, health_port=port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert exc_info.value.code == "api_running"
    assert _count_items(db) == 5
    backups_dir = db.parent / "backups"
    pre_restores = [p for p in backups_dir.glob("*.db") if "-pre-restore-" in p.name]
    assert pre_restores == []


def test_restore_falls_back_to_pre_restore_when_backup_is_corrupt(
    tmp_path: Path,
) -> None:
    db = _create_db(tmp_path / "bible_study.db", 4)
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this is not a sqlite database")

    result = restore_backup(db, corrupt, health_port=_free_port())

    assert result.fell_back_to_pre_restore is True
    assert result.pre_restore_path is not None
    assert _count_items(db) == 4
    assert _integrity(db) == "ok"
    assert _count_items(result.pre_restore_path) == 4


def test_restore_quarantines_garbage_live_db_and_restores_backup(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    good_db = _create_db(tmp_path / "good.db", 4)
    backup_file = backup_now(good_db, "manual")

    db = tmp_path / "bible_study.db"
    garbage = b"this is definitely not a sqlite database"
    db.write_bytes(garbage)
    wal = Path(f"{db}-wal")
    shm = Path(f"{db}-shm")
    wal_bytes = b"stale wal garbage"
    shm_bytes = b"stale shm garbage"
    wal.write_bytes(wal_bytes)
    shm.write_bytes(shm_bytes)

    result = restore_backup(db, backup_file, health_port=_free_port())

    assert result.fell_back_to_pre_restore is False
    assert result.pre_restore_path is None
    assert result.quarantined_path is not None
    assert result.quarantined_path.is_file()
    assert result.quarantined_path.parent == db.parent / "backups"
    assert result.quarantined_path.name.startswith(
        "bible_study-"
    ) and result.quarantined_path.name.endswith(".db")
    assert "-pre-restore-" in result.quarantined_path.name
    assert result.quarantined_path.read_bytes() == garbage
    wal_corrupt = Path(f"{result.quarantined_path}-wal.corrupt")
    shm_corrupt = Path(f"{result.quarantined_path}-shm.corrupt")
    assert wal_corrupt.read_bytes() == wal_bytes
    assert shm_corrupt.read_bytes() == shm_bytes
    assert not wal.exists()
    assert not shm.exists()
    assert _integrity(db) == "ok"
    assert _count_items(db) == 4
    out = capsys.readouterr().out
    assert str(result.quarantined_path) in out


def test_restore_copy_is_atomic_so_a_mid_copy_crash_keeps_live_db(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _create_db(tmp_path / "bible_study.db", 4)
    original_bytes = db.read_bytes()
    backup_file = backup_now(db, "manual")

    def failing_copyfile(src: object, dst: object, *args: object, **kwargs: object) -> None:
        with open(str(dst), "wb") as handle:
            handle.write(b"partial copy")
        raise OSError("simulated crash mid-copy")

    monkeypatch.setattr(shutil, "copyfile", failing_copyfile)

    with pytest.raises(OSError, match="simulated crash mid-copy"):
        restore_backup(db, backup_file, health_port=_free_port())

    assert db.read_bytes() == original_bytes
    assert not Path(f"{db}.restore-tmp").exists()


def test_restore_names_quarantined_live_db_when_chosen_backup_fails_integrity(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bible_study.db"
    db.write_bytes(b"this is definitely not a sqlite database")
    corrupt = tmp_path / "corrupt.db"
    corrupt.write_bytes(b"this backup is also not a sqlite database")
    backups_dir = tmp_path / "backups"

    with pytest.raises(RestoreError) as exc_info:
        restore_backup(db, corrupt, health_port=_free_port())

    assert exc_info.value.code == "integrity_check_failed"
    quarantined = list(backups_dir.glob("*-pre-restore-*.db"))
    assert len(quarantined) == 1
    assert str(quarantined[0]) in exc_info.value.message
