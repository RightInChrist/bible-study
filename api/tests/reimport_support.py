"""Test helpers for the part-2 reimport tests (slice D, plan §4D)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Iterable, Mapping


def full_db_dump(db_path: Path) -> dict[str, list[tuple[object, ...]]]:
    """Deterministic full dump of every user table in the database."""
    conn = sqlite3.connect(db_path)
    try:
        tables = [
            str(row[0])
            for row in conn.execute(
                """
                SELECT name FROM sqlite_master
                WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
                ORDER BY name
                """
            ).fetchall()
        ]
        dump: dict[str, list[tuple[object, ...]]] = {}
        for table in tables:
            rows = [
                tuple(row)
                for row in conn.execute(f'SELECT * FROM "{table}"').fetchall()
            ]
            dump[table] = sorted(rows, key=lambda values: repr(values))
        return dump
    finally:
        conn.close()


def rewrite_red_letter_fixture(project_root: Path, payload: Mapping[str, Any]) -> None:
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


def red_letter_fixture_payload(project_root: Path) -> dict[str, Any]:
    return json.loads(
        (project_root / "fixtures" / "red_letters" / "matthew.json").read_text(
            encoding="utf-8"
        )
    )


def remove_sblgnt_verse_line(project_root: Path, verse_prefix: str) -> None:
    sblgnt = project_root / "fixtures" / "sblgnt" / "matthew.txt"
    original = sblgnt.read_text(encoding="utf-8")
    lines = original.split("\n")
    kept = [line for line in lines if not line.strip().startswith(verse_prefix)]
    new_text = "\n".join(kept)
    assert new_text != original, f"verse line {verse_prefix!r} not found"
    sblgnt.write_text(new_text, encoding="utf-8")
    new_sha = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
    manifest_path = project_root / "fixtures" / "manifest.json"
    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest_payload["files"]:
        if entry["name"] == "sblgnt-matthew":
            entry["sha256"] = new_sha
            break
    else:
        raise AssertionError("sblgnt-matthew missing from manifest")
    manifest_path.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def seed_candidate(
    db_path: Path,
    *,
    sentence_id: str,
    candidate_id: int,
    source_set_id: str = "SBLGNT_ONLY",
) -> str:
    snapshot_hash = f"snap-{candidate_id}"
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
                snapshot_hash,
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
                f"candidate text {candidate_id}",
                snapshot_hash,
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return snapshot_hash


def seed_chapter_bundle_snapshot(
    db_path: Path, *, sentence_id: str, snapshot_hash: str
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, 'CHAPTER_BUNDLE', 'fix-test', 'chapter-summary-v1',
                      '{}', 2, 'v1', '2026-05-01T00:00:00Z')
            """,
            (snapshot_hash, sentence_id),
        )
        conn.commit()
    finally:
        conn.close()


def seed_chapter_summary(
    db_path: Path, *, snapshot_hash: str, chapter: int = 13
) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO chapter_summaries (
                chapter, prompt_version, source_set_id, model,
                source_snapshot_hash, summary_text, generated_at,
                run_id, candidate_ids_consulted, hidden_bool
            ) VALUES (?, 'chapter-summary-v1', 'CHAPTER_BUNDLE', 'test+model',
                      ?, 'summary text', '2026-05-01T00:00:00Z', NULL, '[]', 0)
            """,
            (chapter, snapshot_hash),
        )
        summary_id = int(cur.lastrowid or 0)
        conn.commit()
        return summary_id
    finally:
        conn.close()


def seed_ranking(db_path: Path, sentence_id: str) -> None:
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


def seed_ranking_entry(
    db_path: Path,
    *,
    sentence_id: str,
    position: int,
    rank: int,
    candidate_kind: str,
    translation_name: str | None = None,
    translation_verse_range: str | None = None,
    claude_candidate_id: int | None = None,
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO ranking_entries (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range, claude_candidate_id
            ) VALUES (?, ?, ?, 0, ?, ?, ?, ?)
            """,
            (
                sentence_id,
                position,
                rank,
                candidate_kind,
                translation_name,
                translation_verse_range,
                claude_candidate_id,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def seed_tie_break(
    db_path: Path,
    *,
    sentence_id: str,
    resolved_at: str,
    winner_kind: str,
    winner_translation_name: str | None = None,
    winner_translation_verse_range: str | None = None,
    winner_claude_candidate_id: int | None = None,
    winner_reading_id: str | None = None,
    tied_against_json: str = "[]",
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO tie_break_decisions (
                sentence_id, resolved_at, winner_kind,
                winner_translation_name, winner_translation_verse_range,
                winner_claude_candidate_id, winner_reading_id,
                tied_against_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sentence_id,
                resolved_at,
                winner_kind,
                winner_translation_name,
                winner_translation_verse_range,
                winner_claude_candidate_id,
                winner_reading_id,
                tied_against_json,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def seed_hidden_combo(
    db_path: Path,
    *,
    sentence_id: str,
    style_prompt_version: str = "literal-v1",
    source_set_id: str = "SBLGNT_ONLY",
    model: str = "test+model",
    hidden_at: str = "2026-05-05T00:00:00Z",
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO hidden_combos (
                sentence_id, style_prompt_version, source_set_id, model,
                hidden_at, version
            ) VALUES (?, ?, ?, ?, ?, 1)
            """,
            (sentence_id, style_prompt_version, source_set_id, model, hidden_at),
        )
        conn.commit()
    finally:
        conn.close()


def seed_completed_run_item(
    db_path: Path,
    *,
    run_id: str,
    sentence_id: str,
    candidate_id: int,
    status: str = "completed",
) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO generation_runs (
                run_id, status, scope_json, style_prompt_version,
                source_set_id, model, estimated_worktree_count, created_at
            ) VALUES (?, ?, '{}', 'literal-v1', 'SBLGNT_ONLY', 'test+model',
                      1, '2026-05-03T00:00:00Z')
            """,
            (run_id, status),
        )
        conn.execute(
            """
            INSERT INTO generation_run_items (
                run_id, ordinal, sentence_id, chapter, status, candidate_id,
                error_code, error_message, started_at, completed_at
            ) VALUES (?, 1, ?, NULL, 'completed', ?, NULL, NULL,
                      '2026-05-03T00:00:00Z', '2026-05-03T00:01:00Z')
            """,
            (run_id, sentence_id, candidate_id),
        )
        conn.commit()
    finally:
        conn.close()


def seed_source_range(
    db_path: Path,
    *,
    range_key: str,
    start_sentence_id: str,
    start_word_offset: int,
    end_sentence_id: str,
    end_word_offset: int,
    origin: str = "manual",
    note: str | None = None,
    imported_at: str = "2026-05-01T00:00:00Z",
) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO red_letter_source_ranges (
                start_sentence_id, start_word_offset, end_sentence_id,
                end_word_offset, origin, note, imported_at, range_key
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                start_sentence_id,
                start_word_offset,
                end_sentence_id,
                end_word_offset,
                origin,
                note,
                imported_at,
                range_key,
            ),
        )
        source_range_id = int(cur.lastrowid or 0)
        conn.commit()
        return source_range_id
    finally:
        conn.close()


def seed_sentence_text_change(
    db_path: Path,
    *,
    sentence_id: str,
    kind: str = "cosmetic",
    old_text: str = "old greek",
    new_text: str = "new greek",
    fixture_version: str = "fix-test",
    recorded_at: str = "2026-05-01T00:00:00Z",
) -> int:
    conn = sqlite3.connect(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO sentence_text_changes (
                sentence_id, kind, old_text, new_text, fixture_version,
                recorded_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                sentence_id,
                kind,
                old_text,
                new_text,
                fixture_version,
                recorded_at,
            ),
        )
        change_id = int(cur.lastrowid or 0)
        conn.commit()
        return change_id
    finally:
        conn.close()


def seed_overlay(
    db_path: Path,
    *,
    overlay_id: int,
    parent_overlay_id: int | None,
    source_range_id: int | None,
    operation: str,
    bounds: tuple[str, int, str, int] | None,
    rejected: bool,
    version: int,
    origin: str = "manual",
) -> None:
    start_sid, start_off, end_sid, end_off = (
        bounds if bounds else (None, None, None, None)
    )
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO red_letter_overlays (
                overlay_id, parent_overlay_id, source_range_id, operation,
                start_sentence_id, start_word_offset, end_sentence_id,
                end_word_offset, rejected, origin, created_at, version
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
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
                origin,
                version,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def range_id(db_path: Path, range_key: str) -> int:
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


def word_count(db_path: Path, sentence_id: str) -> int:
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


def fetch_all(
    db_path: Path, sql: str, params: Iterable[object] = ()
) -> list[tuple[object, ...]]:
    conn = sqlite3.connect(db_path)
    try:
        return [tuple(row) for row in conn.execute(sql, tuple(params)).fetchall()]
    finally:
        conn.close()


def backup_files(db_path: Path) -> list[Path]:
    directory = db_path.parent / "backups"
    if not directory.exists():
        return []
    return sorted(directory.glob("*.db"))


def sentence_id_for_verse(db_path: Path, chapter: int, verse: int) -> str:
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


def replace_in_sblgnt_line(
    project_root: Path, verse_prefix: str, old: str, new: str
) -> None:
    sblgnt = project_root / "fixtures" / "sblgnt" / "matthew.txt"
    original = sblgnt.read_text(encoding="utf-8")
    lines = original.split("\n")
    for idx, line in enumerate(lines):
        stripped = line.rstrip()
        if stripped.startswith(verse_prefix):
            assert old in stripped, f"{old!r} not in verse line {verse_prefix!r}"
            lines[idx] = stripped.replace(old, new, 1)
            break
    else:
        raise AssertionError(f"verse line {verse_prefix!r} not found")
    new_text = "\n".join(lines)
    assert new_text != original
    sblgnt.write_text(new_text, encoding="utf-8")
    new_sha = hashlib.sha256(new_text.encode("utf-8")).hexdigest()
    manifest_path = project_root / "fixtures" / "manifest.json"
    manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    for entry in manifest_payload["files"]:
        if entry["name"] == "sblgnt-matthew":
            entry["sha256"] = new_sha
            break
    else:
        raise AssertionError("sblgnt-matthew missing from manifest")
    manifest_path.write_text(
        json.dumps(manifest_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
