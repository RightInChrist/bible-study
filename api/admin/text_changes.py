"""Move or delete unattached sentence Greek-change history rows (§4D-ii/iii)."""
from __future__ import annotations

import sqlite3
from collections.abc import Collection
from dataclasses import dataclass

from api.admin.alignment import BookAlignment


@dataclass(frozen=True)
class UnattachedTextChangeMove:
    change_id: int
    target_sentence_id: str | None


def _aligned_target(
    alignment: BookAlignment, sentence_id: str
) -> str | None:
    classification = alignment.classification_for(sentence_id)
    if classification.suggested_target is not None:
        return classification.suggested_target
    if len(classification.aligned_new) == 1:
        return classification.aligned_new[0]
    return None


def plan_unattached_text_changes(
    conn: sqlite3.Connection,
    alignment: BookAlignment,
    orphan_sentence_ids: Collection[str],
) -> list[UnattachedTextChangeMove]:
    exempt = set(orphan_sentence_ids)
    rows = conn.execute(
        """
        SELECT change_id, sentence_id FROM sentence_text_changes
        ORDER BY change_id
        """
    ).fetchall()
    moves: list[UnattachedTextChangeMove] = []
    for row in rows:
        change_id = int(row[0])
        sentence_id = str(row[1])
        if sentence_id in exempt:
            continue
        target = _aligned_target(alignment, sentence_id)
        if target == sentence_id:
            continue
        moves.append(
            UnattachedTextChangeMove(
                change_id=change_id, target_sentence_id=target
            )
        )
    return moves


def apply_unattached_text_changes(
    conn: sqlite3.Connection,
    moves: list[UnattachedTextChangeMove],
) -> None:
    for move in moves:
        if move.target_sentence_id is None:
            conn.execute(
                "DELETE FROM sentence_text_changes WHERE change_id = ?",
                (move.change_id,),
            )
        else:
            conn.execute(
                "UPDATE sentence_text_changes SET sentence_id = ? "
                "WHERE change_id = ?",
                (move.target_sentence_id, move.change_id),
            )


__all__ = [
    "UnattachedTextChangeMove",
    "apply_unattached_text_changes",
    "plan_unattached_text_changes",
]
