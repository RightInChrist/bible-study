"""Keyed red-letter fixture and importer range UPSERT behavior (§4D-i)."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from api.importer.manifest import load_manifest, verify_manifest_files
from api.importer.runner import FixtureImportError, import_fixtures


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


def _fixture_payload(project_root: Path) -> dict[str, object]:
    return json.loads(
        (project_root / "fixtures" / "red_letters" / "matthew.json").read_text(
            encoding="utf-8"
        )
    )


def _range_rows(db_path: Path) -> dict[str, tuple[int, str, str, int | None]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT source_range_id, range_key, start_sentence_id,
                   end_sentence_id, retired_at
            FROM red_letter_source_ranges
            ORDER BY source_range_id
            """
        ).fetchall()
        return {
            str(r["range_key"]): (
                int(r["source_range_id"]),
                str(r["start_sentence_id"]),
                str(r["end_sentence_id"]),
                r["retired_at"],
            )
            for r in rows
        }
    finally:
        conn.close()


def _db_snapshot(db_path: Path) -> dict[str, str]:
    conn = sqlite3.connect(db_path)
    try:
        snapshot: dict[str, str] = {}
        for table in (
            "sentences",
            "words",
            "red_letter_source_ranges",
            "red_letter_overlays",
            "fixture_version",
        ):
            rows = conn.execute(f"SELECT * FROM {table}").fetchall()
            lines = sorted("|".join(repr(v) for v in row) for row in rows)
            snapshot[table] = "\n".join(lines)
        return snapshot
    finally:
        conn.close()


def test_fixture_has_required_keys_and_manifest_matches(project_root: Path) -> None:
    payload = _fixture_payload(project_root)
    keys = [entry["key"] for entry in payload["ranges"]]  # type: ignore[index]
    assert keys == ["sermon-on-the-mount", "come-to-me"]
    manifest = load_manifest(project_root / "fixtures" / "manifest.json")
    assert verify_manifest_files(manifest, project_root) == []


def test_import_upserts_ranges_by_key_and_keeps_source_range_id(
    imported_db: Path, project_root: Path
) -> None:
    conn = sqlite3.connect(imported_db)
    try:
        before_ids = {
            str(r[1]): int(r[0])
            for r in conn.execute(
                "SELECT source_range_id, range_key FROM red_letter_source_ranges"
            ).fetchall()
        }
        conn.execute(
            """
            INSERT INTO red_letter_overlays (
                overlay_id, parent_overlay_id, source_range_id, operation,
                start_sentence_id, start_word_offset, end_sentence_id,
                end_word_offset, rejected, origin, created_at, version
            ) VALUES (999, NULL, ?, 'reject', NULL, NULL, NULL, NULL, 1,
                      'manual', '2026-05-04T00:00:00Z', 1)
            """,
            (before_ids["sermon-on-the-mount"],),
        )
        conn.commit()
    finally:
        conn.close()

    import_fixtures(project_root=project_root, db_path=imported_db)

    after = _range_rows(imported_db)
    assert after["sermon-on-the-mount"][0] == before_ids["sermon-on-the-mount"]
    assert after["come-to-me"][0] == before_ids["come-to-me"]
    conn = sqlite3.connect(imported_db)
    try:
        overlay = conn.execute(
            "SELECT source_range_id FROM red_letter_overlays WHERE overlay_id = 999"
        ).fetchone()
    finally:
        conn.close()
    assert overlay is not None
    assert int(overlay[0]) == before_ids["sermon-on-the-mount"]


def test_removed_key_without_chain_deletes_range_row(
    imported_db: Path, project_root: Path
) -> None:
    payload = _fixture_payload(project_root)
    payload["ranges"] = [payload["ranges"][0]]  # type: ignore[index]
    _rewrite_red_letter_fixture(project_root, payload)

    import_fixtures(project_root=project_root, db_path=imported_db)

    rows = _range_rows(imported_db)
    assert set(rows) == {"sermon-on-the-mount"}
    assert rows["sermon-on-the-mount"][3] is None


def test_removed_key_with_chain_refuses_and_changes_nothing(
    imported_db: Path, project_root: Path
) -> None:
    rows = _range_rows(imported_db)
    range_id = rows["come-to-me"][0]
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            """
            INSERT INTO red_letter_overlays (
                overlay_id, parent_overlay_id, source_range_id, operation,
                start_sentence_id, start_word_offset, end_sentence_id,
                end_word_offset, rejected, origin, created_at, version
            ) VALUES (998, NULL, ?, 'reject', NULL, NULL, NULL, NULL, 1,
                      'manual', '2026-05-04T00:00:00Z', 1)
            """,
            (range_id,),
        )
        conn.commit()
    finally:
        conn.close()
    before = _db_snapshot(imported_db)

    payload = _fixture_payload(project_root)
    payload["ranges"] = [payload["ranges"][0]]  # type: ignore[index]
    _rewrite_red_letter_fixture(project_root, payload)

    with pytest.raises(FixtureImportError) as excinfo:
        import_fixtures(project_root=project_root, db_path=imported_db)
    assert excinfo.value.code == "source_range_removed_with_chain"
    assert _db_snapshot(imported_db) == before
    assert "come-to-me" in _range_rows(imported_db)


def test_fixture_entry_without_key_is_rejected(
    migrated_db: Path, project_root: Path
) -> None:
    payload = _fixture_payload(project_root)
    del payload["ranges"][1]["key"]  # type: ignore[index]
    _rewrite_red_letter_fixture(project_root, payload)

    with pytest.raises(FixtureImportError) as excinfo:
        import_fixtures(project_root=project_root, db_path=migrated_db)
    assert excinfo.value.code == "red_letter_key_missing"
