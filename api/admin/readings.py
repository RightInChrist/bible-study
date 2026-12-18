"""Read-only admin views over loaded readings."""
from __future__ import annotations

import sqlite3

from api.admin.schemas import (
    UnmatchedReadingItem,
    UnmatchedReadingMatchKey,
    UnmatchedReadingsResponse,
    UnmatchedVerseRange,
)
from bible_readings.schema import MatchKey


def list_unmatched_readings(
    conn: sqlite3.Connection,
) -> UnmatchedReadingsResponse:
    rows = conn.execute(
        """
        SELECT id, recipe_id, english, generated_at, match_key_json
        FROM readings
        WHERE match_state = 'unmatched'
        ORDER BY id
        """
    ).fetchall()
    items: list[UnmatchedReadingItem] = []
    for row in rows:
        key = MatchKey.model_validate_json(str(row[4]))
        items.append(
            UnmatchedReadingItem(
                id=str(row[0]),
                recipe_id=str(row[1]),
                english=str(row[2]),
                generated_at=str(row[3]),
                match_key=UnmatchedReadingMatchKey(
                    sentence_id=key.sentence_id,
                    verse_range=UnmatchedVerseRange(
                        start_chapter=key.verse_range.start_chapter,
                        start_verse=key.verse_range.start_verse,
                        end_chapter=key.verse_range.end_chapter,
                        end_verse=key.verse_range.end_verse,
                    ),
                    text_sblgnt=key.text_sblgnt,
                    fixture_version=key.fixture_version,
                ),
            )
        )
    return UnmatchedReadingsResponse(readings=items)


__all__ = ["list_unmatched_readings"]
