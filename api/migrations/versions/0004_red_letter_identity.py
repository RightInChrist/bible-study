"""0004: stable red-letter range keys and sentence Greek-change history.

Revision ID: 0004_red_letter_identity
Revises: 0003_chapter_summaries
Create Date: 2026-09-23

Adds ``range_key`` (unique index) and ``retired_at`` to
``red_letter_source_ranges``, backfilling the key by matching the existing
row's note against the keyed fixture notes (unmatched rows get
``legacy-<source_range_id>``). Adds ``sentence_text_changes``.

The downgrade rebuilds ``red_letter_source_ranges`` (SQLite has no native
DROP COLUMN for the version this migration may run on) so it disables
foreign keys, rebuilds through ``batch_alter_table``, checks
``PRAGMA foreign_key_check`` and re-enables foreign keys. Rollback only.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "0004_red_letter_identity"
down_revision = "0003_chapter_summaries"
branch_labels = None
depends_on = None

_RANGE_KEY_INDEX = "ux_red_letter_source_ranges_range_key"

# Frozen copy of the keyed fixture's notes as of this migration. Do not
# import application fixtures here: migrations must not change when the
# fixture files change later.
_NOTE_TO_KEY: tuple[tuple[str, str], ...] = (
    (
        "Sermon on the Mount — Jesus' direct address from Matthew 5:3 "
        "(first beatitude) through 7:27 (parable of the wise/foolish "
        "builders). 7:28-29 is Matthew's narrative coda.",
        "sermon-on-the-mount",
    ),
    (
        '"Come to Me, all you who are weary and burdened" — three sayings '
        "of Jesus.",
        "come-to-me",
    ),
)


def _sql_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def upgrade() -> None:
    op.execute("ALTER TABLE red_letter_source_ranges ADD COLUMN range_key TEXT")
    op.execute("ALTER TABLE red_letter_source_ranges ADD COLUMN retired_at TEXT")

    cases = " ".join(
        f"WHEN {_sql_quote(note)} THEN {_sql_quote(key)}"
        for note, key in _NOTE_TO_KEY
    )
    op.execute(
        "UPDATE red_letter_source_ranges SET range_key = CASE note "
        f"{cases} ELSE NULL END"
    )
    op.execute(
        "UPDATE red_letter_source_ranges "
        "SET range_key = 'legacy-' || source_range_id "
        "WHERE range_key IS NULL"
    )
    op.execute(
        f"CREATE UNIQUE INDEX {_RANGE_KEY_INDEX} "
        "ON red_letter_source_ranges (range_key)"
    )

    op.execute(
        """
        CREATE TABLE sentence_text_changes (
          change_id INTEGER PRIMARY KEY AUTOINCREMENT,
          sentence_id TEXT NOT NULL REFERENCES sentences(sentence_id),
          kind TEXT NOT NULL CHECK (kind IN (
            'cosmetic', 'remap_text_changed', 'remap_resegmented'
          )),
          old_text TEXT NOT NULL,
          new_text TEXT NOT NULL,
          fixture_version TEXT NOT NULL,
          recorded_at TEXT NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_stc_sentence "
        "ON sentence_text_changes (sentence_id)"
    )


def downgrade() -> None:
    op.execute(f"DROP INDEX IF EXISTS {_RANGE_KEY_INDEX}")
    op.execute("DROP INDEX IF EXISTS idx_stc_sentence")
    op.execute("DROP TABLE IF EXISTS sentence_text_changes")

    # SQLite cannot drop a column referenced by the table's own rebuild
    # without turning foreign keys off. PRAGMA foreign_keys is a no-op
    # inside a transaction, so commit/rollback is managed by Alembic's
    # env; the pragma is issued before the batch rebuild starts.
    bind = op.get_bind()
    bind.exec_driver_sql("PRAGMA foreign_keys=OFF")
    try:
        with op.batch_alter_table(
            "red_letter_source_ranges",
            table_args=(sa.CheckConstraint("origin IN ('berean', 'manual')"),),
        ) as batch_op:
            batch_op.drop_column("range_key")
            batch_op.drop_column("retired_at")
        violations = bind.exec_driver_sql("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise RuntimeError(
                f"migration 0004 downgrade left foreign key violations: {violations}"
            )
    finally:
        bind.exec_driver_sql("PRAGMA foreign_keys=ON")
