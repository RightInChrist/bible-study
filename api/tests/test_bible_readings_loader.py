"""Loader, matching end to end, idempotence and plain-importer refusal."""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from api.admin.alignment import normalize_text
from api.db.import_lock import acquire_import_lock
from api.importer.errors import FixtureImportError
from api.importer.runner import import_fixtures
from api.tests.readings_support import add_reading
from api.tests.reimport_support import (
    full_db_dump,
    seed_candidate,
    seed_hidden_combo,
    seed_ranking,
    seed_ranking_entry,
    seed_tie_break,
)
from bible_readings.cli import main as readings_main
from bible_readings.export import export_legacy


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_READINGS_TABLES = ("recipes", "readings", "hidden_recipes")
_SAVED_WORK_TABLES = (
    "claude_candidates",
    "rankings",
    "ranking_entries",
    "tie_break_decisions",
    "hidden_combos",
)


def _fixture_version(db_path: Path) -> str:
    conn = sqlite3.connect(db_path)
    try:
        return str(
            conn.execute(
                "SELECT manifest_hash FROM fixture_version WHERE id = 1"
            ).fetchone()[0]
        )
    finally:
        conn.close()


def _sentence(db_path: Path, sentence_id: str) -> dict[str, Any]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            "SELECT * FROM sentences WHERE sentence_id = ?", (sentence_id,)
        ).fetchone()
        assert row is not None, sentence_id
        return dict(row)
    finally:
        conn.close()


def _first_two_sentences(db_path: Path) -> list[dict[str, Any]]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM sentences ORDER BY chapter, ordinal_in_chapter LIMIT 2"
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def _unique_sentence(db_path: Path) -> dict[str, Any]:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            "SELECT * FROM sentences ORDER BY chapter, ordinal_in_chapter"
        ).fetchall()
    finally:
        conn.close()
    normalized = [normalize_text(str(row["text_sblgnt"])) for row in rows]
    counts = Counter(normalized)
    for row, norm in zip(rows, normalized, strict=True):
        if counts[norm] == 1:
            return dict(row)
    raise AssertionError("no sentence with unique normalized text")


def _add_reading_for_sentence(
    root: Path,
    db_path: Path,
    sentence_id: str,
    *,
    reading_id: str,
    fixture_version: str | None = None,
    text_sblgnt: str | None = None,
    verse_sentence_id: str | None = None,
    verse_chapter: int | None = None,
    verse_start: int | None = None,
    verse_end: int | None = None,
    english: str = "Blessed are the poor in spirit.",
    legacy_candidate_id: int | None = None,
) -> str:
    sentence = _sentence(db_path, sentence_id)
    if verse_sentence_id is not None:
        sentence_id_for_key = verse_sentence_id
    else:
        sentence_id_for_key = sentence_id
    chapter = (
        int(sentence["start_chapter"])
        if verse_chapter is None
        else verse_chapter
    )
    start_verse = (
        int(sentence["start_verse"]) if verse_start is None else verse_start
    )
    end_verse = (
        int(sentence["end_verse"]) if verse_end is None else verse_end
    )
    store_id, _recipe, _entry = add_reading(
        root,
        reading_id=reading_id,
        sentence_id=sentence_id_for_key,
        chapter=chapter,
        start_chapter=chapter,
        start_verse=start_verse,
        end_chapter=chapter,
        end_verse=end_verse,
        text_sblgnt=(
            str(sentence["text_sblgnt"]) if text_sblgnt is None else text_sblgnt
        ),
        fixture_version=(
            _fixture_version(db_path)
            if fixture_version is None
            else fixture_version
        ),
        english=english,
        legacy_candidate_id=legacy_candidate_id,
    )
    return store_id


def _seed_legacy_candidate(
    db_path: Path, *, sentence_id: str, candidate_id: int
) -> None:
    snapshot_hash = f"snap-export-{candidate_id}"
    payload = json.dumps({"sentence_id": sentence_id}, ensure_ascii=False)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES (?, ?, 'BOTH_GREEK', 'old-fixture',
                      'first-century-jewish-v1', ?, ?, 'v1',
                      '2026-05-01T00:00:00Z')
            """,
            (
                snapshot_hash,
                sentence_id,
                payload,
                len(payload.encode("utf-8")),
            ),
        )
        conn.execute(
            """
            INSERT INTO claude_candidates (
                candidate_id, sentence_id, style_prompt_version, source_set_id,
                model, generated_at, candidate_text, source_snapshot_hash,
                hidden_bool, latency_ms
            ) VALUES (?, ?, 'first-century-jewish-v1', 'BOTH_GREEK',
                      'claude-opus-4-7+xhigh', '2026-05-01T00:00:00Z',
                      ?, ?, 0, NULL)
            """,
            (
                candidate_id,
                sentence_id,
                f"Exported candidate {candidate_id}.",
                snapshot_hash,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def _dump_tables(db_path: Path, tables: tuple[str, ...]) -> dict[str, Any]:
    dump = full_db_dump(db_path)
    return {table: dump[table] for table in tables}


def _reading_ids(db_path: Path) -> list[tuple[Any, ...]]:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(
            "SELECT id, sentence_id, match_state FROM readings ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def _run_load(
    root: Path, db_path: Path, capsys: pytest.CaptureFixture[str]
) -> tuple[int, str]:
    code = readings_main(
        ["load", "--from", str(root), "--to", f"sqlite:///{db_path}"]
    )
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_load_exported_readings_matches_own_sentences_and_is_idempotent(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    s1, s2 = _first_two_sentences(imported_db)
    _seed_legacy_candidate(
        imported_db, sentence_id=str(s1["sentence_id"]), candidate_id=1
    )
    _seed_legacy_candidate(
        imported_db, sentence_id=str(s2["sentence_id"]), candidate_id=2
    )
    root = tmp_path / "readings"
    exported = export_legacy(imported_db, root)
    assert exported.exported == 2

    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert "added: 2" in output

    rows = _reading_ids(imported_db)
    assert len(rows) == 2
    by_sentence = {row[1]: row for row in rows}
    assert set(by_sentence) == {
        str(s1["sentence_id"]),
        str(s2["sentence_id"]),
    }
    assert all(row[2] == "matched" for row in rows)

    conn = sqlite3.connect(imported_db)
    conn.row_factory = sqlite3.Row
    try:
        reading_rows = conn.execute(
            "SELECT * FROM readings ORDER BY id"
        ).fetchall()
        assert {int(row["legacy_candidate_id"]) for row in reading_rows} == {1, 2}
        assert all(row["model_ran"] == "claude-opus-4-7" for row in reading_rows)
        assert all(row["body_json"].startswith("{") for row in reading_rows)
        recipe_count = conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
        assert recipe_count == 1
    finally:
        conn.close()

    before = _dump_tables(imported_db, _READINGS_TABLES)
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert "added: 0" in output
    assert "already present: 2" in output
    after = _dump_tables(imported_db, _READINGS_TABLES)
    assert after == before


def test_older_fixture_key_attaches_by_greek_and_range_end_to_end(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    target = _unique_sentence(imported_db)
    other = _first_two_sentences(imported_db)[0]
    if str(other["sentence_id"]) == str(target["sentence_id"]):
        other = _first_two_sentences(imported_db)[1]
    assert str(other["sentence_id"]) != str(target["sentence_id"])
    assert normalize_text(str(other["text_sblgnt"])) != normalize_text(
        str(target["text_sblgnt"])
    )
    root = tmp_path / "readings"
    reading_id = "20261217T102030Z-0000abcd"
    _add_reading_for_sentence(
        root,
        imported_db,
        str(target["sentence_id"]),
        reading_id=reading_id,
        fixture_version="older-fixture",
        text_sblgnt=str(target["text_sblgnt"]) + ",",
        verse_sentence_id=str(other["sentence_id"]),
        verse_chapter=int(target["start_chapter"]),
        verse_start=int(target["start_verse"]),
        verse_end=int(target["end_verse"]),
    )
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert _reading_ids(imported_db) == [
        (reading_id, str(target["sentence_id"]), "matched")
    ]


def test_unmatched_reading_is_retried_and_becomes_matched_on_later_load(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    reading_id = "20261217T102030Z-0000beef"
    add_reading(
        root,
        reading_id=reading_id,
        sentence_id="mat-5-90",
        chapter=5,
        start_chapter=5,
        start_verse=90,
        end_chapter=5,
        end_verse=90,
        text_sblgnt="Λόγος οὐδαμοῦ.",
        fixture_version="older-fixture",
        english="A word nowhere.",
    )
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert "unmatched: 1" in output
    assert _reading_ids(imported_db) == [(reading_id, None, "unmatched")]

    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            """
            INSERT INTO sentences (
                sentence_id, chapter, ordinal_in_chapter, text_sblgnt,
                start_chapter, start_verse, end_chapter, end_verse,
                starts_at_verse_boundary, ends_at_verse_boundary,
                word_count, byte_size
            ) VALUES ('mat-5-96', 5, 996, 'Λόγος οὐδαμοῦ.',
                      5, 90, 5, 90, 1, 1, 2, 22)
            """
        )
        conn.commit()
    finally:
        conn.close()

    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert "retried and matched: 1" in output
    assert _reading_ids(imported_db) == [
        (reading_id, "mat-5-96", "matched")
    ]


def test_matched_reading_is_not_moved_by_a_later_load(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    reading_id = "20261217T102030Z-0000cafe"
    add_reading(
        root,
        reading_id=reading_id,
        sentence_id="mat-5-91",
        chapter=5,
        start_chapter=5,
        start_verse=91,
        end_chapter=5,
        end_verse=91,
        text_sblgnt="Ῥῆμα ἐν ἀρχῇ.",
        fixture_version="older-fixture",
        english="A word at the start.",
    )
    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            """
            INSERT INTO sentences (
                sentence_id, chapter, ordinal_in_chapter, text_sblgnt,
                start_chapter, start_verse, end_chapter, end_verse,
                starts_at_verse_boundary, ends_at_verse_boundary,
                word_count, byte_size
            ) VALUES ('mat-5-91', 5, 991, 'Ῥῆμα ἐν ἀρχῇ.',
                      5, 91, 5, 91, 1, 1, 3, 20)
            """
        )
        conn.commit()
    finally:
        conn.close()

    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert _reading_ids(imported_db) == [
        (reading_id, "mat-5-91", "matched")
    ]
    before = _dump_tables(imported_db, _READINGS_TABLES)

    conn = sqlite3.connect(imported_db)
    try:
        conn.execute(
            "UPDATE sentences SET text_sblgnt = 'Διαφορετικὸν κείμενον.' "
            "WHERE sentence_id = 'mat-5-91'"
        )
        conn.execute(
            """
            INSERT INTO sentences (
                sentence_id, chapter, ordinal_in_chapter, text_sblgnt,
                start_chapter, start_verse, end_chapter, end_verse,
                starts_at_verse_boundary, ends_at_verse_boundary,
                word_count, byte_size
            ) VALUES ('mat-5-95', 5, 995, 'Ῥῆμα ἐν ἀρχῇ.',
                      5, 91, 5, 91, 1, 1, 3, 20)
            """
        )
        conn.commit()
    finally:
        conn.close()

    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert _reading_ids(imported_db) == [
        (reading_id, "mat-5-91", "matched")
    ]
    assert _dump_tables(imported_db, _READINGS_TABLES) == before


def test_reading_with_wrong_hash_is_skipped_and_named_others_load(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    s1, s2 = _first_two_sentences(imported_db)
    root = tmp_path / "readings"
    good_id = "20261217T102030Z-0000aaaa"
    bad_id = "20261217T102030Z-0000bbbb"
    _add_reading_for_sentence(
        root, imported_db, str(s1["sentence_id"]), reading_id=good_id
    )
    _add_reading_for_sentence(
        root, imported_db, str(s2["sentence_id"]), reading_id=bad_id
    )
    chapter = int(s2["start_chapter"])
    bad_source = (
        root
        / "data"
        / str(chapter)
        / str(s2["sentence_id"])
        / bad_id
        / "source.json"
    )
    bad_source.write_bytes(b'{"tampered":true}')

    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert bad_id in output
    assert "skipped" in output.lower()
    assert "skipped: 1" in output
    assert _reading_ids(imported_db) == [
        (good_id, str(s1["sentence_id"]), "matched")
    ]


def test_reading_removed_from_files_is_reported_and_kept(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    s1 = _first_two_sentences(imported_db)[0]
    root = tmp_path / "readings"
    reading_id = "20261217T102030Z-0000dddd"
    _add_reading_for_sentence(
        root, imported_db, str(s1["sentence_id"]), reading_id=reading_id
    )
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert _reading_ids(imported_db) == [
        (reading_id, str(s1["sentence_id"]), "matched")
    ]

    shutil.rmtree(
        root / "data" / str(int(s1["start_chapter"])) / str(s1["sentence_id"])
    )
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert reading_id in output
    assert "missing from files: 1" in output
    assert _reading_ids(imported_db) == [
        (reading_id, str(s1["sentence_id"]), "matched")
    ]


def test_load_while_lock_held_exits_nonzero_and_writes_nothing(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    s1 = _first_two_sentences(imported_db)[0]
    root = tmp_path / "readings"
    _add_reading_for_sentence(
        root,
        imported_db,
        str(s1["sentence_id"]),
        reading_id="20261217T102030Z-0000eeee",
    )
    before = full_db_dump(imported_db)
    with acquire_import_lock(imported_db):
        code, output = _run_load(root, imported_db, capsys)
    assert code != 0
    assert "An import is already running." in output
    assert full_db_dump(imported_db) == before


def test_load_unsupported_url_exits_nonzero(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    root.mkdir()
    code = readings_main(
        ["load", "--from", str(root), "--to", "postgresql://localhost/db"]
    )
    captured = capsys.readouterr()
    output = captured.out + captured.err
    assert code != 0
    assert "not supported yet" in output


def test_load_database_without_readings_tables_exits_nonzero(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root = tmp_path / "readings"
    root.mkdir()
    db_path = tmp_path / "empty.db"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("CREATE TABLE placeholder (id INTEGER PRIMARY KEY)")
        conn.commit()
    finally:
        conn.close()
    code, output = _run_load(root, db_path, capsys)
    assert code != 0
    assert "table" in output.lower()


def test_plain_importer_refuses_when_readings_table_has_a_row(
    imported_db: Path,
    project_root: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    s1 = _first_two_sentences(imported_db)[0]
    root = tmp_path / "readings"
    _add_reading_for_sentence(
        root,
        imported_db,
        str(s1["sentence_id"]),
        reading_id="20261217T102030Z-0000ffff",
    )
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    before = full_db_dump(imported_db)

    with pytest.raises(FixtureImportError) as excinfo:
        import_fixtures(project_root=project_root, db_path=imported_db)
    assert excinfo.value.code == "readings_loaded"
    assert "readings" in excinfo.value.message.lower()
    assert "re-import" in excinfo.value.message.lower()
    assert full_db_dump(imported_db) == before

    env = os.environ.copy()
    env.update(
        {
            "ENV": "development",
            "BIND_HOST": "127.0.0.1",
            "DATABASE_PATH": str(imported_db),
            "PROJECT_ROOT_OVERRIDE": str(project_root),
            "PYTHONPATH": str(_PROJECT_ROOT),
        }
    )
    completed = subprocess.run(
        [sys.executable, "-m", "scripts.import_fixtures"],
        cwd=str(_PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert completed.returncode != 0
    combined = completed.stdout + completed.stderr
    assert "readings" in combined.lower()
    assert "re-import" in combined.lower()
    assert full_db_dump(imported_db) == before


def test_plain_importer_still_runs_with_empty_readings_table(
    imported_db: Path,
    project_root: Path,
) -> None:
    conn = sqlite3.connect(imported_db)
    try:
        count = conn.execute("SELECT COUNT(*) FROM readings").fetchone()[0]
    finally:
        conn.close()
    assert count == 0
    result = import_fixtures(project_root=project_root, db_path=imported_db)
    assert result.fixture_version


def test_saved_work_tables_are_untouched_by_load(
    imported_db: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    s1 = _first_two_sentences(imported_db)[0]
    sentence_id = str(s1["sentence_id"])
    seed_candidate(imported_db, sentence_id=sentence_id, candidate_id=501)
    seed_ranking(imported_db, sentence_id)
    seed_ranking_entry(
        imported_db,
        sentence_id=sentence_id,
        position=1,
        rank=1,
        candidate_kind="claude",
        claude_candidate_id=501,
    )
    seed_tie_break(
        imported_db,
        sentence_id=sentence_id,
        resolved_at="2026-05-05T00:00:00Z",
        winner_kind="claude",
        winner_claude_candidate_id=501,
    )
    seed_hidden_combo(imported_db, sentence_id=sentence_id)
    before = _dump_tables(imported_db, _SAVED_WORK_TABLES)

    root = tmp_path / "readings"
    _add_reading_for_sentence(
        root,
        imported_db,
        sentence_id,
        reading_id="20261217T102030Z-00001234",
    )
    code, output = _run_load(root, imported_db, capsys)
    assert code == 0, output
    assert _dump_tables(imported_db, _SAVED_WORK_TABLES) == before
