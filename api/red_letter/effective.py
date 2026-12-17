"""Canonical effective red-letter lookup.

This is the single source of truth for "is this sentence red letter?".
It depends only on ``sqlite3`` so both read-side services and the runner
can import it without pulling in the red-letter write service.

The CTE:
  1. Materialises chain heads (leaves: rows with no child).
  2. UNION ALLs source-anchored heads (gated on
     ``COALESCE(h.rejected, 0) = 0``) with manual-origin heads
     (``source_range_id IS NULL AND rejected = 0``).
  3. Falls back to the source range's bounds when no overlay edits the
     chain yet (``COALESCE(h.start_sentence_id, s.start_sentence_id)``).
"""
from __future__ import annotations

import sqlite3


_EFFECTIVE_SET_SQL = """
WITH overlay_heads AS (
  SELECT o.* FROM red_letter_overlays o
  WHERE NOT EXISTS (
    SELECT 1 FROM red_letter_overlays c WHERE c.parent_overlay_id = o.overlay_id
  )
)
SELECT
  COALESCE(h.start_sentence_id, s.start_sentence_id) AS start_sentence_id,
  COALESCE(h.start_word_offset, s.start_word_offset) AS start_word_offset,
  COALESCE(h.end_sentence_id, s.end_sentence_id) AS end_sentence_id,
  COALESCE(h.end_word_offset, s.end_word_offset) AS end_word_offset,
  COALESCE(h.origin, s.origin) AS origin,
  s.source_range_id AS source_range_id,
  h.overlay_id AS head_overlay_id
FROM red_letter_source_ranges s
LEFT JOIN overlay_heads h ON h.source_range_id = s.source_range_id
WHERE COALESCE(h.rejected, 0) = 0
UNION ALL
SELECT
  start_sentence_id,
  start_word_offset,
  end_sentence_id,
  end_word_offset,
  origin,
  NULL AS source_range_id,
  overlay_id AS head_overlay_id
FROM overlay_heads
WHERE source_range_id IS NULL AND rejected = 0
"""


def effective_red_letter_set(conn: sqlite3.Connection) -> set[str]:
    """Return every ``sentence_id`` flagged red by the effective-set CTE.

    Consumes both Berean source ranges (gated on the overlay head's
    ``rejected`` column) and manual-origin overlay heads.
    """
    rows = conn.execute(_EFFECTIVE_SET_SQL).fetchall()
    if not rows:
        return set()
    sentence_ids: set[str] = set()
    for row in rows:
        start_sid = row["start_sentence_id"]
        end_sid = row["end_sentence_id"]
        if start_sid is None or end_sid is None:
            continue
        sentence_ids.update(sentence_ids_between(conn, start_sid, end_sid))
    return sentence_ids


def sentence_ids_between(
    conn: sqlite3.Connection, start_id: str, end_id: str
) -> list[str]:
    """Resolve every sentence_id in the chapter-ordinal interval ``[start, end]``.

    Handles multi-sentence ranges within a chapter; cross-chapter ranges work
    too because the importer never authors them but the effective-set
    CTE shape is the same.
    """
    bookends = conn.execute(
        """
        SELECT sentence_id, chapter, ordinal_in_chapter
        FROM sentences
        WHERE sentence_id IN (?, ?)
        """,
        (start_id, end_id),
    ).fetchall()
    if start_id == end_id:
        return [start_id] if any(
            r["sentence_id"] == start_id for r in bookends
        ) else []
    if len(bookends) < 2:
        return []
    by_id = {r["sentence_id"]: r for r in bookends}
    start_row = by_id[start_id]
    end_row = by_id[end_id]
    rows = conn.execute(
        """
        SELECT sentence_id
        FROM sentences
        WHERE (chapter > ? OR (chapter = ? AND ordinal_in_chapter >= ?))
          AND (chapter < ? OR (chapter = ? AND ordinal_in_chapter <= ?))
        ORDER BY chapter, ordinal_in_chapter
        """,
        (
            start_row["chapter"],
            start_row["chapter"],
            start_row["ordinal_in_chapter"],
            end_row["chapter"],
            end_row["chapter"],
            end_row["ordinal_in_chapter"],
        ),
    ).fetchall()
    return [row["sentence_id"] for row in rows]
