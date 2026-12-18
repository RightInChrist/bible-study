"""Cross-process import lock, runs_active precondition, and POST /runs guard."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.db.import_lock import (
    ImportInProgressError,
    acquire_import_lock,
    import_lock_is_held,
    import_lock_path,
)


_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_HOLDER_SCRIPT = """
import sys
from pathlib import Path
from api.db.import_lock import acquire_import_lock

db_path = Path(sys.argv[1])
with acquire_import_lock(db_path):
    print("READY", flush=True)
    sys.stdin.readline()
"""


def _start_holder(db_path: Path) -> subprocess.Popen[str]:
    env = os.environ.copy()
    python_path = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (
        str(_PROJECT_ROOT) + (":" + python_path if python_path else "")
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", _HOLDER_SCRIPT, str(db_path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(_PROJECT_ROOT),
        env=env,
    )
    assert proc.stdin is not None and proc.stdout is not None
    line = proc.stdout.readline()
    if line.strip() != "READY":
        stderr = proc.stderr.read() if proc.stderr else ""
        proc.kill()
        proc.wait()
        raise AssertionError(f"lock holder did not start: {stderr!r}")
    return proc


def _stop_holder(proc: subprocess.Popen[str]) -> None:
    try:
        if proc.stdin is not None:
            proc.stdin.write("\n")
            proc.stdin.flush()
    except (BrokenPipeError, ValueError):
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def test_import_lock_file_is_kept_and_not_reentrant(tmp_path: Path) -> None:
    db_path = tmp_path / "bible_study.db"
    assert import_lock_is_held(db_path) is False
    assert not import_lock_path(db_path).exists()

    with acquire_import_lock(db_path):
        lock_file = import_lock_path(db_path)
        assert lock_file == Path(f"{db_path}.import.lock")
        assert lock_file.exists()
        assert import_lock_is_held(db_path) is True
        with pytest.raises(ImportInProgressError) as excinfo:
            with acquire_import_lock(db_path):
                pass
        assert excinfo.value.code == "import_in_progress"

    assert import_lock_is_held(db_path) is False
    assert import_lock_path(db_path).exists()


def test_import_lock_held_by_second_process_blocks_reimport_and_cli(
    client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    holder = _start_holder(imported_db)
    try:
        assert import_lock_is_held(imported_db) is True
        with pytest.raises(ImportInProgressError):
            with acquire_import_lock(imported_db):
                pass

        response = client.post(
            "/api/v1/admin/reimport",
            json={"force": False},
            headers=writable_headers,
        )
        assert response.status_code == 409, response.text
        assert response.json()["code"] == "import_in_progress"

        cli = subprocess.run(
            [sys.executable, "-m", "scripts.import_fixtures"],
            cwd=str(_PROJECT_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert cli.returncode == 1
        assert "import_in_progress" in (cli.stdout + cli.stderr)
    finally:
        _stop_holder(holder)

    assert import_lock_is_held(imported_db) is False
    assert import_lock_path(imported_db).exists()


def test_post_runs_returns_409_import_in_progress_while_lock_held(
    runs_client: tuple[TestClient, object],
    db_path: Path,
    writable_headers: dict[str, str],
) -> None:
    client, _fake = runs_client
    with acquire_import_lock(db_path):
        response = client.post(
            "/api/v1/runs",
            json={
                "scope": {"kind": "one_sentence", "sentence_id": "mat-5-3"},
                "style_prompt_version": "literal-v1",
                "source_set_id": "BOTH_GREEK",
                "model": "claude-sonnet-4-6",
            },
            headers=writable_headers,
        )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "import_in_progress"


@pytest.mark.parametrize("status", ["pending", "running"])
def test_reimport_returns_409_runs_active(
    client: TestClient,
    imported_db: Path,
    writable_headers: dict[str, str],
    status: str,
) -> None:
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            """
            INSERT INTO generation_runs (
                run_id, status, scope_json, style_prompt_version,
                source_set_id, model, estimated_worktree_count, created_at
            ) VALUES (?, ?, '{}', 'literal-v1', 'BOTH_GREEK', 'test-model', 1,
                      '2026-05-03T00:00:00Z')
            """,
            (f"run-{status}", status),
        )
        conn.commit()
    finally:
        conn.close()

    response = client.post(
        "/api/v1/admin/reimport",
        json={"force": False},
        headers=writable_headers,
    )
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "runs_active"
    assert body["details"]["run_ids"] == [f"run-{status}"]
    assert import_lock_is_held(imported_db) is False


_TRY_EXCLUSIVE_SCRIPT = """
import sys
from pathlib import Path
from api.db.import_lock import ImportInProgressError, acquire_import_lock

db_path = Path(sys.argv[1])
try:
    with acquire_import_lock(db_path):
        print("ACQUIRED", flush=True)
except ImportInProgressError:
    print("BLOCKED", flush=True)
"""


def test_post_runs_returns_409_while_real_process_holds_exclusive_lock(
    runs_client: tuple[TestClient, object],
    imported_db: Path,
    writable_headers: dict[str, str],
) -> None:
    client, _fake = runs_client
    holder = _start_holder(imported_db)
    try:
        response = client.post(
            "/api/v1/runs",
            json={
                "scope": {"kind": "one_sentence", "sentence_id": "mat-5-3"},
                "style_prompt_version": "literal-v1",
                "source_set_id": "BOTH_GREEK",
                "model": "claude-sonnet-4-6",
            },
            headers=writable_headers,
        )
    finally:
        _stop_holder(holder)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "import_in_progress"


def test_two_concurrent_runs_block_an_import_process(
    runs_client: tuple[TestClient, object],
    imported_db: Path,
    writable_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading

    import api.runs.routes as runs_routes

    client, _fake = runs_client
    real_create_run = runs_routes.create_run
    count_lock = threading.Lock()
    inside_count = 0
    both_inside = threading.Event()
    release = threading.Event()

    def slow_create_run(*args: object, **kwargs: object) -> object:
        nonlocal inside_count
        with count_lock:
            inside_count += 1
            if inside_count == 2:
                both_inside.set()
        release.wait(timeout=10)
        return real_create_run(*args, **kwargs)

    monkeypatch.setattr(runs_routes, "create_run", slow_create_run)
    statuses: list[int] = []

    def create() -> None:
        response = client.post(
            "/api/v1/runs",
            json={
                "scope": {"kind": "one_sentence", "sentence_id": "mat-5-3"},
                "style_prompt_version": "literal-v1",
                "source_set_id": "BOTH_GREEK",
                "model": "claude-sonnet-4-6",
            },
            headers=writable_headers,
        )
        statuses.append(response.status_code)

    threads = [threading.Thread(target=create) for _ in range(2)]
    for thread in threads:
        thread.start()
    # Wait until both run-creation threads are inside create_run holding LOCK_SH.
    assert both_inside.wait(timeout=5)
    probe = subprocess.run(
        [sys.executable, "-c", _TRY_EXCLUSIVE_SCRIPT, str(imported_db)],
        cwd=str(_PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    release.set()
    for thread in threads:
        thread.join(timeout=10)
    assert probe.stdout.strip() == "BLOCKED", (probe.stdout, probe.stderr)
    assert sorted(statuses) == [200, 200]
