"""Sentence-id remap: post-remap conflict checks and two-phase moves (§4D-iii)."""
from __future__ import annotations

import sqlite3
from collections.abc import Collection, Mapping


_TRUE_SENTENCE_TABLES: tuple[str, ...] = (
    "rankings",
    "ranking_entries",
    "tie_break_decisions",
    "hidden_combos",
    "claude_candidates",
    "generation_run_items",
    "source_snapshots",
    "sentence_text_changes",
    "readings",
    "hidden_recipes",
)


def find_remap_conflicts(
    conn: sqlite3.Connection,
    remap: Mapping[str, str],
    deleted_ids: Collection[str],
) -> list[dict[str, object]]:
    """Return collisions in the post-remap state before any write."""
    conflicts: list[dict[str, object]] = []

    ranking_rows = conn.execute(
        "SELECT sentence_id FROM rankings ORDER BY sentence_id"
    ).fetchall()
    ranking_groups: dict[str, list[str]] = {}
    for row in ranking_rows:
        old_id = str(row[0])
        if old_id in deleted_ids:
            continue
        target = remap.get(old_id, old_id)
        ranking_groups.setdefault(target, []).append(old_id)
    for target, sources in sorted(ranking_groups.items()):
        if len(sources) > 1:
            conflicts.append(
                {
                    "table": "rankings",
                    "target_sentence_id": target,
                    "sources": sources,
                }
            )

    tie_rows = conn.execute(
        """
        SELECT sentence_id, resolved_at
        FROM tie_break_decisions
        ORDER BY sentence_id, resolved_at
        """
    ).fetchall()
    tie_groups: dict[tuple[str, str], list[str]] = {}
    for row in tie_rows:
        old_id = str(row[0])
        if old_id in deleted_ids:
            continue
        target = remap.get(old_id, old_id)
        tie_groups.setdefault((target, str(row[1])), []).append(old_id)
    for (target, resolved_at), sources in sorted(tie_groups.items()):
        if len(sources) > 1:
            conflicts.append(
                {
                    "table": "tie_break_decisions",
                    "target_sentence_id": target,
                    "resolved_at": resolved_at,
                    "sources": sources,
                }
            )
    return conflicts


def deduplicate_hidden_combos(
    conn: sqlite3.Connection,
    remap: Mapping[str, str],
    deleted_ids: Collection[str],
) -> None:
    """Merge hidden_combos rows that land on one target, earliest hidden_at."""
    rows = conn.execute(
        """
        SELECT sentence_id, style_prompt_version, source_set_id, model,
               hidden_at
        FROM hidden_combos
        ORDER BY sentence_id, style_prompt_version, source_set_id, model
        """
    ).fetchall()
    groups: dict[tuple[str, str, str, str], list[tuple[str, str]]] = {}
    for row in rows:
        old_id = str(row[0])
        if old_id in deleted_ids:
            continue
        target = remap.get(old_id, old_id)
        key = (target, str(row[1]), str(row[2]), str(row[3]))
        groups.setdefault(key, []).append((str(row[4]), old_id))

    for key, members in groups.items():
        if len(members) <= 1:
            continue
        members.sort(key=lambda item: (item[0], item[1]))
        winner_old_id = members[0][1]
        for _hidden_at, old_id in members[1:]:
            if old_id == winner_old_id and old_id == key[0]:
                continue
            conn.execute(
                """
                DELETE FROM hidden_combos
                WHERE sentence_id = ? AND style_prompt_version = ?
                  AND source_set_id = ? AND model = ?
                """,
                (old_id, key[1], key[2], key[3]),
            )


def deduplicate_hidden_recipes(
    conn: sqlite3.Connection,
    remap: Mapping[str, str],
    deleted_ids: Collection[str],
) -> None:
    """Merge hidden_recipes rows that land on one target, earliest hidden_at."""
    rows = conn.execute(
        """
        SELECT sentence_id, recipe_id, hidden_at
        FROM hidden_recipes
        ORDER BY sentence_id, recipe_id
        """
    ).fetchall()
    groups: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for row in rows:
        old_id = str(row[0])
        if old_id in deleted_ids:
            continue
        target = remap.get(old_id, old_id)
        key = (target, str(row[1]))
        groups.setdefault(key, []).append((str(row[2]), old_id))

    for key, members in groups.items():
        if len(members) <= 1:
            continue
        members.sort(key=lambda item: (item[0], item[1]))
        winner_old_id = members[0][1]
        for _hidden_at, old_id in members[1:]:
            if old_id == winner_old_id and old_id == key[0]:
                continue
            conn.execute(
                """
                DELETE FROM hidden_recipes
                WHERE sentence_id = ? AND recipe_id = ?
                """,
                (old_id, key[1]),
            )


def apply_remap(
    conn: sqlite3.Connection, remap: Mapping[str, str]
) -> None:
    """Move every sentence-keyed reference via temporary ids, then targets."""
    if not remap:
        return
    ordered = sorted(remap.items())
    for table in _TRUE_SENTENCE_TABLES:
        extra_where = ""
        if table == "source_snapshots":
            extra_where = " AND source_set_id != 'CHAPTER_BUNDLE'"
        for old_id, _target in ordered:
            conn.execute(
                f"UPDATE {table} SET sentence_id = ? WHERE sentence_id = ?"
                + extra_where,
                (f"~remap~{old_id}", old_id),
            )
        for old_id, target in ordered:
            conn.execute(
                f"UPDATE {table} SET sentence_id = ? WHERE sentence_id = ?"
                + extra_where,
                (target, f"~remap~{old_id}"),
            )


__all__ = [
    "apply_remap",
    "deduplicate_hidden_combos",
    "deduplicate_hidden_recipes",
    "find_remap_conflicts",
]
