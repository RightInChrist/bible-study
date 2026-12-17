"""Read-only orphan-set preflight tests (plan §4D-ii/iii)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

from api.admin.alignment import RangeBounds
from api.admin.orphans import compute_orphan_set, load_fixture_stage
from api.db.connection import open_connection
from api.tests.support import mutate_verse_terminator


_TABLES = (
    "sentences",
    "words",
    "red_letter_source_ranges",
    "red_letter_overlays",
    "claude_candidates",
    "source_snapshots",
    "rankings",
    "ranking_entries",
    "tie_break_decisions",
    "hidden_combos",
    "generation_runs",
    "generation_run_items",
    "sentence_text_changes",
    "fixture_version",
)


def _seed_candidate(
    db_path: Path, *, sentence_id: str, candidate_id: int, source_set_id: str = "SBLGNT_ONLY"
) -> None:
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
                source_set_id,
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
                source_set_id,
                "test+model",
                "2026-05-01T00:00:00Z",
                "candidate text for orphan set tests",
                f"snap-{candidate_id}",
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_ranking(db_path: Path, sentence_id: str) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO rankings (sentence_id, notes, status, version, updated_at)
            VALUES (?, NULL, 'partial', 1, '2026-05-05T00:00:00Z')
            """,
            (sentence_id,),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_overlay(
    db_path: Path,
    *,
    overlay_id: int,
    parent_overlay_id: int | None,
    source_range_id: int | None,
    operation: str,
    bounds: tuple[str, int, str, int] | None,
    rejected: bool,
    version: int,
) -> None:
    start_sid, start_off, end_sid, end_off = bounds if bounds else (None, None, None, None)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO red_letter_overlays (
                overlay_id, parent_overlay_id, source_range_id, operation,
                start_sentence_id, start_word_offset, end_sentence_id,
                end_word_offset, rejected, origin, created_at, version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'manual',
                      '2026-05-06T00:00:00Z', ?)
            """,
            (
                overlay_id,
                parent_overlay_id,
                source_range_id,
                operation,
                start_sid,
                start_off,
                end_sid,
                end_off,
                1 if rejected else 0,
                version,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _word_count(db_path: Path, sentence_id: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(
            conn.execute(
                "SELECT word_count FROM sentences WHERE sentence_id = ?",
                (sentence_id,),
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _range_id(db_path: Path, range_key: str) -> int:
    conn = sqlite3.connect(db_path)
    try:
        return int(
            conn.execute(
                "SELECT source_range_id FROM red_letter_source_ranges WHERE range_key = ?",
                (range_key,),
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _sentence_id_for_verse(db_path: Path, chapter: int, verse: int) -> str:
    conn = sqlite3.connect(db_path)
    try:
        return str(
            conn.execute(
                """
                SELECT sentence_id FROM sentences
                WHERE start_chapter = ? AND start_verse = ?
                ORDER BY ordinal_in_chapter LIMIT 1
                """,
                (chapter, verse),
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _db_state(db_path: Path) -> dict[str, str]:
    conn = sqlite3.connect(db_path)
    try:
        state: dict[str, str] = {}
        for table in _TABLES:
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            state[table] = "\n".join(
                sorted("|".join(repr(v) for v in row) for row in rows)
            )
        return state
    finally:
        conn.close()


def _rewrite_red_letter_fixture(project_root: Path, payload: dict[str, object]) -> None:
    fixture_path = project_root / "fixtures" / "red_letters" / "matthew.json"
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    fixture_path.write_text(text, encoding="utf-8")
    new_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
    manifest_path = project_root / "fixtures" / "manifest.json"
    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest_payload["files"]:
        if entry["name"] == "red-letters-matthew":
            entry["sha256"] = new_sha
            break
    else:
        raise AssertionError("red-letters-matthew missing from manifest")
    manifest_path.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def test_p12_orphan_set_reports_resegmented_and_remapped_duplicate_text(
    p12_imported_db: Path, project_root: Path
) -> None:
    _seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=101)
    _seed_candidate(p12_imported_db, sentence_id="mat-13-9", candidate_id=102)

    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()

    by_id = {o.sentence_id_old: o for o in orphan_set.orphan_sentences}
    assert set(by_id) == {"mat-13-2", "mat-13-9"}
    assert orphan_set.total == 2

    resegmented = by_id["mat-13-2"]
    assert resegmented.reason == "sentence_resegmented"
    assert resegmented.aligned_old == ("mat-13-1", "mat-13-2")
    assert resegmented.aligned_new == ("mat-13-1",)
    assert resegmented.suggested_target == "mat-13-1"
    assert resegmented.alternatives == ()
    assert len(resegmented.new_texts) == 1
    assert resegmented.dependents.candidates[0].candidate_id == 101

    duplicate = by_id["mat-13-9"]
    assert duplicate.reason == "sentence_id_remapped"
    assert duplicate.aligned_old == ("mat-13-9",)
    assert duplicate.aligned_new == ("mat-13-8",)
    assert duplicate.suggested_target == "mat-13-8"
    assert duplicate.suggested_target not in {"mat-13-65", "mat-11-24"}


def test_chapter_bundle_snapshot_is_never_a_dependent(
    p12_imported_db: Path, project_root: Path
) -> None:
    conn = sqlite3.connect(p12_imported_db)
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES ('chapter-bundle-13', 'mat-13-1', 'CHAPTER_BUNDLE',
                      'fix-test', 'literal-v1', '{}', 2, 'v1',
                      '2026-05-01T00:00:00Z')
            """
        )
        conn.commit()
    finally:
        conn.close()

    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert orphan_set.orphan_sentences == ()
    assert orphan_set.fingerprint

    conn = sqlite3.connect(p12_imported_db)
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES ('per-sentence-13-1', 'mat-13-1', 'SBLGNT_ONLY',
                      'fix-test', 'literal-v1', '{}', 2, 'v1',
                      '2026-05-01T00:00:00Z')
            """
        )
        conn.commit()
    finally:
        conn.close()

    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert [o.sentence_id_old for o in orphan_set.orphan_sentences] == ["mat-13-1"]
    assert orphan_set.orphan_sentences[0].dependents.snapshot_count == 1


def test_orphan_set_writes_nothing(
    p12_imported_db: Path, project_root: Path
) -> None:
    _seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=201)
    before = _db_state(p12_imported_db)
    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()
    assert orphan_set.orphan_sentences
    assert _db_state(p12_imported_db) == before


def test_overlay_bounds_rewritten_for_chained_overlay_and_range_one_chain(
    p12_imported_db: Path, project_root: Path
) -> None:
    old_13_79_wc = _word_count(p12_imported_db, "mat-13-79")
    _seed_overlay(
        p12_imported_db,
        overlay_id=7,
        parent_overlay_id=None,
        source_range_id=None,
        operation="create",
        bounds=("mat-13-3", 1, "mat-13-79", old_13_79_wc),
        rejected=False,
        version=1,
    )
    range_one_id = _range_id(p12_imported_db, "sermon-on-the-mount")
    old_7_27_wc = _word_count(p12_imported_db, "mat-7-27")
    _seed_overlay(
        p12_imported_db,
        overlay_id=3,
        parent_overlay_id=None,
        source_range_id=range_one_id,
        operation="reject",
        bounds=None,
        rejected=True,
        version=1,
    )
    _seed_overlay(
        p12_imported_db,
        overlay_id=5,
        parent_overlay_id=3,
        source_range_id=range_one_id,
        operation="create",
        bounds=("mat-5-3", 1, "mat-7-27", old_7_27_wc),
        rejected=False,
        version=2,
    )

    stage = load_fixture_stage(project_root)
    new_by_id = {s.sentence_id: s for s in stage.sentences}
    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()

    rewrites = [
        r
        for r in orphan_set.overlay_bounds_rewritten
        if r.overlay_id == 7
    ]
    assert len(rewrites) == 1
    rewrite = rewrites[0]
    assert rewrite.row_kind == "overlay"
    assert rewrite.new_bounds == RangeBounds(
        "mat-13-2",
        1,
        "mat-13-78",
        new_by_id["mat-13-78"].word_count,
    )
    assert not any(
        r.overlay_id in (3, 5) for r in orphan_set.overlay_bounds_rewritten
    )
    assert orphan_set.orphan_ranges == ()
    assert orphan_set.emptied_ranges == ()


def test_cosmetic_change_on_ranked_sentence_is_not_orphan(
    imported_db: Path, project_root: Path
) -> None:
    sentence_id = _sentence_id_for_verse(imported_db, 5, 3)
    _seed_ranking(imported_db, sentence_id)

    conn = sqlite3.connect(imported_db)
    try:
        old_text = str(
            conn.execute(
                "SELECT text_sblgnt FROM sentences WHERE sentence_id = ?",
                (sentence_id,),
            ).fetchone()[0]
        )
    finally:
        conn.close()
    mutate_verse_terminator(project_root, "5:3 ", ";")

    conn = open_connection(imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()

    assert orphan_set.orphan_sentences == ()
    assert len(orphan_set.cosmetic_changes) == 1
    change = orphan_set.cosmetic_changes[0]
    assert change.sentence_id == sentence_id
    assert change.sentence_id_old == sentence_id
    assert change.old_text == old_text
    assert change.new_text == old_text[:-1] + ";"


def test_orphan_ranges_report_changed_and_removed_keys(
    p12_imported_db: Path, project_root: Path
) -> None:
    range_one_id = _range_id(p12_imported_db, "sermon-on-the-mount")
    conn = sqlite3.connect(p12_imported_db)
    try:
        old_row = conn.execute(
            """
            SELECT start_sentence_id, start_word_offset,
                   end_sentence_id, end_word_offset
            FROM red_letter_source_ranges WHERE source_range_id = ?
            """,
            (range_one_id,),
        ).fetchone()
    finally:
        conn.close()
    assert old_row is not None
    old_bounds = RangeBounds(
        str(old_row[0]), int(old_row[1]), str(old_row[2]), int(old_row[3])
    )
    _seed_overlay(
        p12_imported_db,
        overlay_id=11,
        parent_overlay_id=None,
        source_range_id=range_one_id,
        operation="create",
        bounds=(
            old_bounds.start_sentence_id,
            old_bounds.start_word_offset,
            old_bounds.end_sentence_id,
            old_bounds.end_word_offset,
        ),
        rejected=False,
        version=1,
    )
    come_id = _range_id(p12_imported_db, "come-to-me")
    _seed_overlay(
        p12_imported_db,
        overlay_id=12,
        parent_overlay_id=None,
        source_range_id=come_id,
        operation="reject",
        bounds=None,
        rejected=True,
        version=1,
    )

    fixture_path = project_root / "fixtures" / "red_letters" / "matthew.json"
    payload = json.loads(fixture_path.read_text(encoding="utf-8"))
    payload["ranges"] = [payload["ranges"][0]]
    payload["ranges"][0]["end_verse"] = 28
    _rewrite_red_letter_fixture(project_root, payload)

    stage = load_fixture_stage(project_root)
    new_bounds = stage.range_bounds["sermon-on-the-mount"]
    assert new_bounds.end_sentence_id != old_bounds.end_sentence_id

    conn = open_connection(p12_imported_db)
    try:
        orphan_set = compute_orphan_set(conn, project_root)
    finally:
        conn.close()

    by_key = {r.range_key: r for r in orphan_set.orphan_ranges}
    assert set(by_key) == {"sermon-on-the-mount", "come-to-me"}
    changed = by_key["sermon-on-the-mount"]
    assert changed.reason == "source_range_changed"
    assert changed.head_overlay_id == 11
    assert changed.head_rejected is False
    assert changed.old_bounds == old_bounds
    assert changed.new_bounds == new_bounds

    removed = by_key["come-to-me"]
    assert removed.reason == "source_range_removed"
    assert removed.new_bounds is None
    assert removed.head_overlay_id == 12
    assert removed.head_rejected is True


def test_fingerprint_is_deterministic_and_tracks_dependent_changes(
    p12_imported_db: Path, project_root: Path
) -> None:
    conn = open_connection(p12_imported_db)
    try:
        baseline = compute_orphan_set(conn, project_root).fingerprint
        repeated = compute_orphan_set(conn, project_root).fingerprint
    finally:
        conn.close()
    assert baseline == repeated

    _seed_candidate(p12_imported_db, sentence_id="mat-13-2", candidate_id=301)
    conn = open_connection(p12_imported_db)
    try:
        with_candidate = compute_orphan_set(conn, project_root).fingerprint
    finally:
        conn.close()
    assert with_candidate != baseline

    _seed_ranking(p12_imported_db, "mat-13-3")
    conn = open_connection(p12_imported_db)
    try:
        with_ranking = compute_orphan_set(conn, project_root).fingerprint
    finally:
        conn.close()
    assert with_ranking != with_candidate

    conn = sqlite3.connect(p12_imported_db)
    try:
        conn.execute(
            "DELETE FROM rankings WHERE sentence_id = ?", ("mat-13-3",)
        )
        conn.execute(
            "DELETE FROM claude_candidates WHERE candidate_id = ?", (301,)
        )
        conn.execute(
            "DELETE FROM source_snapshots WHERE snapshot_hash = ?", ("snap-301",)
        )
        conn.commit()
    finally:
        conn.close()
    conn = open_connection(p12_imported_db)
    try:
        removed = compute_orphan_set(conn, project_root).fingerprint
    finally:
        conn.close()
    assert removed == baseline
