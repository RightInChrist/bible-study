"""0006_reading_rankings: allow readings in rankings and tie-breaks.

Revision ID: 0006_reading_rankings
Revises: 0005_readings
Create Date: 2026-12-17

SQLite cannot alter a CHECK constraint, so both ``ranking_entries`` and
``tie_break_decisions`` are rebuilt with the third ``reading`` kind and a
text reference to ``readings(id)``. Every existing row is copied unchanged;
the downgrade restores the old shapes and refuses while any ``reading``
row exists.
"""
from __future__ import annotations

from alembic import op


revision = "0006_reading_rankings"
down_revision = "0005_readings"
branch_labels = None
depends_on = None


_RANKING_ENTRIES_NEW = """
CREATE TABLE ranking_entries_new (
  sentence_id TEXT NOT NULL,
  position INT NOT NULL CHECK (position >= 1),
  rank INT NOT NULL CHECK (rank >= 1),
  tied_with_above INT NOT NULL DEFAULT 0 CHECK (tied_with_above IN (0, 1)),
  candidate_kind TEXT NOT NULL CHECK (candidate_kind IN (
    'translation', 'claude', 'reading'
  )),
  translation_name TEXT,
  translation_verse_range TEXT,
  claude_candidate_id INTEGER,
  reading_id TEXT,
  PRIMARY KEY (sentence_id, position),
  FOREIGN KEY (sentence_id) REFERENCES rankings(sentence_id) ON DELETE CASCADE,
  FOREIGN KEY (claude_candidate_id) REFERENCES claude_candidates(candidate_id),
  FOREIGN KEY (reading_id) REFERENCES readings(id),
  CHECK (
    (
      candidate_kind = 'translation'
      AND translation_name IS NOT NULL
      AND claude_candidate_id IS NULL
      AND reading_id IS NULL
    )
    OR (
      candidate_kind = 'claude'
      AND claude_candidate_id IS NOT NULL
      AND translation_name IS NULL
      AND reading_id IS NULL
    )
    OR (
      candidate_kind = 'reading'
      AND reading_id IS NOT NULL
      AND translation_name IS NULL
      AND claude_candidate_id IS NULL
    )
  )
)
"""

_TIE_BREAK_DECISIONS_NEW = """
CREATE TABLE tie_break_decisions_new (
  sentence_id TEXT NOT NULL,
  resolved_at TEXT NOT NULL,
  winner_kind TEXT NOT NULL CHECK (winner_kind IN (
    'translation', 'claude', 'reading'
  )),
  winner_translation_name TEXT,
  winner_translation_verse_range TEXT,
  winner_claude_candidate_id INTEGER,
  tied_against_json TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT 'tie-broken-by-Gavin',
  version INT NOT NULL DEFAULT 1 CHECK (version >= 1),
  winner_reading_id TEXT,
  PRIMARY KEY (sentence_id, resolved_at),
  FOREIGN KEY (sentence_id) REFERENCES sentences(sentence_id),
  FOREIGN KEY (winner_claude_candidate_id) REFERENCES claude_candidates(candidate_id),
  FOREIGN KEY (winner_reading_id) REFERENCES readings(id),
  CHECK (
    (
      winner_kind = 'translation'
      AND winner_translation_name IS NOT NULL
      AND winner_claude_candidate_id IS NULL
      AND winner_reading_id IS NULL
    )
    OR (
      winner_kind = 'claude'
      AND winner_claude_candidate_id IS NOT NULL
      AND winner_translation_name IS NULL
      AND winner_reading_id IS NULL
    )
    OR (
      winner_kind = 'reading'
      AND winner_reading_id IS NOT NULL
      AND winner_translation_name IS NULL
      AND winner_claude_candidate_id IS NULL
    )
  )
)
"""

_RANKING_ENTRIES_OLD = """
CREATE TABLE ranking_entries_old (
  sentence_id TEXT NOT NULL,
  position INT NOT NULL CHECK (position >= 1),
  rank INT NOT NULL CHECK (rank >= 1),
  tied_with_above INT NOT NULL DEFAULT 0 CHECK (tied_with_above IN (0, 1)),
  candidate_kind TEXT NOT NULL CHECK (candidate_kind IN ('translation', 'claude')),
  translation_name TEXT,
  translation_verse_range TEXT,
  claude_candidate_id INTEGER,
  PRIMARY KEY (sentence_id, position),
  FOREIGN KEY (sentence_id) REFERENCES rankings(sentence_id) ON DELETE CASCADE,
  FOREIGN KEY (claude_candidate_id) REFERENCES claude_candidates(candidate_id),
  CHECK (
    (candidate_kind = 'translation' AND translation_name IS NOT NULL AND claude_candidate_id IS NULL)
    OR
    (candidate_kind = 'claude' AND claude_candidate_id IS NOT NULL AND translation_name IS NULL)
  )
)
"""

_TIE_BREAK_DECISIONS_OLD = """
CREATE TABLE tie_break_decisions_old (
  sentence_id TEXT NOT NULL,
  resolved_at TEXT NOT NULL,
  winner_kind TEXT NOT NULL CHECK (winner_kind IN ('translation', 'claude')),
  winner_translation_name TEXT,
  winner_translation_verse_range TEXT,
  winner_claude_candidate_id INTEGER,
  tied_against_json TEXT NOT NULL,
  reason TEXT NOT NULL DEFAULT 'tie-broken-by-Gavin',
  version INT NOT NULL DEFAULT 1 CHECK (version >= 1),
  PRIMARY KEY (sentence_id, resolved_at),
  FOREIGN KEY (sentence_id) REFERENCES sentences(sentence_id),
  FOREIGN KEY (winner_claude_candidate_id) REFERENCES claude_candidates(candidate_id),
  CHECK (
    (winner_kind = 'translation' AND winner_translation_name IS NOT NULL AND winner_claude_candidate_id IS NULL)
    OR
    (winner_kind = 'claude' AND winner_claude_candidate_id IS NOT NULL AND winner_translation_name IS NULL)
  )
)
"""


def _check_foreign_keys(bind: object) -> None:
    violations = bind.exec_driver_sql("PRAGMA foreign_key_check").fetchall()  # type: ignore[attr-defined]
    if violations:
        raise RuntimeError(
            f"migration 0006 left foreign key violations: {violations}"
        )


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("PRAGMA foreign_keys=OFF")
    try:
        op.execute(_RANKING_ENTRIES_NEW)
        op.execute(
            """
            INSERT INTO ranking_entries_new (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range,
                claude_candidate_id, reading_id
            )
            SELECT sentence_id, position, rank, tied_with_above, candidate_kind,
                   translation_name, translation_verse_range,
                   claude_candidate_id, NULL
            FROM ranking_entries
            """
        )
        op.execute("DROP TABLE ranking_entries")
        op.execute(
            "ALTER TABLE ranking_entries_new RENAME TO ranking_entries"
        )
        op.execute(
            "CREATE INDEX idx_re_candidate ON ranking_entries (claude_candidate_id) "
            "WHERE claude_candidate_id IS NOT NULL"
        )
        op.execute(
            "CREATE UNIQUE INDEX ux_re_sentence_reading "
            "ON ranking_entries (sentence_id, reading_id) "
            "WHERE reading_id IS NOT NULL"
        )

        op.execute(_TIE_BREAK_DECISIONS_NEW)
        op.execute(
            """
            INSERT INTO tie_break_decisions_new (
                sentence_id, resolved_at, winner_kind,
                winner_translation_name, winner_translation_verse_range,
                winner_claude_candidate_id, tied_against_json, reason, version,
                winner_reading_id
            )
            SELECT sentence_id, resolved_at, winner_kind,
                   winner_translation_name, winner_translation_verse_range,
                   winner_claude_candidate_id, tied_against_json, reason, version,
                   NULL
            FROM tie_break_decisions
            """
        )
        op.execute("DROP TABLE tie_break_decisions")
        op.execute(
            "ALTER TABLE tie_break_decisions_new RENAME TO tie_break_decisions"
        )
        op.execute(
            "CREATE INDEX idx_tbd_sentence "
            "ON tie_break_decisions (sentence_id, resolved_at DESC)"
        )
        _check_foreign_keys(bind)
    finally:
        op.execute("PRAGMA foreign_keys=ON")


def downgrade() -> None:
    bind = op.get_bind()
    entry = bind.exec_driver_sql(  # type: ignore[attr-defined]
        "SELECT sentence_id, position, reading_id FROM ranking_entries "
        "WHERE candidate_kind = 'reading' LIMIT 1"
    ).fetchone()
    if entry is not None:
        raise RuntimeError(
            "migration 0006 downgrade refused: ranking_entries still has a "
            f"reading row (sentence={entry[0]!r}, reading_id={entry[2]!r})"
        )
    tie = bind.exec_driver_sql(  # type: ignore[attr-defined]
        "SELECT sentence_id, resolved_at, winner_reading_id "
        "FROM tie_break_decisions WHERE winner_kind = 'reading' LIMIT 1"
    ).fetchone()
    if tie is not None:
        raise RuntimeError(
            "migration 0006 downgrade refused: tie_break_decisions still has a "
            f"reading row (sentence={tie[0]!r}, reading_id={tie[2]!r})"
        )

    op.execute("PRAGMA foreign_keys=OFF")
    try:
        op.execute(_RANKING_ENTRIES_OLD)
        op.execute(
            """
            INSERT INTO ranking_entries_old (
                sentence_id, position, rank, tied_with_above, candidate_kind,
                translation_name, translation_verse_range,
                claude_candidate_id
            )
            SELECT sentence_id, position, rank, tied_with_above, candidate_kind,
                   translation_name, translation_verse_range,
                   claude_candidate_id
            FROM ranking_entries
            """
        )
        op.execute("DROP TABLE ranking_entries")
        op.execute(
            "ALTER TABLE ranking_entries_old RENAME TO ranking_entries"
        )
        op.execute(
            "CREATE INDEX idx_re_candidate ON ranking_entries (claude_candidate_id) "
            "WHERE claude_candidate_id IS NOT NULL"
        )

        op.execute(_TIE_BREAK_DECISIONS_OLD)
        op.execute(
            """
            INSERT INTO tie_break_decisions_old (
                sentence_id, resolved_at, winner_kind,
                winner_translation_name, winner_translation_verse_range,
                winner_claude_candidate_id, tied_against_json, reason, version
            )
            SELECT sentence_id, resolved_at, winner_kind,
                   winner_translation_name, winner_translation_verse_range,
                   winner_claude_candidate_id, tied_against_json, reason, version
            FROM tie_break_decisions
            """
        )
        op.execute("DROP TABLE tie_break_decisions")
        op.execute(
            "ALTER TABLE tie_break_decisions_old RENAME TO tie_break_decisions"
        )
        op.execute(
            "CREATE INDEX idx_tbd_sentence "
            "ON tie_break_decisions (sentence_id, resolved_at DESC)"
        )
        _check_foreign_keys(bind)
    finally:
        op.execute("PRAGMA foreign_keys=ON")
