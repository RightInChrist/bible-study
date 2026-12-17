"""Chapter-bundle budget tests (plan §4A "Chapter-bundle budget").

Two passes select candidates: a baseline (one per red-letter sentence) and
a round-robin fill while the canonical bundle stays <= CHAPTER_BUNDLE_MAX_BYTES.
A baseline over the cap is refused at run creation (422) before any spawn.
"""
from __future__ import annotations

import asyncio
import sqlite3
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api.claude.sources import (
    ChapterBundleTooLargeError,
    build_chapter_bundle,
    canonicalize_chapter_bundle,
)
from api.db.connection import open_connection
from api.runs.runner import _RunContext, create_run, dispatch_run
from api.runs.schemas import ChapterSummaryScope
from api.settings import get_settings, reset_settings_cache
from api.tests.fakes import FakeWorktreeSpawner


def _wait_for_run(
    client: TestClient, run_id: str, *, target: str = "completed", timeout: float = 5.0
) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        response = client.get(f"/api/v1/runs/{run_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] == target:
            return last
        time.sleep(0.05)
    raise AssertionError(
        f"run {run_id!r} did not reach status={target!r} in {timeout}s; last={last}"
    )


def _seed_candidates(
    db_path: Path,
    entries: list[tuple[str, str, str, bool]],
) -> list[int]:
    """Insert candidates: ``(sentence_id, generated_at, candidate_text, hidden)``."""
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        snapshot_hash = "budget-test-snapshot"
        anchor = conn.execute(
            "SELECT sentence_id FROM sentences ORDER BY chapter, ordinal_in_chapter LIMIT 1"
        ).fetchone()
        assert anchor is not None
        conn.execute(
            """
            INSERT OR IGNORE INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, 'BOTH_GREEK', 'fv-budget', 'chapter-summary-v1',
                      '{}', 2, 'v1', '2026-05-08T12:00:00Z')
            """,
            (snapshot_hash, anchor["sentence_id"]),
        )
        ids: list[int] = []
        for sentence_id, generated_at, candidate_text, hidden in entries:
            cur = conn.execute(
                """
                INSERT INTO claude_candidates (
                    sentence_id, style_prompt_version, source_set_id, model,
                    generated_at, candidate_text, source_snapshot_hash,
                    hidden_bool, latency_ms
                ) VALUES (?, 'chapter-summary-v1', 'BOTH_GREEK',
                          'claude-opus-4-7+xhigh', ?, ?, ?, ?, 100)
                """,
                (
                    sentence_id,
                    generated_at,
                    candidate_text,
                    snapshot_hash,
                    1 if hidden else 0,
                ),
            )
            ids.append(int(cur.lastrowid or 0))
        conn.commit()
        return ids
    finally:
        conn.close()


def _rank_candidate(db_path: Path, sentence_id: str, candidate_id: int) -> None:
    conn = sqlite3.connect(str(db_path))
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        conn.execute(
            """
            INSERT OR REPLACE INTO rankings (sentence_id, status, version, updated_at)
            VALUES (?, 'ranked', 1, '2026-05-08T12:00:00Z')
            """,
            (sentence_id,),
        )
        conn.execute(
            """
            INSERT INTO ranking_entries (
                sentence_id, position, rank, tied_with_above,
                candidate_kind, claude_candidate_id
            ) VALUES (?, 1, 1, 0, 'claude', ?)
            """,
            (sentence_id, candidate_id),
        )
        conn.commit()
    finally:
        conn.close()


def _post_chapter_summary(
    client: TestClient, headers: dict[str, str], chapter: int
) -> dict:
    response = client.post(
        "/api/v1/runs",
        json={
            "scope": {"kind": "chapter_summary", "chapter": chapter},
            "style_prompt_version": "chapter-summary-v1",
            "source_set_id": "CHAPTER_BUNDLE",
            "model": "claude-opus-4-7",
            "effort": "xhigh",
        },
        headers=headers,
    )
    return {"status_code": response.status_code, "body": response.json()}


def _baseline_bytes(db_path: Path, chapter: int = 5) -> int:
    conn = open_connection(db_path)
    try:
        with pytest.raises(ChapterBundleTooLargeError) as exc_info:
            build_chapter_bundle(
                conn, chapter=chapter, prompt_version="chapter-summary-v1"
            )
        details = exc_info.value.details
        assert details is not None
        return int(details["bytes"])  # type: ignore[arg-type]
    finally:
        conn.close()


def test_small_cap_stops_fill_and_consulted_equals_included_set(
    imported_db: Path,
    runs_client: tuple[TestClient, FakeWorktreeSpawner],
    writable_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    entries: list[tuple[str, str, str, bool]] = []
    for sentence_id in ("mat-5-4", "mat-5-5", "mat-5-6"):
        for idx in range(3):
            entries.append(
                (
                    sentence_id,
                    f"2026-05-08T12:00:0{idx}Z",
                    f"{sentence_id}-{idx}-" + ("a" * 20_000),
                    False,
                )
            )
    seeded = _seed_candidates(imported_db, entries)

    # With a 1-byte cap the raised error carries the baseline size.
    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", "1")
    reset_settings_cache()
    baseline = _baseline_bytes(imported_db)

    # Room for exactly one fill candidate (~20 KB each).
    cap = baseline + 25_000
    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", str(cap))
    reset_settings_cache()

    client, fake = runs_client
    out = _post_chapter_summary(client, writable_headers, 5)
    assert out["status_code"] == 200, out["body"]
    final = _wait_for_run(client, out["body"]["run_id"])
    assert final["items_completed"] == 1

    summary = client.get("/api/v1/chapters/5/summaries").json()["summaries"][0]
    assert len(fake.calls) == 1
    bundle = fake.calls[0].bundle
    assert bundle.chapter == 5

    made_bytes = len(canonicalize_chapter_bundle(bundle))
    assert made_bytes <= cap
    included = [
        c.candidate_id
        for sentence in bundle.red_letter_candidates
        for c in sentence.candidates
    ]
    # One baseline per seeded red-letter sentence plus one fill candidate.
    assert len(included) == 4
    assert set(included) < set(seeded)
    assert summary["candidate_ids_consulted"] == included
    # The raw model output keeps the model's self-reported list unchanged.
    assert summary["summary"]["candidate_ids_consulted"] == (
        included[:-1] + [max(included) + 1000]
    )
    # Every excluded candidate is >20,000 bytes; headroom is under that, so
    # the fill stopped at the first candidate that would cross the cap.
    assert cap - made_bytes < 20_000


def test_baseline_over_cap_returns_422_and_spawns_nothing(
    imported_db: Path,
    runs_client: tuple[TestClient, FakeWorktreeSpawner],
    writable_headers: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_candidates(
        imported_db,
        [("mat-5-4", "2026-05-08T12:00:00Z", "candidate text", False)],
    )

    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", "1")
    reset_settings_cache()
    baseline = _baseline_bytes(imported_db)
    cap = baseline - 1
    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", str(cap))
    reset_settings_cache()

    client, fake = runs_client
    out = _post_chapter_summary(client, writable_headers, 5)
    assert out["status_code"] == 422, out["body"]
    body = out["body"]
    assert body["code"] == "chapter_bundle_too_large"
    assert body["details"] == {"bytes": baseline, "cap": cap}
    assert fake.calls == []
    runs = client.get("/api/v1/runs").json()
    assert runs["runs"] == []


def test_baseline_over_cap_at_dispatch_fails_item_internal_with_same_message(
    imported_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed_candidates(
        imported_db,
        [("mat-5-4", "2026-05-08T12:00:00Z", "candidate text", False)],
    )
    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", "360000")
    reset_settings_cache()
    settings = get_settings()
    spawner = FakeWorktreeSpawner()
    conn = open_connection(imported_db)
    try:
        created = create_run(
            conn=conn,
            scope=ChapterSummaryScope(chapter=5),
            style_prompt_version="chapter-summary-v1",
            source_set_id="CHAPTER_BUNDLE",
            model="claude-opus-4-7",
            effort="xhigh",
            spawner=spawner,
            project_root=settings.project_root,
        )
    finally:
        conn.close()

    # Lower the cap after creation, then dispatch the pending item.
    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", "1")
    reset_settings_cache()
    conn = open_connection(imported_db)
    try:
        with pytest.raises(ChapterBundleTooLargeError) as exc_info:
            build_chapter_bundle(
                conn, chapter=5, prompt_version="chapter-summary-v1"
            )
        expected_message = exc_info.value.message
    finally:
        conn.close()

    ctx = _RunContext(
        run_id=created.run_id,
        sentence_ids=[],
        style_prompt_version="chapter-summary-v1",
        source_set_id="CHAPTER_BUNDLE",
        model="claude-opus-4-7",
        effort="xhigh",
        project_root=settings.project_root,
        db_path=imported_db,
        spawner=spawner,
        chapter=5,
    )
    asyncio.run(dispatch_run(ctx))

    conn = open_connection(imported_db)
    try:
        item = conn.execute(
            """
            SELECT status, error_code, error_message
            FROM generation_run_items WHERE run_id=? AND ordinal=1
            """,
            (created.run_id,),
        ).fetchone()
    finally:
        conn.close()
    assert item is not None
    assert item["status"] == "failed"
    assert item["error_code"] == "internal"
    assert item["error_message"] == expected_message
    assert spawner.calls == []


def test_baseline_picks_top_ranked_then_most_recent_non_hidden(
    imported_db: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ranked_ids = _seed_candidates(
        imported_db,
        [
            ("mat-5-4", "2026-05-08T12:00:01Z", "oldest ranked", False),
            ("mat-5-4", "2026-05-08T12:00:02Z", "middle", False),
            ("mat-5-4", "2026-05-08T12:00:03Z", "newest", False),
        ],
    )
    _rank_candidate(imported_db, "mat-5-4", ranked_ids[0])

    unranked_ids = _seed_candidates(
        imported_db,
        [
            ("mat-5-5", "2026-05-08T12:00:01Z", "older non-hidden", False),
            ("mat-5-5", "2026-05-08T12:00:02Z", "recent non-hidden", False),
            ("mat-5-5", "2026-05-08T12:00:03Z", "newest hidden", True),
        ],
    )

    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", "360000")
    reset_settings_cache()
    conn = open_connection(imported_db)
    try:
        bundle = build_chapter_bundle(
            conn, chapter=5, prompt_version="chapter-summary-v1"
        )
    finally:
        conn.close()

    ranked_slot = next(
        s for s in bundle.red_letter_candidates if s.sentence_id == "mat-5-4"
    )
    assert ranked_slot.candidates[0].candidate_id == ranked_ids[0]
    assert ranked_slot.candidates[0].is_top_ranked is True

    unranked_slot = next(
        s for s in bundle.red_letter_candidates if s.sentence_id == "mat-5-5"
    )
    unranked_ids_in_bundle = [c.candidate_id for c in unranked_slot.candidates]
    assert unranked_slot.candidates[0].candidate_id == unranked_ids[1]
    assert unranked_ids[2] not in unranked_ids_in_bundle


def test_chapter_bundle_max_bytes_rejects_non_positive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pydantic import ValidationError

    monkeypatch.setenv("CHAPTER_BUNDLE_MAX_BYTES", "0")
    reset_settings_cache()
    with pytest.raises(ValidationError):
        get_settings()
