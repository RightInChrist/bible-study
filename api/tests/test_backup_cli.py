from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path


def test_make_clean_leaves_database_files_in_place(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parents[2]
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    db = data_dir / "bible_study.db"
    db.write_bytes(b"db")
    wal = data_dir / "bible_study.db-wal"
    wal.write_bytes(b"wal")
    shm = data_dir / "bible_study.db-shm"
    shm.write_bytes(b"shm")

    result = subprocess.run(
        ["make", "-C", str(tmp_path), "-f", str(repo_root / "Makefile"), "clean"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert db.exists()
    assert wal.exists()
    assert shm.exists()


def test_nuke_db_without_confirm_refuses_and_with_confirm_deletes(
    tmp_path: Path,
) -> None:
    db = tmp_path / "bible_study.db"
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()

    env = {
        "DATABASE_PATH": str(db),
        "PROJECT_ROOT_OVERRIDE": str(tmp_path),
        "PATH": "/usr/bin:/bin",
    }
    repo_root = Path(__file__).resolve().parents[2]

    refused = subprocess.run(
        [sys.executable, "-m", "scripts.nuke_db", "--confirm", ""],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert refused.returncode != 0
    assert db.exists()

    deleted = subprocess.run(
        [sys.executable, "-m", "scripts.nuke_db", "--confirm", "1"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert deleted.returncode == 0, deleted.stderr
    assert not db.exists()
    backups_dir = tmp_path / "backups"
    assert backups_dir.exists()
    assert len(list(backups_dir.glob("*-manual-*.db"))) == 1


def test_nuke_db_refuses_while_api_is_up(tmp_path: Path) -> None:
    import http.server
    import socket
    import threading

    db = tmp_path / "bible_study.db"
    conn = sqlite3.connect(str(db))
    try:
        conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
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
        env = {
            "DATABASE_PATH": str(db),
            "PROJECT_ROOT_OVERRIDE": str(tmp_path),
            "BIND_PORT": str(port),
            "PATH": "/usr/bin:/bin",
        }
        repo_root = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [sys.executable, "-m", "scripts.nuke_db", "--confirm", "1"],
            cwd=str(repo_root),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    assert result.returncode != 0
    assert db.exists()
    backups_dir = tmp_path / "backups"
    assert not backups_dir.exists() or not list(backups_dir.glob("*-manual-*.db"))


def test_nuke_db_unreadable_database_reports_error_without_traceback(
    tmp_path: Path,
) -> None:
    import socket

    db = tmp_path / "bible_study.db"
    garbage = b"this is definitely not a sqlite database"
    db.write_bytes(garbage)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = int(sock.getsockname()[1])

    env = {
        "DATABASE_PATH": str(db),
        "PROJECT_ROOT_OVERRIDE": str(tmp_path),
        "BIND_PORT": str(port),
        "PATH": "/usr/bin:/bin",
    }
    repo_root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-m", "scripts.nuke_db", "--confirm", "1"],
        cwd=str(repo_root),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "Traceback" not in result.stderr
    assert "Traceback" not in result.stdout
    assert db.exists()
    assert db.read_bytes() == garbage
    backups_dir = tmp_path / "backups"
    assert not backups_dir.exists() or not list(backups_dir.glob("*.db"))
    output = result.stdout + result.stderr
    assert "make restore" in output
    assert "by hand" in output
