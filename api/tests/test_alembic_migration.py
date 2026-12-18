"""Schema migration coverage.

Slice scope: test_alembic_migration_0001_creates_all_tables.
Data §Test coverage also calls for asserting PRAGMA foreign_keys is on.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config


_PROJECT_ROOT = Path(__file__).resolve().parents[2]

_EXPECTED_TABLES = frozenset(
    {
        "alembic_version",
        "fixture_version",
        "sentences",
        "words",
        "byzantine_verses",
        "english_verses",
        "bib_interlinear_words",
        "red_letter_source_ranges",
        "red_letter_overlays",
        "style_prompts",
        "source_snapshots",
        "claude_candidates",
        "hidden_combos",
        "rankings",
        "ranking_entries",
        "tie_break_decisions",
        "generation_runs",
        "generation_run_items",
        "chapter_summaries",
        "recipes",
        "readings",
        "hidden_recipes",
    }
)


def test_alembic_migration_0001_creates_all_tables(tmp_path: Path) -> None:
    db_path = tmp_path / "alembic_smoke.db"
    cfg = Config(str(_PROJECT_ROOT / "api" / "migrations" / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    cfg.set_main_option("script_location", str(_PROJECT_ROOT / "api" / "migrations"))
    command.upgrade(cfg, "head")

    conn = sqlite3.connect(db_path)
    try:
        actual_tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
    finally:
        conn.close()

    missing = _EXPECTED_TABLES - actual_tables
    assert not missing, f"migration 0001_init did not create: {sorted(missing)}"


def test_disk_full_error_code_in_generation_run_items_check(imported_db: Path) -> None:
    """Reliability §Failure modes: ``error_code='disk_full'`` is a first-class
    typed value in the generation_run_items CHECK enum (not free-text)."""
    conn = sqlite3.connect(imported_db)
    try:
        sql = conn.execute(
            "SELECT sql FROM sqlite_master WHERE name='generation_run_items'"
        ).fetchone()[0]
    finally:
        conn.close()

    assert "'disk_full'" in sql, "generation_run_items.error_code CHECK must include 'disk_full'"


def test_foreign_keys_pragma_enabled(imported_db: Path) -> None:
    """Data §SQLite engine settings: foreign_keys must be ON at every connection."""
    from api.db.connection import open_connection

    conn = open_connection(imported_db)
    try:
        result = conn.execute("PRAGMA foreign_keys").fetchone()[0]
    finally:
        conn.close()
    assert result == 1


def _table_names(db_path: Path) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        return {
            str(row[0])
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    finally:
        conn.close()


def _migration_0005_config(db_path: Path) -> Config:
    cfg = Config(str(_PROJECT_ROOT / "api" / "migrations" / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    cfg.set_main_option("script_location", str(_PROJECT_ROOT / "api" / "migrations"))
    return cfg


def test_migration_0005_creates_readings_tables_with_checks_and_downgrades(
    tmp_path: Path,
) -> None:
    import pytest

    db_path = tmp_path / "migrate_0005.db"
    cfg = _migration_0005_config(db_path)
    command.upgrade(cfg, "0004_red_letter_identity")
    assert not ({"recipes", "readings", "hidden_recipes"} & _table_names(db_path))

    command.upgrade(cfg, "head")
    tables = _table_names(db_path)
    assert {"recipes", "readings", "hidden_recipes"}.issubset(tables)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            INSERT INTO sentences (
                sentence_id, chapter, ordinal_in_chapter, text_sblgnt,
                start_chapter, start_verse, end_chapter, end_verse,
                starts_at_verse_boundary, ends_at_verse_boundary,
                word_count, byte_size
            ) VALUES ('mat-5-4', 5, 1, 'text', 5, 4, 5, 4, 1, 1, 1, 4)
            """
        )
        conn.execute(
            """
            INSERT INTO recipes (
                id, name, harness, model, effort, prompt_id,
                prompt_sha256, source_set_id, listener, body_json
            ) VALUES ('test-00000000', 'test', 'opencode', 'model', 'high',
                      'prompt-v1', ?, 'SBLGNT_ONLY', NULL, '{}')
            """,
            ("a" * 64,),
        )
        insert_sql = """
            INSERT INTO readings (
                id, sentence_id, recipe_id, english, body_json, model_ran,
                generated_at, source_sha256, match_key_json, match_state,
                legacy_candidate_id
            ) VALUES (?, ?, 'test-00000000', 'English', '{}', 'model',
                      '2026-12-17T10:20:30Z', ?, '{}', ?, NULL)
        """
        conn.execute(
            insert_sql,
            ("20261217T102030Z-00000001", "mat-5-4", "b" * 64, "matched"),
        )
        conn.execute(
            insert_sql,
            ("20261217T102030Z-00000002", "mat-5-4", "b" * 64, "placed"),
        )
        conn.execute(
            insert_sql,
            ("20261217T102030Z-00000003", None, "b" * 64, "unmatched"),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                insert_sql,
                ("20261217T102030Z-00000004", None, "b" * 64, "matched"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                insert_sql,
                ("20261217T102030Z-00000005", "mat-5-4", "b" * 64, "unmatched"),
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                insert_sql,
                ("20261217T102030Z-00000006", None, "b" * 64, "other"),
            )
        conn.execute(
            """
            INSERT INTO hidden_recipes (sentence_id, recipe_id, hidden_at)
            VALUES ('mat-5-4', 'test-00000000', '2026-12-17T10:20:30Z')
            """
        )
        index_columns = [
            tuple(row)
            for row in conn.execute("PRAGMA index_info(idx_readings_sentence)")
        ]
        assert index_columns and index_columns[0][2] == "sentence_id"
        conn.commit()
    finally:
        conn.close()

    command.downgrade(cfg, "0004_red_letter_identity")
    remaining = _table_names(db_path)
    assert not ({"recipes", "readings", "hidden_recipes"} & remaining)

    conn = sqlite3.connect(db_path)
    try:
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Migration 0006 (reading rankings): rebuild ranking_entries and
# tie_break_decisions with the 'reading' kind, preserving every old row.
# ---------------------------------------------------------------------------

_OLD_RANKING_ENTRY_COLUMNS = (
    "sentence_id, position, rank, tied_with_above, candidate_kind, "
    "translation_name, translation_verse_range, claude_candidate_id"
)
_OLD_TIE_BREAK_COLUMNS = (
    "sentence_id, resolved_at, winner_kind, winner_translation_name, "
    "winner_translation_verse_range, winner_claude_candidate_id, "
    "tied_against_json, reason, version"
)


def _seed_old_ranking_work(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            INSERT INTO sentences (
                sentence_id, chapter, ordinal_in_chapter, text_sblgnt,
                start_chapter, start_verse, end_chapter, end_verse,
                starts_at_verse_boundary, ends_at_verse_boundary,
                word_count, byte_size
            ) VALUES ('mat-5-4', 5, 1, 'text', 5, 4, 5, 4, 1, 1, 1, 4)
            """
        )
        conn.execute(
            """
            INSERT INTO style_prompts (
                prompt_version, name, description, requires_greek,
                compatible_source_sets, body_path, body_sha256, imported_at
            ) VALUES ('literal-v1', 'Literal', 'desc', 1, 'SBLGNT_ONLY',
                      'p.md', 'a', '2026-01-01T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO source_snapshots (
                snapshot_hash, sentence_id, source_set_id, fixture_version,
                prompt_version, payload_json, byte_size,
                source_snapshot_canon_version, created_at
            ) VALUES ('snap1', 'mat-5-4', 'SBLGNT_ONLY', 'fv', 'literal-v1',
                      '{}', 2, 'v1', '2026-01-01T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO claude_candidates (
                candidate_id, sentence_id, style_prompt_version,
                source_set_id, model, generated_at, candidate_text,
                source_snapshot_hash, hidden_bool
            ) VALUES (1, 'mat-5-4', 'literal-v1', 'SBLGNT_ONLY', 'm',
                      '2026-01-01T00:00:00Z', 'candidate', 'snap1', 0)
            """
        )
        conn.execute(
            """
            INSERT INTO rankings (sentence_id, notes, status, version, updated_at)
            VALUES ('mat-5-4', 'note', 'partial', 3, '2026-01-01T00:00:00Z')
            """
        )
        conn.execute(
            """
            INSERT INTO ranking_entries (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range, claude_candidate_id
            ) VALUES
              ('mat-5-4', 1, 1, 0, 'translation', 'BSB', '5:4', NULL),
              ('mat-5-4', 2, 2, 0, 'claude', NULL, NULL, 1)
            """
        )
        conn.execute(
            """
            INSERT INTO tie_break_decisions (
                sentence_id, resolved_at, winner_kind,
                winner_translation_name, winner_translation_verse_range,
                winner_claude_candidate_id, tied_against_json, reason, version
            ) VALUES
              ('mat-5-4', '2026-01-01T00:00:01Z', 'translation', 'BSB', '5:4',
               NULL, '[]', 'tie-broken-by-Gavin', 1),
              ('mat-5-4', '2026-01-01T00:00:02Z', 'claude', NULL, NULL, 1,
               '[]', 'tie-broken-by-Gavin', 2)
            """
        )
        conn.commit()
    finally:
        conn.close()


def _old_table_dump(db_path: Path) -> tuple[list[tuple[object, ...]], list[tuple[object, ...]]]:
    conn = sqlite3.connect(db_path)
    try:
        entries = conn.execute(
            f"SELECT {_OLD_RANKING_ENTRY_COLUMNS} FROM ranking_entries "
            "ORDER BY sentence_id, position"
        ).fetchall()
        ties = conn.execute(
            f"SELECT {_OLD_TIE_BREAK_COLUMNS} FROM tie_break_decisions "
            "ORDER BY sentence_id, resolved_at"
        ).fetchall()
        return entries, ties
    finally:
        conn.close()


def _seed_reading(db_path: Path) -> str:
    reading_id = "20261217T102030Z-0000abcd"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            INSERT INTO recipes (
                id, name, harness, model, effort, prompt_id,
                prompt_sha256, source_set_id, listener, body_json
            ) VALUES ('test-00000000', 'test', 'opencode', 'model', 'high',
                      'prompt-v1', ?, 'SBLGNT_ONLY', NULL, '{}')
            """,
            ("b" * 64,),
        )
        conn.execute(
            """
            INSERT INTO readings (
                id, sentence_id, recipe_id, english, body_json, model_ran,
                generated_at, source_sha256, match_key_json, match_state,
                legacy_candidate_id
            ) VALUES (?, 'mat-5-4', 'test-00000000', 'English', '{}', 'model',
                      '2026-12-17T10:20:30Z', ?, '{}', 'matched', NULL)
            """,
            (reading_id, "c" * 64),
        )
        conn.commit()
    finally:
        conn.close()
    return reading_id


def test_migration_0006_preserves_rows_and_adds_reading_kind(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "migrate_0006.db"
    cfg = _migration_0005_config(db_path)
    command.upgrade(cfg, "0005_readings")
    _seed_old_ranking_work(db_path)
    before = _old_table_dump(db_path)

    command.upgrade(cfg, "head")
    assert _old_table_dump(db_path) == before

    conn = sqlite3.connect(db_path)
    try:
        entry_columns = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(ranking_entries)")
        }
        tie_columns = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(tie_break_decisions)")
        }
        assert "reading_id" in entry_columns
        assert "winner_reading_id" in tie_columns
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        indexes = {
            str(r[0])
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'index' "
                "AND tbl_name = 'ranking_entries'"
            ).fetchall()
        }
        assert "idx_re_candidate" in indexes
    finally:
        conn.close()


def test_migration_0006_checks_accept_reading_and_reject_malformed(
    tmp_path: Path,
) -> None:
    import pytest

    db_path = tmp_path / "migrate_0006_checks.db"
    cfg = _migration_0005_config(db_path)
    command.upgrade(cfg, "head")
    _seed_old_ranking_work(db_path)
    reading_id = _seed_reading(db_path)

    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute(
            """
            INSERT INTO ranking_entries (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range, claude_candidate_id,
                reading_id
            ) VALUES ('mat-5-4', 3, 3, 0, 'reading', NULL, NULL, NULL, ?)
            """,
            (reading_id,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO ranking_entries (
                    sentence_id, position, rank, tied_with_above, candidate_kind,
                    translation_name, translation_verse_range, claude_candidate_id,
                    reading_id
                ) VALUES ('mat-5-4', 4, 4, 0, 'reading', NULL, NULL, NULL, ?)
                """,
                (reading_id,),
            )
        malformed_entry = """
            INSERT INTO ranking_entries (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range, claude_candidate_id,
                reading_id
            ) VALUES ('mat-5-4', ?, ?, 0, ?, ?, ?, ?, ?)
        """
        bad_entries = [
            (5, 5, "reading", None, None, None, None),
            (6, 6, "reading", "BSB", "5:4", None, reading_id),
            (7, 7, "reading", None, None, 1, reading_id),
            (8, 8, "translation", "BSB", "5:4", None, reading_id),
            (9, 9, "claude", None, None, 1, reading_id),
        ]
        for pos, rank, kind, tname, trange, cid, rid in bad_entries:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(malformed_entry, (pos, rank, kind, tname, trange, cid, rid))

        conn.execute(
            """
            INSERT INTO tie_break_decisions (
                sentence_id, resolved_at, winner_kind,
                winner_translation_name, winner_translation_verse_range,
                winner_claude_candidate_id, winner_reading_id,
                tied_against_json, reason, version
            ) VALUES ('mat-5-4', '2026-01-01T00:00:03Z', 'reading',
                      NULL, NULL, NULL, ?, '[]', 'tie-broken-by-Gavin', 1)
            """,
            (reading_id,),
        )
        malformed_tie = """
            INSERT INTO tie_break_decisions (
                sentence_id, resolved_at, winner_kind,
                winner_translation_name, winner_translation_verse_range,
                winner_claude_candidate_id, winner_reading_id,
                tied_against_json, reason, version
            ) VALUES ('mat-5-4', ?, ?, ?, ?, ?, ?, '[]', 'tie-broken-by-Gavin', 1)
        """
        bad_ties = [
            ("2026-01-01T00:00:04Z", "reading", None, None, None, None),
            ("2026-01-01T00:00:05Z", "reading", "BSB", "5:4", None, reading_id),
            ("2026-01-01T00:00:06Z", "reading", None, None, 1, reading_id),
            ("2026-01-01T00:00:07Z", "translation", "BSB", "5:4", None, reading_id),
            ("2026-01-01T00:00:08Z", "claude", None, None, 1, reading_id),
        ]
        for ts, kind, tname, trange, cid, rid in bad_ties:
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(malformed_tie, (ts, kind, tname, trange, cid, rid))
        conn.commit()
    finally:
        conn.close()


def test_migration_0006_downgrade_restores_old_shape_and_refuses_reading_rows(
    tmp_path: Path,
) -> None:
    import pytest

    db_path = tmp_path / "migrate_0006_down.db"
    cfg = _migration_0005_config(db_path)
    command.upgrade(cfg, "head")
    _seed_old_ranking_work(db_path)
    before = _old_table_dump(db_path)

    command.downgrade(cfg, "0005_readings")
    assert _old_table_dump(db_path) == before
    conn = sqlite3.connect(db_path)
    try:
        entry_columns = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(ranking_entries)")
        }
        tie_columns = {
            str(r[1]) for r in conn.execute("PRAGMA table_info(tie_break_decisions)")
        }
        assert "reading_id" not in entry_columns
        assert "winner_reading_id" not in tie_columns
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        conn.close()

    command.upgrade(cfg, "head")
    reading_id = _seed_reading(db_path)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO ranking_entries (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range, claude_candidate_id,
                reading_id
            ) VALUES ('mat-5-4', 3, 3, 0, 'reading', NULL, NULL, NULL, ?)
            """,
            (reading_id,),
        )
        conn.commit()
    finally:
        conn.close()
    with pytest.raises(Exception) as excinfo:
        command.downgrade(cfg, "0005_readings")
    assert reading_id in str(excinfo.value) or "reading" in str(excinfo.value).lower()
