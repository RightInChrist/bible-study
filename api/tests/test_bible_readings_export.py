from __future__ import annotations

import hashlib
import json
import sqlite3
import unicodedata
from pathlib import Path

from api.tests.readings_support import read_json, sha256_hex, snapshot_tree
from bible_readings.cli import main
from bible_readings.export import export_legacy
from bible_readings.ids import legacy_reading_id, recipe_id
from bible_readings.schema import Recipe
from bible_readings.validate import validate


_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _seed_candidate(
    db_path: Path,
    *,
    candidate_id: int,
    sentence_id: str,
    prompt_version: str,
    source_set_id: str,
    model: str,
    generated_at: str,
    candidate_text: str,
    payload_json: str,
    latency_ms: int | None,
) -> None:
    snapshot_hash = f"snap-{candidate_id}"
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, ?, 'old-fixture', ?, ?, ?, 'v2', ?)
            """,
            (
                snapshot_hash,
                sentence_id,
                source_set_id,
                prompt_version,
                payload_json,
                len(payload_json.encode("utf-8")),
                generated_at,
            ),
        )
        conn.execute(
            """
            INSERT INTO claude_candidates (
                candidate_id, sentence_id, style_prompt_version, source_set_id,
                model, generated_at, candidate_text, source_snapshot_hash,
                hidden_bool, latency_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                candidate_id,
                sentence_id,
                prompt_version,
                source_set_id,
                model,
                generated_at,
                candidate_text,
                snapshot_hash,
                latency_ms,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _sentence(db_path: Path, sentence_id: str) -> sqlite3.Row:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM sentences WHERE sentence_id = ?", (sentence_id,)
        ).fetchone()
        assert row is not None
        return row
    finally:
        conn.close()


def test_export_legacy_round_trip_and_idempotent(
    imported_db: Path, tmp_path: Path
) -> None:
    conn = sqlite3.connect(str(imported_db))
    try:
        sentence_rows = conn.execute(
            "SELECT sentence_id FROM sentences ORDER BY chapter, ordinal_in_chapter LIMIT 2"
        ).fetchall()
        fixture_version = conn.execute(
            "SELECT manifest_hash FROM fixture_version WHERE id = 1"
        ).fetchone()[0]
    finally:
        conn.close()
    s1, s2 = (str(row[0]) for row in sentence_rows)

    structured_1 = json.dumps(
        {
            "english": "Blessed are the poor in spirit.",
            "underlying_hypothesis": "Aramaic: tubayhon le-'anwe ruhah",
            "cultural_notes": "An honour claim, not a moral compliment.",
            "intertexts": [
                {"reference": "Isaiah 61:1", "type": "allusion", "note": "good news to the poor"}
            ],
            "audience": "Disciples and the crowd",
            "pragmatic_act": "Declaring God's favour",
            "confidence": "High",
        },
        ensure_ascii=False,
    )
    structured_2 = json.dumps(
        {
            "english": "Blessed are the poor in spirit, indeed.",
            "underlying_hypothesis": "A second hypothesis",
            "cultural_notes": "Second notes",
            "audience": "Crowd",
            "pragmatic_act": "Blessing",
            "confidence": "Medium",
        },
        ensure_ascii=False,
    )
    payload_1 = '{"sentence_id":"' + s1 + '","sblgnt":"with spaces  kept"}'
    payload_2 = '{"sentence_id":"' + s1 + '","other":true}'
    payload_3 = '{"sentence_id":"' + s2 + '"}'
    payload_4 = '{"sentence_id":"' + s2 + '","note":"plain"}'
    payload_5 = '{"sentence_id":"' + s2 + '","note":"plain two"}'

    _seed_candidate(
        imported_db,
        candidate_id=1,
        sentence_id=s1,
        prompt_version="first-century-jewish-v1",
        source_set_id="BOTH_GREEK",
        model="claude-opus-4-7+xhigh",
        generated_at="2026-05-03T16:30:00.123456Z",
        candidate_text=structured_1,
        payload_json=payload_1,
        latency_ms=3210,
    )
    _seed_candidate(
        imported_db,
        candidate_id=2,
        sentence_id=s1,
        prompt_version="first-century-jewish-v1",
        source_set_id="BOTH_GREEK",
        model="claude-opus-4-7+xhigh",
        generated_at="2026-05-03T16:40:00Z",
        candidate_text=structured_2,
        payload_json=payload_2,
        latency_ms=4000,
    )
    _seed_candidate(
        imported_db,
        candidate_id=3,
        sentence_id=s2,
        prompt_version="first-century-jewish-v1",
        source_set_id="BOTH_GREEK",
        model="claude-opus-4-7+medium",
        generated_at="2026-05-03T17:30:00+00:00",
        candidate_text=structured_2,
        payload_json=payload_3,
        latency_ms=None,
    )
    _seed_candidate(
        imported_db,
        candidate_id=4,
        sentence_id=s2,
        prompt_version="literal-v1",
        source_set_id="SBLGNT_ONLY",
        model="claude-sonnet-5-5+high",
        generated_at="2026-05-03T18:00:00Z",
        candidate_text="A literal wooden sentence.",
        payload_json=payload_4,
        latency_ms=100,
    )
    _seed_candidate(
        imported_db,
        candidate_id=5,
        sentence_id=s2,
        prompt_version="literal-v1",
        source_set_id="SBLGNT_ONLY",
        model="claude-sonnet-5-5+high",
        generated_at="2026-05-03T18:05:00Z",
        candidate_text="Another literal sentence.",
        payload_json=payload_5,
        latency_ms=200,
    )

    root = tmp_path / "readings-root"
    result = export_legacy(imported_db, root)
    assert result.exported == 5
    assert validate(root) == []

    rows = {
        1: (s1, structured_1, payload_1),
        2: (s1, structured_2, payload_2),
        3: (s2, structured_2, payload_3),
        4: (s2, "A literal wooden sentence.", payload_4),
        5: (s2, "Another literal sentence.", payload_5),
    }
    for candidate_id, (sentence_id, candidate_text, payload_json) in rows.items():
        sentence = _sentence(imported_db, sentence_id)
        reading_id = legacy_reading_id(
            {
                1: "2026-05-03T16:30:00.123456Z",
                2: "2026-05-03T16:40:00Z",
                3: "2026-05-03T17:30:00+00:00",
                4: "2026-05-03T18:00:00Z",
                5: "2026-05-03T18:05:00Z",
            }[candidate_id],
            candidate_id,
        )
        reading_dir = (
            root
            / "data"
            / str(int(sentence["chapter"]))
            / sentence_id
            / reading_id
        )
        reading = read_json(reading_dir / "reading.json")
        run = read_json(reading_dir / "run.json")
        source_bytes = (reading_dir / "source.json").read_bytes()

        assert reading["schema"] == 1
        assert reading["legacy_candidate_id"] == candidate_id
        assert source_bytes == payload_json.encode("utf-8")
        assert source_bytes.decode("utf-8") == payload_json

        if candidate_text.startswith("{"):
            parsed = json.loads(candidate_text)
            assert reading["english"] == parsed["english"]
            assert [n["label"] for n in reading["notes"]] == [
                "Underlying-language hypothesis",
                "Cultural notes",
                "Audience",
                "Pragmatic act",
                "Confidence",
            ]
            assert [n["text"] for n in reading["notes"]] == [
                parsed["underlying_hypothesis"],
                parsed["cultural_notes"],
                parsed["audience"],
                parsed["pragmatic_act"],
                parsed["confidence"],
            ]
            assert reading["intertexts"] == parsed.get("intertexts", [])
        else:
            assert reading["english"] == candidate_text
            assert reading.get("notes", []) == []

        expected_model, expected_effort = {
            1: ("claude-opus-4-7", "xhigh"),
            2: ("claude-opus-4-7", "xhigh"),
            3: ("claude-opus-4-7", "medium"),
            4: ("claude-sonnet-5-5", "high"),
            5: ("claude-sonnet-5-5", "high"),
        }[candidate_id]
        expected_generated_at = {
            1: "2026-05-03T16:30:00.123456Z",
            2: "2026-05-03T16:40:00Z",
            3: "2026-05-03T17:30:00+00:00",
            4: "2026-05-03T18:00:00Z",
            5: "2026-05-03T18:05:00Z",
        }[candidate_id]
        assert run["harness"] == "claude-code"
        assert run["model_requested"] == expected_model
        assert run["model_reported"] == expected_model
        assert run["effort"] == expected_effort
        assert run["generated_at"] == expected_generated_at
        assert run.get("latency_ms") == {
            1: 3210,
            2: 4000,
            3: None,
            4: 100,
            5: 200,
        }[candidate_id]
        assert run["match_key"] == {
            "sentence_id": sentence_id,
            "verse_range": {
                "start_chapter": int(sentence["start_chapter"]),
                "start_verse": int(sentence["start_verse"]),
                "end_chapter": int(sentence["end_chapter"]),
                "end_verse": int(sentence["end_verse"]),
            },
            "text_sblgnt": unicodedata.normalize("NFC", sentence["text_sblgnt"]),
            "fixture_version": fixture_version,
        }
        assert run["source_sha256"] == sha256_hex(source_bytes)

        recipe_path = root / "recipes" / f"{run['recipe_id']}.json"
        recipe = Recipe.model_validate_json(recipe_path.read_text(encoding="utf-8"))
        assert recipe_id(recipe) == run["recipe_id"]
        assert recipe.harness == "claude-code"
        assert recipe.model == expected_model
        assert recipe.effort == expected_effort
        assert recipe.listener is None
        assert run["prompt_sha256"] == recipe.prompt_sha256

    # One recipe per distinct (prompt version, source set, model), prompts copied exactly.
    recipe_files = sorted((root / "recipes").glob("*.json"))
    assert len(recipe_files) == 3
    recipes = [
        Recipe.model_validate_json(path.read_text(encoding="utf-8"))
        for path in recipe_files
    ]
    assert sorted(
        (r.prompt_id, r.source_set_id, r.model, r.effort) for r in recipes
    ) == sorted(
        [
            ("first-century-jewish-v1", "BOTH_GREEK", "claude-opus-4-7", "xhigh"),
            ("first-century-jewish-v1", "BOTH_GREEK", "claude-opus-4-7", "medium"),
            ("literal-v1", "SBLGNT_ONLY", "claude-sonnet-5-5", "high"),
        ]
    )
    assert sorted(p.name for p in (root / "prompts").iterdir()) == [
        "first-century-jewish-v1.md",
        "literal-v1.md",
    ]
    for recipe in recipes:
        fixture_prompt = (
            _PROJECT_ROOT / "fixtures" / "prompts" / f"{recipe.prompt_id}.md"
        ).read_bytes()
        copied = (root / "prompts" / f"{recipe.prompt_id}.md").read_bytes()
        assert copied == fixture_prompt
        assert recipe.prompt_sha256 == hashlib.sha256(fixture_prompt).hexdigest()

    before = snapshot_tree(root)
    second = export_legacy(imported_db, root)
    assert second.exported == 0
    assert second.skipped == 5
    assert snapshot_tree(root) == before

    assert main(["export-legacy", "--db", str(imported_db), "--from", str(root)]) == 0
    assert snapshot_tree(root) == before
