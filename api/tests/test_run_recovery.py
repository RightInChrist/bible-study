"""Startup recovery of runs left active by a restart (slice C15)."""
from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.db.connection import open_connection
from api.runs.recovery import RecoveryCounts, recover_interrupted_runs


@pytest.fixture(autouse=True)
def _reset_sse_starlette_event_loop_state() -> None:
    from sse_starlette.sse import AppStatus

    AppStatus.should_exit = False
    AppStatus.should_exit_event = None


def _sentence_id(db_path: Path, start_verse: int = 3) -> str:
    conn = open_connection(db_path)
    try:
        row = conn.execute(
            "SELECT sentence_id FROM sentences WHERE chapter=5 AND start_verse=? LIMIT 1",
            (start_verse,),
        ).fetchone()
        assert row is not None
        return str(row["sentence_id"])
    finally:
        conn.close()


def _seed_candidate(conn: sqlite3.Connection, sentence_id: str) -> int:
    conn.execute(
        """
        INSERT INTO source_snapshots (
            snapshot_hash, sentence_id, source_set_id, fixture_version,
            prompt_version, payload_json, byte_size,
            source_snapshot_canon_version, created_at
        ) VALUES (
            'recovery-hash', ?, 'BOTH_GREEK', 'fv', 'literal-v1',
            '{}', 2, 'v1', '2026-05-03T00:00:00Z'
        )
        """,
        (sentence_id,),
    )
    cur = conn.execute(
        """
        INSERT INTO claude_candidates (
            sentence_id, style_prompt_version, source_set_id, model,
            generated_at, candidate_text, source_snapshot_hash
        ) VALUES (?, 'literal-v1', 'BOTH_GREEK', 'claude-opus-4-7+xhigh',
                  '2026-05-03T00:00:00Z', 'candidate text', 'recovery-hash')
        """,
        (sentence_id,),
    )
    return int(cur.lastrowid or 0)


def _seed_run(conn: sqlite3.Connection, run_id: str, status: str) -> None:
    conn.execute(
        """
        INSERT INTO generation_runs (
            run_id, status, scope_json, style_prompt_version,
            source_set_id, model, estimated_worktree_count,
            created_at, started_at, completed_at
        ) VALUES (?, ?, ?, 'literal-v1', 'BOTH_GREEK',
                  'claude-opus-4-7+xhigh', 3,
                  '2026-05-03T00:00:00Z',
                  CASE WHEN ? = 'running' THEN '2026-05-03T00:00:01Z' ELSE NULL END,
                  CASE WHEN ? IN ('completed', 'failed', 'cancelled', 'interrupted')
                       THEN '2026-05-03T00:00:09Z' ELSE NULL END)
        """,
        (run_id, status, json.dumps({"kind": "one_sentence"}), status, status),
    )


def test_recover_marks_running_run_and_completed_failed_active_items(
    imported_db: Path,
) -> None:
    sentence_id = _sentence_id(imported_db)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        candidate_id = _seed_candidate(conn, sentence_id)
        _seed_run(conn, "run-running", "running")
        conn.executemany(
            """
            INSERT INTO generation_run_items (
                run_id, ordinal, sentence_id, status, candidate_id,
                error_code, error_message, started_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    "run-running", 1, sentence_id, "completed", candidate_id,
                    None, None, "2026-05-03T00:00:01Z", "2026-05-03T00:00:02Z",
                ),
                (
                    "run-running", 2, sentence_id, "running", None,
                    None, None, "2026-05-03T00:00:01Z", None,
                ),
                (
                    "run-running", 3, sentence_id, "pending", None,
                    None, None, None, None,
                ),
                (
                    "run-running", 4, sentence_id, "failed", None,
                    "internal", "boom", "2026-05-03T00:00:01Z",
                    "2026-05-03T00:00:03Z",
                ),
            ],
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    result = recover_interrupted_runs(imported_db)

    assert result == RecoveryCounts(runs=1, items=2)
    conn = open_connection(imported_db)
    try:
        run = conn.execute(
            "SELECT status, started_at, completed_at FROM generation_runs WHERE run_id='run-running'"
        ).fetchone()
        assert run["status"] == "interrupted"
        assert run["started_at"] == "2026-05-03T00:00:01Z"
        assert run["completed_at"] is not None
        items = {
            int(r["ordinal"]): r
            for r in conn.execute(
                "SELECT * FROM generation_run_items WHERE run_id='run-running'"
            ).fetchall()
        }
        assert items[1]["status"] == "completed"
        assert int(items[1]["candidate_id"]) == candidate_id
        assert items[1]["completed_at"] == "2026-05-03T00:00:02Z"
        for ordinal in (2, 3):
            assert items[ordinal]["status"] == "interrupted"
            assert items[ordinal]["candidate_id"] is None
            assert items[ordinal]["error_code"] is None
            assert items[ordinal]["completed_at"] is not None
        assert items[4]["status"] == "failed"
        assert items[4]["error_code"] == "internal"
        assert items[4]["error_message"] == "boom"
    finally:
        conn.close()


def test_recover_marks_pending_run_interrupted(imported_db: Path) -> None:
    sentence_id = _sentence_id(imported_db)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _seed_run(conn, "run-pending", "pending")
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-pending', 1, ?, 'pending')
            """,
            (sentence_id,),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    result = recover_interrupted_runs(imported_db)

    assert result == RecoveryCounts(runs=1, items=1)
    conn = open_connection(imported_db)
    try:
        run = conn.execute(
            "SELECT status, completed_at FROM generation_runs WHERE run_id='run-pending'"
        ).fetchone()
        assert run["status"] == "interrupted"
        assert run["completed_at"] is not None
        item = conn.execute(
            "SELECT status, completed_at FROM generation_run_items WHERE run_id='run-pending'"
        ).fetchone()
        assert item["status"] == "interrupted"
        assert item["completed_at"] is not None
    finally:
        conn.close()


def test_recover_marks_active_items_under_terminal_run_only(
    imported_db: Path,
) -> None:
    sentence_id = _sentence_id(imported_db)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _seed_run(conn, "run-done", "completed")
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-done', 1, ?, 'pending')
            """,
            (sentence_id,),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-done', 2, ?, 'running')
            """,
            (sentence_id,),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-done', 3, ?, 'cancelled')
            """,
            (sentence_id,),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    result = recover_interrupted_runs(imported_db)

    assert result == RecoveryCounts(runs=0, items=2)
    conn = open_connection(imported_db)
    try:
        run = conn.execute(
            "SELECT status, completed_at FROM generation_runs WHERE run_id='run-done'"
        ).fetchone()
        assert run["status"] == "completed"
        assert run["completed_at"] == "2026-05-03T00:00:09Z"
        statuses = [
            r["status"]
            for r in conn.execute(
                "SELECT status FROM generation_run_items WHERE run_id='run-done' ORDER BY ordinal"
            ).fetchall()
        ]
        assert statuses == ["interrupted", "interrupted", "cancelled"]
    finally:
        conn.close()


def test_recover_with_nothing_to_do_leaves_db_untouched(imported_db: Path) -> None:
    sentence_id = _sentence_id(imported_db)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        candidate_id = _seed_candidate(conn, sentence_id)
        _seed_run(conn, "run-complete", "completed")
        conn.execute(
            """
            INSERT INTO generation_run_items (
                run_id, ordinal, sentence_id, status, candidate_id, completed_at
            ) VALUES ('run-complete', 1, ?, 'completed', ?, '2026-05-03T00:00:02Z')
            """,
            (sentence_id, candidate_id),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    before_stat = imported_db.stat()
    before_bytes = imported_db.read_bytes()
    wal_path = Path(f"{imported_db}-wal")
    before_wal = wal_path.read_bytes() if wal_path.exists() else None

    result = recover_interrupted_runs(imported_db)

    assert result == RecoveryCounts(runs=0, items=0)
    assert imported_db.read_bytes() == before_bytes
    after_stat = imported_db.stat()
    assert after_stat.st_mtime_ns == before_stat.st_mtime_ns
    after_wal = wal_path.read_bytes() if wal_path.exists() else None
    assert after_wal == before_wal


def test_recover_preserves_completed_candidates(imported_db: Path) -> None:
    sentence_id = _sentence_id(imported_db)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        candidate_id = _seed_candidate(conn, sentence_id)
        _seed_run(conn, "run-mixed", "running")
        conn.execute(
            """
            INSERT INTO generation_run_items (
                run_id, ordinal, sentence_id, status, candidate_id, completed_at
            ) VALUES ('run-mixed', 1, ?, 'completed', ?, '2026-05-03T00:00:02Z')
            """,
            (sentence_id, candidate_id),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-mixed', 2, ?, 'running')
            """,
            (sentence_id,),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    recover_interrupted_runs(imported_db)

    conn = open_connection(imported_db)
    try:
        candidate = conn.execute(
            "SELECT candidate_id, sentence_id, candidate_text FROM claude_candidates WHERE candidate_id=?",
            (candidate_id,),
        ).fetchone()
        assert candidate is not None
        assert candidate["sentence_id"] == sentence_id
        assert candidate["candidate_text"] == "candidate text"
        item = conn.execute(
            "SELECT status, candidate_id FROM generation_run_items WHERE run_id='run-mixed' AND ordinal=1"
        ).fetchone()
        assert item["status"] == "completed"
        assert int(item["candidate_id"]) == candidate_id
    finally:
        conn.close()


def test_lifespan_recovers_stale_runs_at_app_startup(imported_db: Path) -> None:
    sentence_id = _sentence_id(imported_db)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _seed_run(conn, "run-stale", "running")
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-stale', 1, ?, 'running')
            """,
            (sentence_id,),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-stale', 2, ?, 'pending')
            """,
            (sentence_id,),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    from api.main import create_app

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        response = test_client.get("/api/v1/runs/run-stale")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "interrupted"
        assert body["items_interrupted"] == 2
        assert body["items_running"] == 0
        assert body["items_pending"] == 0
        assert body["completed_at"] is not None


def test_lifespan_logs_recovery_failure_and_still_starts(
    configured_settings: None,
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from api import lifespan as lifespan_module
    from api.main import create_app

    def failing_recovery(_db_path: Path | None = None) -> RecoveryCounts:
        raise RuntimeError("simulated recovery failure")

    monkeypatch.setattr(lifespan_module, "recover_interrupted_runs", failing_recovery)
    caplog.set_level(logging.ERROR)

    app = create_app()
    with TestClient(app, base_url="http://127.0.0.1:8000") as test_client:
        assert test_client.get("/api/v1/health").status_code == 200

    failures = [
        record
        for record in caplog.records
        if record.levelno >= logging.ERROR and "recovery.failed" in record.getMessage()
    ]
    assert failures, "a recovery failure at startup must be logged loudly"


def _parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    current_event: str | None = None
    current_data: list[str] = []
    for raw_line in text.splitlines():
        if raw_line == "":
            if current_event is not None and current_data:
                payload = "\n".join(current_data)
                try:
                    events.append((current_event, json.loads(payload)))
                except json.JSONDecodeError:
                    events.append((current_event, {}))
            current_event = None
            current_data = []
            continue
        if raw_line.startswith("event:"):
            current_event = raw_line[len("event:") :].strip()
        elif raw_line.startswith("data:"):
            current_data.append(raw_line[len("data:") :].lstrip())
    if current_event is not None and current_data:
        payload = "\n".join(current_data)
        try:
            events.append((current_event, json.loads(payload)))
        except json.JSONDecodeError:
            events.append((current_event, {}))
    return events


def test_sse_after_recovery_replays_items_and_ends_with_run_interrupted(
    imported_db: Path,
    client: TestClient,
) -> None:
    sentence_id = _sentence_id(imported_db, start_verse=4)
    conn = open_connection(imported_db)
    try:
        conn.execute("BEGIN IMMEDIATE")
        candidate_id = _seed_candidate(conn, sentence_id)
        _seed_run(conn, "run-ssr-recovered", "running")
        conn.execute(
            """
            INSERT INTO generation_run_items (
                run_id, ordinal, sentence_id, status, candidate_id, completed_at
            ) VALUES ('run-ssr-recovered', 1, ?, 'completed', ?, '2026-05-03T00:00:02Z')
            """,
            (sentence_id, candidate_id),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-ssr-recovered', 2, ?, 'running')
            """,
            (sentence_id,),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (run_id, ordinal, sentence_id, status)
            VALUES ('run-ssr-recovered', 3, ?, 'pending')
            """,
            (sentence_id,),
        )
        conn.execute("COMMIT")
    finally:
        conn.close()

    recover_interrupted_runs(imported_db)

    with client.stream("GET", "/api/v1/runs/run-ssr-recovered/stream") as response:
        assert response.status_code == 200
        text = "".join(response.iter_text())

    events = _parse_sse(text)
    names = [event for event, _data in events]
    assert names[0] == "replay_begin"
    assert "replay_end" in names
    assert names.count("item_completed") == 1
    assert names.count("item_interrupted") == 2
    assert names[-1] == "run_interrupted"
    assert "run_finished" not in names
