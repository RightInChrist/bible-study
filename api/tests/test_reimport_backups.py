from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.db import backup as backup_module
from api.settings import get_commit_hash


@pytest.fixture
def admin_client(imported_db: Path) -> Iterator[TestClient]:
    get_commit_hash.cache_clear()
    from api.main import create_app

    app = create_app()
    test_client = TestClient(app, base_url="http://127.0.0.1:8000")
    yield test_client
    test_client.close()


def _seed_candidate(db_path: Path, *, sentence_id: str, candidate_id: int) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"snap-{candidate_id}",
                sentence_id,
                "SBLGNT_ONLY",
                "fix-test",
                "literal-v1",
                "{}",
                2,
                "v1",
                "2026-05-01T00:00:00Z",
            ),
        )
        conn.execute(
            """
            INSERT INTO claude_candidates (
                candidate_id, sentence_id, style_prompt_version, source_set_id,
                model, generated_at, candidate_text, source_snapshot_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate_id,
                sentence_id,
                "literal-v1",
                "SBLGNT_ONLY",
                "test+model",
                "2026-05-01T00:00:00Z",
                "test candidate text for backup tests",
                f"snap-{candidate_id}",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _mutate_sblgnt_first_sentence(project_root: Path) -> None:
    sblgnt = project_root / "fixtures" / "sblgnt" / "matthew.txt"
    original = sblgnt.read_text(encoding="utf-8")
    lines = original.split("\n")
    for idx, line in enumerate(lines):
        if line.strip().startswith("1:1 ") and line.rstrip().endswith("."):
            lines[idx] = line.rstrip()[:-1] + ","
            break
    new_text = "\n".join(lines)
    assert new_text != original
    sblgnt.write_text(new_text, encoding="utf-8")
    new_sha = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
    manifest_path = project_root / "fixtures" / "manifest.json"
    payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in payload["files"]:
        if entry["name"] == "sblgnt-matthew":
            entry["sha256"] = new_sha
            break
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _backups(db_path: Path) -> list[Path]:
    backups_dir = db_path.parent / "backups"
    if not backups_dir.exists():
        return []
    return sorted(backups_dir.glob("*.db"))


def _integrity(path: Path) -> str:
    conn = sqlite3.connect(str(path))
    try:
        return str(conn.execute("PRAGMA integrity_check").fetchone()[0])
    finally:
        conn.close()


def test_reimport_without_dependent_work_skips_backup(
    admin_client: TestClient, writable_headers: dict[str, str], db_path: Path
) -> None:
    response = admin_client.post(
        "/api/v1/admin/reimport",
        json={"force": False},
        headers=writable_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["backup_path"] is None
    assert _backups(db_path) == []


def test_reimport_with_dependent_work_writes_pre_reimport_backup(
    admin_client: TestClient,
    writable_headers: dict[str, str],
    imported_db: Path,
    db_path: Path,
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        sentence_id = str(
            conn.execute(
                "SELECT sentence_id FROM sentences ORDER BY chapter, ordinal_in_chapter LIMIT 1"
            ).fetchone()[0]
        )
    finally:
        conn.close()
    _seed_candidate(db_path, sentence_id=sentence_id, candidate_id=9001)

    response = admin_client.post(
        "/api/v1/admin/reimport",
        json={"force": False},
        headers=writable_headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    backup_path = Path(body["backup_path"])
    assert backup_path.exists()
    assert backup_path.parent == db_path.parent / "backups"
    assert "-pre-reimport-" in backup_path.name
    assert _integrity(backup_path) == "ok"

    conn = sqlite3.connect(str(backup_path))
    try:
        count = int(conn.execute("SELECT COUNT(*) FROM claude_candidates").fetchone()[0])
    finally:
        conn.close()
    assert count == 1


def test_409_reimport_writes_no_backup(
    admin_client: TestClient,
    writable_headers: dict[str, str],
    imported_db: Path,
    db_path: Path,
    project_root: Path,
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        sentence_id = str(
            conn.execute(
                "SELECT sentence_id FROM sentences ORDER BY chapter, ordinal_in_chapter LIMIT 1"
            ).fetchone()[0]
        )
    finally:
        conn.close()
    _seed_candidate(db_path, sentence_id=sentence_id, candidate_id=9002)
    _mutate_sblgnt_first_sentence(project_root)

    response = admin_client.post(
        "/api/v1/admin/reimport",
        json={"force": False},
        headers=writable_headers,
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "orphans_detected"
    assert _backups(db_path) == []


def test_failed_pre_reimport_backup_aborts_reimport_with_503(
    admin_client: TestClient,
    writable_headers: dict[str, str],
    imported_db: Path,
    db_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        sentence_id = str(
            conn.execute(
                "SELECT sentence_id FROM sentences ORDER BY chapter, ordinal_in_chapter LIMIT 1"
            ).fetchone()[0]
        )
    finally:
        conn.close()
    _seed_candidate(db_path, sentence_id=sentence_id, candidate_id=9003)

    def fail_backup(db_path: Path, reason: str) -> Path:
        raise backup_module.BackupError("simulated disk full")

    monkeypatch.setattr(backup_module, "backup_now", fail_backup)

    response = admin_client.post(
        "/api/v1/admin/reimport",
        json={"force": False},
        headers=writable_headers,
    )
    assert response.status_code == 503, response.text
    body = response.json()
    assert body["code"] == "backup_failed"
    assert "message" in body

    conn = sqlite3.connect(db_path)
    try:
        candidate = conn.execute(
            "SELECT candidate_id FROM claude_candidates WHERE candidate_id = 9003"
        ).fetchone()
        fixture_version = conn.execute(
            "SELECT manifest_hash FROM fixture_version WHERE id = 1"
        ).fetchone()
    finally:
        conn.close()
    assert candidate is not None
    assert fixture_version is not None
    assert _backups(db_path) == []
