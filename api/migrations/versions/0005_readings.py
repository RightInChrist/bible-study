"""0005_readings: recipes, readings, and hidden recipes for many readings.

Revision ID: 0005_readings
Revises: 0004_red_letter_identity
Create Date: 2026-12-17

Creates the storage the readings loader writes to (plan §4). Sentence foreign
keys have no ON DELETE action, like rankings and claude_candidates: a plain
re-import deletes and re-inserts every sentence, and an action would null or
delete readings at that moment.
"""
from __future__ import annotations

from alembic import op


revision = "0005_readings"
down_revision = "0004_red_letter_identity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE recipes (
          id TEXT PRIMARY KEY,
          name TEXT NOT NULL,
          harness TEXT NOT NULL,
          model TEXT NOT NULL,
          effort TEXT NOT NULL,
          prompt_id TEXT NOT NULL,
          prompt_sha256 TEXT NOT NULL,
          source_set_id TEXT NOT NULL,
          listener TEXT,
          body_json TEXT NOT NULL
        )
        """
    )

    op.execute(
        """
        CREATE TABLE readings (
          id TEXT PRIMARY KEY,
          sentence_id TEXT REFERENCES sentences(sentence_id),
          recipe_id TEXT NOT NULL REFERENCES recipes(id),
          english TEXT NOT NULL,
          body_json TEXT NOT NULL,
          model_ran TEXT NOT NULL,
          generated_at TEXT NOT NULL,
          source_sha256 TEXT NOT NULL,
          match_key_json TEXT NOT NULL,
          match_state TEXT NOT NULL CHECK (match_state IN (
            'matched', 'placed', 'unmatched'
          )),
          legacy_candidate_id INTEGER,
          CHECK (
            (sentence_id IS NULL AND match_state = 'unmatched')
            OR (
              sentence_id IS NOT NULL
              AND match_state IN ('matched', 'placed')
            )
          )
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_readings_sentence ON readings (sentence_id)"
    )

    op.execute(
        """
        CREATE TABLE hidden_recipes (
          sentence_id TEXT NOT NULL REFERENCES sentences(sentence_id),
          recipe_id TEXT NOT NULL,
          hidden_at TEXT NOT NULL,
          PRIMARY KEY (sentence_id, recipe_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS hidden_recipes")
    op.execute("DROP INDEX IF EXISTS idx_readings_sentence")
    op.execute("DROP TABLE IF EXISTS readings")
    op.execute("DROP TABLE IF EXISTS recipes")
