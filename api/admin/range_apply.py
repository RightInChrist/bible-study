"""Apply overlay-bound mapping and red-letter range dispositions (plan §4D-i/ii)."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime

from api.admin.alignment import RangeBounds
from api.admin.dispositions import DispositionPlan
from api.admin.orphans import BoundsRewrite, FixtureStage, OrphanSet
from api.admin.reimport_errors import RangeReattachConflictError


@dataclass(frozen=True)
class _Head:
    overlay_id: int
    rejected: bool
    origin: str
    version: int


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _chain_head(conn: sqlite3.Connection, source_range_id: int) -> _Head | None:
    rows = conn.execute(
        """
        SELECT overlay_id, parent_overlay_id, rejected, origin, version
        FROM red_letter_overlays
        WHERE source_range_id = ?
        ORDER BY overlay_id
        """,
        (source_range_id,),
    ).fetchall()
    if not rows:
        return None
    parents = {
        int(row["parent_overlay_id"])
        for row in rows
        if row["parent_overlay_id"] is not None
    }
    leaves = [row for row in rows if int(row["overlay_id"]) not in parents]
    if not leaves:
        leaves = rows
    head = max(leaves, key=lambda row: int(row["overlay_id"]))
    return _Head(
        overlay_id=int(head["overlay_id"]),
        rejected=bool(head["rejected"]),
        origin=str(head["origin"]),
        version=int(head["version"]),
    )


def _source_range_id(
    conn: sqlite3.Connection, range_key: str
) -> int | None:
    row = conn.execute(
        "SELECT source_range_id FROM red_letter_source_ranges WHERE range_key = ?",
        (range_key,),
    ).fetchone()
    if row is None:
        return None
    return int(row[0])


def apply_bound_mapping(
    conn: sqlite3.Connection, rewrites: list[BoundsRewrite]
) -> None:
    for rewrite in rewrites:
        new = rewrite.new_bounds
        if rewrite.row_kind == "overlay":
            conn.execute(
                """
                UPDATE red_letter_overlays
                SET start_sentence_id = ?, start_word_offset = ?,
                    end_sentence_id = ?, end_word_offset = ?
                WHERE overlay_id = ? AND rejected = 0
                """,
                (
                    new.start_sentence_id,
                    new.start_word_offset,
                    new.end_sentence_id,
                    new.end_word_offset,
                    rewrite.overlay_id,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE red_letter_source_ranges
                SET start_sentence_id = ?, start_word_offset = ?,
                    end_sentence_id = ?, end_word_offset = ?
                WHERE source_range_id = ?
                """,
                (
                    new.start_sentence_id,
                    new.start_word_offset,
                    new.end_sentence_id,
                    new.end_word_offset,
                    rewrite.source_range_id,
                ),
            )


def _insert_overlay(
    conn: sqlite3.Connection,
    *,
    parent_overlay_id: int | None,
    source_range_id: int,
    operation: str,
    bounds: RangeBounds | None,
    rejected: bool,
    origin: str,
    version: int,
    now: str,
) -> None:
    if bounds is None:
        start_sid = start_off = end_sid = end_off = None
    else:
        start_sid = bounds.start_sentence_id
        start_off = bounds.start_word_offset
        end_sid = bounds.end_sentence_id
        end_off = bounds.end_word_offset
    conn.execute(
        """
        INSERT INTO red_letter_overlays (
            parent_overlay_id, source_range_id, operation,
            start_sentence_id, start_word_offset,
            end_sentence_id, end_word_offset,
            rejected, origin, created_at, version
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            parent_overlay_id,
            source_range_id,
            operation,
            start_sid,
            start_off,
            end_sid,
            end_off,
            1 if rejected else 0,
            origin,
            now,
            version,
        ),
    )


def apply_range_dispositions(
    conn: sqlite3.Connection,
    orphan_set: OrphanSet,
    plan: DispositionPlan,
    stage: FixtureStage,
) -> None:
    by_key = {orphan.range_key: orphan for orphan in orphan_set.orphan_ranges}
    now = _utc_now()
    for range_key in sorted(plan.range_dispositions):
        disposition = plan.range_dispositions[range_key]
        orphan = by_key.get(range_key)
        if orphan is None:
            continue
        source_id = _source_range_id(conn, range_key)
        if source_id is None:
            continue
        if disposition.action == "reject":
            head = _chain_head(conn, source_id)
            if head is not None and not head.rejected:
                _insert_overlay(
                    conn,
                    parent_overlay_id=head.overlay_id,
                    source_range_id=source_id,
                    operation="reject",
                    bounds=None,
                    rejected=True,
                    origin=head.origin,
                    version=head.version + 1,
                    now=now,
                )
            conn.execute(
                "UPDATE red_letter_source_ranges SET retired_at = ? "
                "WHERE source_range_id = ?",
                (now, source_id),
            )
        elif disposition.action == "reattach":
            assert disposition.to_range_key is not None
            target_key = disposition.to_range_key
            target_row = conn.execute(
                "SELECT source_range_id FROM red_letter_source_ranges "
                "WHERE range_key = ?",
                (target_key,),
            ).fetchone()
            if target_row is None:
                bounds = stage.range_bounds.get(target_key)
                if bounds is None:
                    raise RangeReattachConflictError(
                        f"reattach target range {target_key!r} is not in the "
                        "new fixture",
                        details={
                            "range_key": range_key,
                            "to_range_key": target_key,
                        },
                    )
                cursor = conn.execute(
                    """
                    INSERT INTO red_letter_source_ranges (
                        start_sentence_id, start_word_offset,
                        end_sentence_id, end_word_offset,
                        origin, note, imported_at, range_key
                    ) VALUES (?, ?, ?, ?, 'manual', NULL, '', ?)
                    """,
                    (
                        bounds.start_sentence_id,
                        bounds.start_word_offset,
                        bounds.end_sentence_id,
                        bounds.end_word_offset,
                        target_key,
                    ),
                )
                target_id = int(cursor.lastrowid)
            else:
                target_id = int(target_row[0])
            chain = conn.execute(
                "SELECT 1 FROM red_letter_overlays WHERE source_range_id = ? LIMIT 1",
                (target_id,),
            ).fetchone()
            if chain is not None or target_id == source_id:
                raise RangeReattachConflictError(
                    f"reattach target range {target_key!r} "
                    "already has an overlay chain",
                    details={
                        "range_key": range_key,
                        "to_range_key": target_key,
                        "target_source_range_id": target_id,
                    },
                )
            conn.execute(
                "UPDATE red_letter_overlays SET source_range_id = ? "
                "WHERE source_range_id = ?",
                (target_id, source_id),
            )
        elif disposition.action == "follow_source":
            head = _chain_head(conn, source_id)
            if head is None:
                continue
            _insert_overlay(
                conn,
                parent_overlay_id=head.overlay_id,
                source_range_id=source_id,
                operation="create",
                bounds=orphan.new_bounds,
                rejected=False,
                origin=head.origin,
                version=head.version + 1,
                now=now,
            )
        else:
            # keep_overlay: nothing is written; the head's bounds keep winning.
            continue


__all__ = ["apply_bound_mapping", "apply_range_dispositions"]
