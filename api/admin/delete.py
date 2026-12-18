"""Child-first deletion of a sentence's dependent work (plan §4D-iii)."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable


def _delete_candidate_ids(
    conn: sqlite3.Connection, sentence_id: str
) -> list[int]:
    return [
        int(row[0])
        for row in conn.execute(
            "SELECT candidate_id FROM claude_candidates WHERE sentence_id = ? "
            "ORDER BY candidate_id",
            (sentence_id,),
        ).fetchall()
    ]


def _delete_by_candidate_ids(
    conn: sqlite3.Connection, table: str, column: str, candidate_ids: list[int]
) -> None:
    if not candidate_ids:
        return
    placeholders = ",".join("?" for _ in candidate_ids)
    conn.execute(
        f"DELETE FROM {table} WHERE {column} IN ({placeholders})",
        tuple(candidate_ids),
    )


def _delete_reading_ids(
    conn: sqlite3.Connection, sentence_id: str
) -> list[str]:
    return [
        str(row[0])
        for row in conn.execute(
            "SELECT id FROM readings WHERE sentence_id = ? ORDER BY id",
            (sentence_id,),
        ).fetchall()
    ]


def _delete_by_reading_ids(
    conn: sqlite3.Connection, table: str, column: str, reading_ids: list[str]
) -> None:
    if not reading_ids:
        return
    placeholders = ",".join("?" for _ in reading_ids)
    conn.execute(
        f"DELETE FROM {table} WHERE {column} IN ({placeholders})",
        tuple(reading_ids),
    )


def delete_sentence_work(
    conn: sqlite3.Connection, sentence_ids: Iterable[str]
) -> None:
    """Delete dependent work for each old sentence, child-first."""
    for sentence_id in sorted(set(sentence_ids)):
        candidate_ids = _delete_candidate_ids(conn, sentence_id)
        reading_ids = _delete_reading_ids(conn, sentence_id)

        # 1. ranking_entries and tie_break_decisions: own rows plus rows
        # referencing the sentence's candidates.
        conn.execute(
            "DELETE FROM ranking_entries WHERE sentence_id = ?", (sentence_id,)
        )
        _delete_by_candidate_ids(
            conn, "ranking_entries", "claude_candidate_id", candidate_ids
        )
        _delete_by_reading_ids(
            conn, "ranking_entries", "reading_id", reading_ids
        )
        conn.execute(
            "DELETE FROM tie_break_decisions WHERE sentence_id = ?", (sentence_id,)
        )
        _delete_by_candidate_ids(
            conn,
            "tie_break_decisions",
            "winner_claude_candidate_id",
            candidate_ids,
        )
        _delete_by_reading_ids(
            conn,
            "tie_break_decisions",
            "winner_reading_id",
            reading_ids,
        )

        # 2. rankings
        conn.execute("DELETE FROM rankings WHERE sentence_id = ?", (sentence_id,))

        # 3. hidden_combos and hidden_recipes
        conn.execute(
            "DELETE FROM hidden_combos WHERE sentence_id = ?", (sentence_id,)
        )
        conn.execute(
            "DELETE FROM hidden_recipes WHERE sentence_id = ?", (sentence_id,)
        )
        conn.execute(
            """
            UPDATE readings
            SET sentence_id = NULL, match_state = 'unmatched'
            WHERE sentence_id = ?
            """,
            (sentence_id,),
        )

        # 4. generation_run_items (deleted, never NULLed — the CHECK forbids
        # a completed per-sentence item without a candidate).
        conn.execute(
            "DELETE FROM generation_run_items WHERE sentence_id = ?",
            (sentence_id,),
        )
        _delete_by_candidate_ids(
            conn, "generation_run_items", "candidate_id", candidate_ids
        )

        # 5. claude_candidates
        conn.execute(
            "DELETE FROM claude_candidates WHERE sentence_id = ?", (sentence_id,)
        )

        # 6. non-CHAPTER_BUNDLE snapshots no remaining candidate references.
        conn.execute(
            """
            DELETE FROM source_snapshots
            WHERE sentence_id = ?
              AND source_set_id != 'CHAPTER_BUNDLE'
              AND NOT EXISTS (
                  SELECT 1 FROM claude_candidates c
                  WHERE c.source_snapshot_hash = source_snapshots.snapshot_hash
              )
            """,
            (sentence_id,),
        )

        # 7. sentence_text_changes
        conn.execute(
            "DELETE FROM sentence_text_changes WHERE sentence_id = ?",
            (sentence_id,),
        )


__all__ = ["delete_sentence_work"]
