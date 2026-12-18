"""Red-letter parity across every read path, plus the synthetic chain version.

Section 4A invariant: for every sentence, the reader's ``is_red_letter``,
the GSV's ``is_red_letter``, the per-sentence bundle's context flag,
chapter-bundle membership and run-scope membership all agree with the
canonical effective set.
"""
from __future__ import annotations

from fastapi.testclient import TestClient


def test_chapter_overlays_fresh_import_returns_synthetic_version_zero(
    client: TestClient,
) -> None:
    """C10: a fresh import has only synthetic ``overlay_id=0`` chains, whose
    documented version sentinel is 0. The response schema must accept it."""
    response = client.get("/api/v1/red-letter/chapter/11/overlays")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["chains"], "chapter 11 should have the Mt 11:28-30 source range"
    heads = [chain["head"] for chain in body["chains"]]
    assert all(head["version"] == 0 for head in heads), heads
    assert all(head["overlay_id"] == 0 for head in heads), heads
import sqlite3

import pytest

from api.claude.sources import build_chapter_bundle, resolve_source_bundle
from api.db.connection import open_connection
from api.gsv.service import compile_chapter_gsv, compute_coverage
from api.red_letter.effective import effective_red_letter_set
from api.runs.runner import _expand_scope
from api.runs.schemas import AllUnrankedRedLetterScope
from api.sentences.service import list_sentences_in_chapter


_STATES = (
    "fresh_import",
    "manual_mark_ch8",
    "reject_range_1",
    "reject_then_restore_range_1",
    "unmark_one_sentence",
)


def _range_id(conn: sqlite3.Connection, ordinal: int) -> int:
    row = conn.execute(
        "SELECT source_range_id FROM red_letter_source_ranges "
        "ORDER BY source_range_id LIMIT 1 OFFSET ?",
        (ordinal,),
    ).fetchone()
    assert row is not None
    return int(row["source_range_id"])


def _sentences_in_range(
    conn: sqlite3.Connection, source_range_id: int
) -> list[sqlite3.Row]:
    bounds = conn.execute(
        "SELECT start_sentence_id, end_sentence_id FROM red_letter_source_ranges "
        "WHERE source_range_id = ?",
        (source_range_id,),
    ).fetchone()
    assert bounds is not None
    start = conn.execute(
        "SELECT chapter, ordinal_in_chapter FROM sentences WHERE sentence_id = ?",
        (bounds["start_sentence_id"],),
    ).fetchone()
    end = conn.execute(
        "SELECT chapter, ordinal_in_chapter FROM sentences WHERE sentence_id = ?",
        (bounds["end_sentence_id"],),
    ).fetchone()
    return conn.execute(
        """
        SELECT sentence_id, word_count
        FROM sentences
        WHERE (chapter > ? OR (chapter = ? AND ordinal_in_chapter >= ?))
          AND (chapter < ? OR (chapter = ? AND ordinal_in_chapter <= ?))
        ORDER BY chapter, ordinal_in_chapter
        """,
        (
            start["chapter"],
            start["chapter"],
            start["ordinal_in_chapter"],
            end["chapter"],
            end["chapter"],
            end["ordinal_in_chapter"],
        ),
    ).fetchall()


def _apply_state(
    state: str,
    *,
    client: TestClient,
    db_path,
    headers: dict[str, str],
) -> dict[str, str]:
    """Mutate the fresh import into one of the five parity states."""
    if state == "fresh_import":
        return {}
    if state == "manual_mark_ch8":
        response = client.post(
            "/api/v1/red-letter/mark",
            json={"chapter": 8, "start_verse": 26, "end_verse": 26},
            headers=headers,
        )
        assert response.status_code == 200, response.text
        affected = response.json()["affected_sentence_ids"]
        assert affected
        return {"marked": str(affected[0])}
    if state == "reject_range_1":
        conn = open_connection(db_path)
        try:
            range_id = _range_id(conn, 0)
        finally:
            conn.close()
        response = client.post(
            "/api/v1/red-letter/unmark",
            json={"scope": "source_range", "target_id": range_id},
            headers={**headers, "If-Match": "0"},
        )
        assert response.status_code == 200, response.text
        return {}
    if state == "reject_then_restore_range_1":
        conn = open_connection(db_path)
        try:
            range_id = _range_id(conn, 0)
        finally:
            conn.close()
        rejected = client.post(
            "/api/v1/red-letter/unmark",
            json={"scope": "source_range", "target_id": range_id},
            headers={**headers, "If-Match": "0"},
        )
        assert rejected.status_code == 200, rejected.text
        version = rejected.json()["overlay"]["version"]
        restored = client.post(
            "/api/v1/red-letter/restore",
            json={"scope": "source_range", "target_id": range_id},
            headers={**headers, "If-Match": str(version)},
        )
        assert restored.status_code == 200, restored.text
        return {}
    if state == "unmark_one_sentence":
        conn = open_connection(db_path)
        try:
            range_id = _range_id(conn, 0)
            rows = _sentences_in_range(conn, range_id)
            assert len(rows) > 2
            removed = str(rows[0]["sentence_id"])
            kept_start = rows[1]
            kept_end = rows[-1]
            conn.execute("BEGIN")
            try:
                conn.execute(
                    """
                    INSERT INTO red_letter_overlays
                      (parent_overlay_id, source_range_id, operation,
                       start_sentence_id, start_word_offset,
                       end_sentence_id, end_word_offset,
                       rejected, origin, created_at, version)
                    VALUES (NULL, ?, 'retract', ?, 1, ?, ?, 0, 'manual', ?, 1)
                    """,
                    (
                        range_id,
                        kept_start["sentence_id"],
                        kept_end["sentence_id"],
                        int(kept_end["word_count"]),
                        "2026-09-23T00:00:00.000000Z",
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            return {
                "removed": removed,
                "kept": str(kept_start["sentence_id"]),
            }
        finally:
            conn.close()
    raise AssertionError(f"unknown state {state!r}")


@pytest.mark.parametrize("state", _STATES)
def test_red_letter_membership_agrees_across_every_read_path(
    state: str,
    client: TestClient,
    imported_db,
    writable_headers: dict[str, str],
) -> None:
    info = _apply_state(
        state, client=client, db_path=imported_db, headers=writable_headers
    )

    conn = open_connection(imported_db)
    try:
        expected = effective_red_letter_set(conn)
        rows = conn.execute(
            "SELECT sentence_id, chapter FROM sentences "
            "ORDER BY chapter, ordinal_in_chapter"
        ).fetchall()
        ordered_ids = [str(r["sentence_id"]) for r in rows]
        all_ids = set(ordered_ids)
        chapter_of = {str(r["sentence_id"]): int(r["chapter"]) for r in rows}
        assert expected <= all_ids

        # Confirm each state actually changed the effective set as intended.
        if state == "fresh_import":
            assert "mat-5-4" in expected
            assert "mat-8-26" not in expected
        elif state == "manual_mark_ch8":
            assert info["marked"] in expected
        elif state == "reject_range_1":
            assert "mat-5-4" not in expected
        elif state == "reject_then_restore_range_1":
            assert "mat-5-4" in expected
        elif state == "unmark_one_sentence":
            assert info["removed"] not in expected
            assert info["kept"] in expected

        expected_flags = {sid: sid in expected for sid in ordered_ids}

        # Reader list endpoint backing service.
        reader_flags: dict[str, bool] = {}
        for chapter in range(1, 29):
            response = list_sentences_in_chapter(conn, chapter)
            for item in response.sentences:
                reader_flags[item.sentence_id] = item.is_red_letter
        assert reader_flags == expected_flags

        # GSV JSON per chapter.
        gsv_flags: dict[str, bool] = {}
        for chapter in range(1, 29):
            chapter_gsv = compile_chapter_gsv(conn, chapter)
            for item in chapter_gsv.sentences:
                gsv_flags[item.sentence_id] = item.is_red_letter
        assert gsv_flags == expected_flags

        # GSV coverage totals per chapter and repository-wide.
        coverage = compute_coverage(conn)
        per_chapter = {entry.chapter: entry for entry in coverage.per_chapter}
        for chapter in range(1, 29):
            expected_count = sum(
                1 for sid in expected if chapter_of[sid] == chapter
            )
            assert (
                per_chapter[chapter].total_red_letter_sentences == expected_count
            ), f"coverage mismatch in chapter {chapter} for state {state}"
        assert coverage.total_red_letter_sentences == len(expected)

        # Chapter bundle membership (narrative flags + candidate sentence subset).
        bundle_flags: dict[str, bool] = {}
        for chapter in range(1, 29):
            bundle = build_chapter_bundle(
                conn, chapter=chapter, prompt_version="chapter-summary-v1"
            )
            for narrative in bundle.narrative_text:
                bundle_flags[narrative.sentence_id] = narrative.is_red_letter
            for rl in bundle.red_letter_candidates:
                assert rl.sentence_id in expected
        assert bundle_flags == expected_flags

        # Per-sentence bundle adjacent-context flags. Each window radius is 10;
        # stride 10 ensures every focal is also covered as a neighbour.
        n = len(ordered_ids)
        if n <= 21:
            focals = [n // 2]
        else:
            focals = list(range(10, n, 10))
        context_flags: dict[str, bool] = {}
        for index in focals:
            bundle = resolve_source_bundle(
                conn,
                sentence_id=ordered_ids[index],
                source_set_id="BOTH_GREEK",
                prompt_version="first-century-jewish-v1",
                wants_context_window=True,
                context_window_before=10,
                context_window_after=10,
            )
            assert bundle.adjacent_context is not None
            for adjacent in (
                bundle.adjacent_context.before + bundle.adjacent_context.after
            ):
                if adjacent.sentence_id in context_flags:
                    assert context_flags[adjacent.sentence_id] is adjacent.is_red_letter
                context_flags[adjacent.sentence_id] = adjacent.is_red_letter
        assert set(context_flags) == all_ids
        assert context_flags == expected_flags

        # Run-scope membership: all_unranked_red_letter = effective - ranked.
        ranked = {
            str(r["sentence_id"])
            for r in conn.execute("SELECT sentence_id FROM rankings").fetchall()
        }
        expected_scope = expected - ranked
        scope_ids = _expand_scope(conn, AllUnrankedRedLetterScope())
        assert set(scope_ids) == expected_scope
        assert scope_ids == [sid for sid in ordered_ids if sid in expected_scope]
    finally:
        conn.close()
