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
