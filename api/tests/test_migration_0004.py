"""Migration 0004: range_key/retired_at backfill, sentence_text_changes, rollback."""
from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path

from alembic import command
from alembic.config import Config


_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_SERMON_NOTE = (
    "Sermon on the Mount — Jesus' direct address from Matthew 5:3 "
    "(first beatitude) through 7:27 (parable of the wise/foolish builders). "
    "7:28-29 is Matthew's narrative coda."
)
_COME_NOTE = (
    '"Come to Me, all you who are weary and burdened" — three sayings of Jesus.'
)


def _capture_sql(module_name: str) -> list[str]:
    import alembic.op as op_module

    module = importlib.import_module(module_name)
    captured: list[str] = []

    class _RecordingOp:
        def execute(self, sql: object, *_args: object, **_kwargs: object) -> None:
            captured.append(str(sql))

    original = op_module.execute
    op_module.execute = _RecordingOp().execute  # type: ignore[assignment]
    try:
        module.upgrade()
    finally:
        op_module.execute = original  # type: ignore[assignment]
    return captured


def _seed_db_at_0003(db_path: Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("BEGIN")
        for module_name in (
            "api.migrations.versions.0001_init",
            "api.migrations.versions.0002_runs_no_dollar_cost",
            "api.migrations.versions.0003_chapter_summaries",
        ):
            for sql in _capture_sql(module_name):
                conn.execute(sql)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS alembic_version "
            "(version_num VARCHAR(32) NOT NULL)"
        )
        conn.execute(
            "INSERT INTO alembic_version (version_num) VALUES ('0003_chapter_summaries')"
        )
        # Minimal seed: two sentences plus three source ranges (two matching
        # fixture notes, one unmatched) and a two-row overlay chain.
        conn.execute(
            """
            INSERT INTO sentences (
                sentence_id, chapter, ordinal_in_chapter, text_sblgnt,
                start_chapter, start_verse, end_chapter, end_verse,
                starts_at_verse_boundary, ends_at_verse_boundary,
                word_count, byte_size
            ) VALUES
              ('mat-5-1', 5, 1, 'alpha', 5, 1, 5, 1, 1, 1, 1, 5),
              ('mat-7-1', 7, 1, 'beta', 7, 1, 7, 1, 1, 1, 1, 4),
              ('mat-11-1', 11, 1, 'gamma', 11, 1, 11, 1, 1, 1, 1, 5)
            """
        )
        conn.execute(
            """
            INSERT INTO red_letter_source_ranges (
                source_range_id, start_sentence_id, start_word_offset,
                end_sentence_id, end_word_offset, origin, note, imported_at
            ) VALUES
              (1, 'mat-5-1', 1, 'mat-5-1', 1, 'manual', ?, '2026-05-03T20:32:00Z'),
              (2, 'mat-11-1', 1, 'mat-11-1', 1, 'manual', ?, '2026-05-03T20:32:00Z'),
              (3, 'mat-7-1', 1, 'mat-7-1', 1, 'manual', 'unknown note', '2026-05-03T20:32:00Z')
            """,
            (_SERMON_NOTE, _COME_NOTE),
        )
        conn.execute(
            """
            INSERT INTO red_letter_overlays (
                overlay_id, parent_overlay_id, source_range_id, operation,
                start_sentence_id, start_word_offset, end_sentence_id,
                end_word_offset, rejected, origin, created_at, version
            ) VALUES
              (1, NULL, 1, 'reject', NULL, NULL, NULL, NULL, 1, 'manual',
               '2026-05-04T00:00:00Z', 1),
              (2, 1, 1, 'create', 'mat-5-1', 1, 'mat-5-1', 1, 0, 'manual',
               '2026-05-04T00:00:00Z', 2)
            """
        )
        conn.execute("COMMIT")
    finally:
        conn.close()


def _alembic_config(db_path: Path) -> Config:
    cfg = Config(str(_PROJECT_ROOT / "api" / "migrations" / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")
    cfg.set_main_option("script_location", str(_PROJECT_ROOT / "api" / "migrations"))
    return cfg


def _columns(db_path: Path, table: str) -> set[str]:
    conn = sqlite3.connect(db_path)
    try:
        return {str(r[1]) for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
    finally:
        conn.close()


def _fk_check(db_path: Path) -> list[tuple]:
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("PRAGMA foreign_key_check").fetchall()
    finally:
        conn.close()


def _range_keys(db_path: Path) -> dict[int, tuple[str, str | None]]:
    conn = sqlite3.connect(db_path)
    try:
        return {
            int(row[0]): (str(row[1]), row[2])
            for row in conn.execute(
                "SELECT source_range_id, range_key, retired_at "
                "FROM red_letter_source_ranges"
            ).fetchall()
        }
    finally:
        conn.close()


def _overlay_ids(db_path: Path) -> list[int]:
    conn = sqlite3.connect(db_path)
    try:
        return [
            int(r[0])
            for r in conn.execute(
                "SELECT overlay_id FROM red_letter_overlays ORDER BY overlay_id"
            ).fetchall()
        ]
    finally:
        conn.close()


def test_migration_0004_upgrade_downgrade_reupgrade(tmp_path: Path) -> None:
    db_path = tmp_path / "migrate_0004.db"
    _seed_db_at_0003(db_path)
    assert _fk_check(db_path) == []
    cfg = _alembic_config(db_path)

    command.upgrade(cfg, "head")
    assert _fk_check(db_path) == []
    assert {"range_key", "retired_at"}.issubset(_columns(db_path, "red_letter_source_ranges"))
    assert _range_keys(db_path) == {
        1: ("sermon-on-the-mount", None),
        2: ("come-to-me", None),
        3: ("legacy-3", None),
    }
    assert {
        "sentence_id",
        "kind",
        "old_text",
        "new_text",
        "fixture_version",
        "recorded_at",
    }.issubset(_columns(db_path, "sentence_text_changes"))
    assert _overlay_ids(db_path) == [1, 2]

    conn = sqlite3.connect(db_path)
    try:
        indexes = conn.execute(
            "PRAGMA index_list(red_letter_source_ranges)"
        ).fetchall()
        # index_list columns: seq, name, unique, origin, partial
        key_indexes = [
            (r[1], r[2])
            for r in indexes
            if any(
                col[2] == "range_key"
                for col in conn.execute(f"PRAGMA index_info({r[1]})").fetchall()
            )
        ]
        assert any(unique for _, unique in key_indexes), key_indexes
    finally:
        conn.close()

    command.downgrade(cfg, "0003_chapter_summaries")
    assert _fk_check(db_path) == []
    assert "range_key" not in _columns(db_path, "red_letter_source_ranges")
    assert "retired_at" not in _columns(db_path, "red_letter_source_ranges")
    assert _columns(db_path, "sentence_text_changes") == set()
    assert _overlay_ids(db_path) == [1, 2]

    command.upgrade(cfg, "head")
    assert _fk_check(db_path) == []
    assert {"range_key", "retired_at"}.issubset(_columns(db_path, "red_letter_source_ranges"))
    assert _range_keys(db_path) == {
        1: ("sermon-on-the-mount", None),
        2: ("come-to-me", None),
        3: ("legacy-3", None),
    }
    assert _columns(db_path, "sentence_text_changes") != set()
    assert _overlay_ids(db_path) == [1, 2]
