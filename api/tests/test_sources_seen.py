"""D2 tests: sources_seen derived from stored snapshot payloads (plan §4B)."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from api.claude.sources_seen import sources_seen

_DATA_DIR = Path(__file__).resolve().parent / "data"


def _snapshot(name: str) -> dict[str, object]:
    return json.loads((_DATA_DIR / name).read_text(encoding="utf-8"))


def _seed_candidate(
    db_path: Path,
    *,
    sentence_id: str,
    candidate_id: int,
    snapshot_hash: str,
    payload: dict[str, object],
    prompt_version: str = "first-century-jewish-v1",
) -> None:
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, ?, 'test-fv', ?, ?, ?, 'v1', '2026-05-01T00:00:00Z')
            """,
            (
                snapshot_hash,
                sentence_id,
                payload.get("source_set_id", "BOTH_GREEK"),
                prompt_version,
                json.dumps(payload, ensure_ascii=False, sort_keys=True),
                len(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()),
            ),
        )
        conn.execute(
            """
            INSERT INTO claude_candidates (
                candidate_id, sentence_id, style_prompt_version, source_set_id,
                model, generated_at, candidate_text, source_snapshot_hash,
                hidden_bool, latency_ms
            ) VALUES (?, ?, ?, ?, 'claude-opus-4-7+xhigh',
                      '2026-05-05T12:00:00Z', ?, ?, 0, 100)
            """,
            (
                candidate_id,
                sentence_id,
                prompt_version,
                payload.get("source_set_id", "BOTH_GREEK"),
                json.dumps({"english": "A readable English line."}),
                snapshot_hash,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def test_sources_seen_candidate_77_real_snapshot() -> None:
    assert sources_seen(_snapshot("snapshot_v1_candidate_77.json")) == [
        "SBLGNT",
        "Byzantine",
        "BSB (focal verse, via context)",
        "BSB (neighbour context)",
    ]


def test_sources_seen_candidate_1_real_snapshot() -> None:
    assert sources_seen(_snapshot("snapshot_v1_candidate_1.json")) == [
        "SBLGNT",
        "Byzantine",
        "BSB (neighbour context)",
    ]


def test_sources_seen_tests_values_not_key_presence() -> None:
    payload: dict[str, object] = {
        "sentence_id": "mat-5-4",
        "source_set_id": "BOTH_GREEK",
        "verse_range": "5:3",
        "fixture_version": "fv",
        "prompt_version": "v1",
        "sblgnt": "",
        "byzantine_verses": [],
        "bsb_verses": [],
        "blb_verses": [],
        "bib_interlinear": [],
        "adjacent_context": {
            "before": [
                {
                    "sentence_id": "mat-5-3",
                    "chapter": 5,
                    "start_verse": 3,
                    "end_verse": 3,
                    "bsb_text": "",
                }
            ],
            "after": [
                {
                    "sentence_id": "mat-5-5",
                    "chapter": 5,
                    "start_verse": 4,
                    "end_verse": 4,
                    "english_text": "",
                    "english_source": "BSB",
                }
            ],
        },
    }
    assert sources_seen(payload) == []


def test_sources_seen_focal_fields_and_order() -> None:
    payload: dict[str, object] = {
        "sblgnt": "x",
        "byzantine_verses": [{"chapter": 5, "verse": 3, "text": "y"}],
        "bsb_verses": [{"chapter": 5, "verse": 3, "text": "z"}],
        "blb_verses": [{"chapter": 5, "verse": 3, "text": "w"}],
        "bib_interlinear": [{"chapter": 5, "verse": 3, "position": 1}],
        "verse_range": "5:2\u20133",
        "adjacent_context": {
            "before": [
                {
                    "chapter": 5,
                    "start_verse": 2,
                    "end_verse": 2,
                    "bsb_text": "overlaps focal",
                },
                {
                    "chapter": 5,
                    "start_verse": 1,
                    "end_verse": 1,
                    "bsb_text": "outside focal",
                },
            ],
            "after": [],
        },
    }
    assert sources_seen(payload) == [
        "SBLGNT",
        "Byzantine",
        "BSB (focal verse)",
        "BLB (focal verse)",
        "BIB interlinear",
        "BSB (focal verse, via context)",
        "BSB (neighbour context)",
    ]


def test_sources_seen_v2_uses_english_source() -> None:
    payload: dict[str, object] = {
        "sblgnt": "x",
        "byzantine_verses": [],
        "bsb_verses": [],
        "blb_verses": [],
        "bib_interlinear": [],
        "verse_range": "5:3",
        "adjacent_context": {
            "before": [
                {
                    "chapter": 5,
                    "start_verse": 3,
                    "end_verse": 3,
                    "english_text": "focal-covering line",
                    "english_source": "BLB",
                }
            ],
            "after": [
                {
                    "chapter": 5,
                    "start_verse": 4,
                    "end_verse": 4,
                    "english_text": "neighbour line",
                    "english_source": "BSB",
                }
            ],
        },
    }
    assert sources_seen(payload) == [
        "SBLGNT",
        "BLB (focal verse, via context)",
        "BSB (neighbour context)",
    ]


def test_candidate_response_exposes_sources_seen(
    imported_db: Path, client: TestClient
) -> None:
    _seed_candidate(
        imported_db,
        sentence_id="mat-5-4",
        candidate_id=77,
        snapshot_hash="snapshot-77",
        payload=_snapshot("snapshot_v1_candidate_77.json"),
    )
    response = client.get("/api/v1/sentences/mat-5-4/candidates")
    assert response.status_code == 200, response.text
    candidates = response.json()["candidates"]
    assert len(candidates) == 1
    assert candidates[0]["sources_seen"] == [
        "SBLGNT",
        "Byzantine",
        "BSB (focal verse, via context)",
        "BSB (neighbour context)",
    ]

    ranking = client.get("/api/v1/sentences/mat-5-4/ranking")
    assert ranking.status_code == 200, ranking.text
    claude_cards = [
        c
        for c in ranking.json()["available_candidates"]
        if c["kind"] == "claude"
    ]
    assert len(claude_cards) == 1
    assert claude_cards[0]["candidate"]["sources_seen"] == candidates[0][
        "sources_seen"
    ]


def test_gsv_json_and_markdown_show_sources_seen_for_claude_winner(
    imported_db: Path,
    client: TestClient,
    writable_headers: dict[str, str],
) -> None:
    _seed_candidate(
        imported_db,
        sentence_id="mat-5-4",
        candidate_id=78,
        snapshot_hash="snapshot-78",
        payload=_snapshot("snapshot_v1_candidate_1.json"),
    )
    put = client.put(
        "/api/v1/sentences/mat-5-4/ranking",
        json={
            "entries": [
                {
                    "position": 1,
                    "rank": 1,
                    "tied_with_above": False,
                    "candidate_ref": {"kind": "claude", "candidate_id": 78},
                }
            ],
            "notes": None,
        },
        headers={**writable_headers, "If-Match": "0"},
    )
    assert put.status_code == 200, put.text

    expected = [
        "SBLGNT",
        "Byzantine",
        "BSB (neighbour context)",
    ]
    body = client.get("/api/v1/gsv/5?format=json").json()
    by_id = {s["sentence_id"]: s for s in body["sentences"]}
    provenance = by_id["mat-5-4"]["provenance"]
    assert provenance["kind"] == "claude"
    assert provenance["sources_seen"] == expected

    markdown = client.get("/api/v1/gsv/5?format=markdown").text
    footnote_line = next(
        line for line in markdown.splitlines() if line.startswith("[^mat-5-4]:")
    )
    for label in expected:
        assert label in footnote_line
