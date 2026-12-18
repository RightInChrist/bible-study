"""D3: candidates_drawn_on derived from the summary's snapshot."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient


def _seed_summary(
    db_path: Path,
    *,
    summary_id: int,
    snapshot_hash: str,
    payload: dict[str, object],
    candidate_ids_consulted: list[int],
    generated_at: str,
) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, 'mat-5-1', 'CHAPTER_BUNDLE', 'test-fv',
                      'chapter-summary-v1', ?, ?, 'v1',
                      '2026-05-08T12:00:00Z')
            """,
            (
                snapshot_hash,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                len(json.dumps(payload).encode()),
            ),
        )
        conn.execute(
            """
            INSERT INTO chapter_summaries (
                summary_id, chapter, prompt_version, source_set_id, model,
                source_snapshot_hash, summary_text, generated_at, run_id,
                candidate_ids_consulted, hidden_bool
            ) VALUES (?, 5, 'chapter-summary-v1', 'CHAPTER_BUNDLE',
                      'claude-opus-4-7+xhigh', ?, '{"summary":"test"}', ?,
                      NULL, ?, 0)
            """,
            (
                summary_id,
                snapshot_hash,
                generated_at,
                json.dumps(candidate_ids_consulted),
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_summary_with_empty_snapshot_candidates_has_candidates_drawn_on_zero(
    imported_db: Path, client: TestClient
) -> None:
    _seed_summary(
        imported_db,
        summary_id=1,
        snapshot_hash="snap-empty-candidates",
        payload={"red_letter_candidates": [], "narrative_text": []},
        candidate_ids_consulted=[1, 2, 3],
        generated_at="2026-05-08T12:00:00Z",
    )
    response = client.get("/api/v1/chapters/5/summaries")
    assert response.status_code == 200, response.text
    summary = response.json()["summaries"][0]
    assert summary["candidates_drawn_on"] == 0
    # The stored list is not what derives the field; the snapshot is.
    assert summary["candidate_ids_consulted"] == [1, 2, 3]


def test_summary_candidates_drawn_on_counts_snapshot_candidates(
    imported_db: Path, client: TestClient
) -> None:
    _seed_summary(
        imported_db,
        summary_id=2,
        snapshot_hash="snap-two-candidates",
        payload={
            "red_letter_candidates": [
                {
                    "sentence_id": "mat-5-4",
                    "verse_range": "5:3",
                    "candidates": [
                        {"candidate_id": 10, "english": "a"},
                        {"candidate_id": 11, "english": "b"},
                    ],
                },
                {
                    "sentence_id": "mat-5-5",
                    "verse_range": "5:4",
                    "candidates": [{"candidate_id": 12, "english": "c"}],
                },
            ]
        },
        candidate_ids_consulted=[],
        generated_at="2026-05-08T12:00:00Z",
    )
    response = client.get("/api/v1/chapters/5/summaries")
    assert response.status_code == 200, response.text
    assert response.json()["summaries"][0]["candidates_drawn_on"] == 3

    single = client.get("/api/v1/chapters/5/summaries/2")
    assert single.status_code == 200, single.text
    assert single.json()["candidates_drawn_on"] == 3
