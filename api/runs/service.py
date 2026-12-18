"""Read-side service functions for runs + candidates.

The static-site builder calls these directly per Hard decision #6;
``api.runs.routes`` is a thin adapter.
"""
from __future__ import annotations

import json
import sqlite3

from api.claude.sources_seen import sources_seen_from_json
from api.errors import DomainError
from api.runs.schemas import (
    CandidateResponse,
    RunListItem,
    RunListResponse,
    RunResponse,
    SentenceCandidatesResponse,
)


class RunNotFoundError(DomainError):
    status_code = 404
    code = "run_not_found"


def _item_status_counts(conn: sqlite3.Connection, run_id: str) -> dict[str, int]:
    rows = conn.execute(
        """
        SELECT status, COUNT(*) AS n
        FROM generation_run_items
        WHERE run_id=?
        GROUP BY status
        """,
        (run_id,),
    ).fetchall()
    counts: dict[str, int] = {
        "pending": 0,
        "running": 0,
        "completed": 0,
        "failed": 0,
        "cancelled": 0,
        "interrupted": 0,
    }
    for row in rows:
        counts[row["status"]] = int(row["n"])
    return counts


def _ordered_sentence_ids(conn: sqlite3.Connection, run_id: str) -> list[str]:
    rows = conn.execute(
        """
        SELECT sentence_id FROM generation_run_items
        WHERE run_id=? AND sentence_id IS NOT NULL
        ORDER BY ordinal
        """,
        (run_id,),
    ).fetchall()
    return [r["sentence_id"] for r in rows]


def _run_chapter(conn: sqlite3.Connection, run_id: str, scope_json: str) -> int | None:
    """Return the chapter number for a chapter-summary scope run, else None.

    Reads the chapter from ``generation_run_items.chapter`` first (it's
    set on the single chapter item); falls back to the scope_json
    discriminator if needed.
    """
    row = conn.execute(
        """
        SELECT chapter FROM generation_run_items
        WHERE run_id=? AND chapter IS NOT NULL
        ORDER BY ordinal LIMIT 1
        """,
        (run_id,),
    ).fetchone()
    if row is not None:
        return int(row["chapter"])
    try:
        scope = json.loads(scope_json)
    except (ValueError, TypeError):
        return None
    if isinstance(scope, dict) and scope.get("kind") == "chapter_summary":
        ch = scope.get("chapter")
        if isinstance(ch, int):
            return ch
    return None


def get_run(conn: sqlite3.Connection, run_id: str) -> RunResponse:
    row = conn.execute(
        """
        SELECT run_id, status, scope_json, style_prompt_version, source_set_id, model,
               estimated_worktree_count, parent_run_id, created_at,
               started_at, completed_at
        FROM generation_runs WHERE run_id=?
        """,
        (run_id,),
    ).fetchone()
    if row is None:
        raise RunNotFoundError(
            message=f"run {run_id!r} not found",
            details={"run_id": run_id},
        )
    counts = _item_status_counts(conn, run_id)
    items_count = sum(counts.values())
    sentence_ids = _ordered_sentence_ids(conn, run_id)
    chapter = _run_chapter(conn, run_id, row["scope_json"])
    return RunResponse(
        run_id=row["run_id"],
        status=row["status"],
        style_prompt_version=row["style_prompt_version"],
        source_set_id=row["source_set_id"],
        model=row["model"],
        items_count=items_count,
        items_completed=counts["completed"],
        items_failed=counts["failed"],
        items_pending=counts["pending"],
        items_running=counts["running"],
        items_cancelled=counts["cancelled"],
        items_interrupted=counts["interrupted"],
        estimated_worktree_count=int(row["estimated_worktree_count"]),
        sentence_ids=sentence_ids,
        chapter=chapter,
        parent_run_id=row["parent_run_id"],
        created_at=row["created_at"],
        started_at=row["started_at"],
        completed_at=row["completed_at"],
    )


def list_runs(conn: sqlite3.Connection, limit: int = 50) -> RunListResponse:
    rows = conn.execute(
        """
        SELECT run_id, status, style_prompt_version, source_set_id, model,
               estimated_worktree_count, created_at, completed_at
        FROM generation_runs
        ORDER BY created_at DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    out: list[RunListItem] = []
    for row in rows:
        counts = _item_status_counts(conn, row["run_id"])
        items_count = sum(counts.values())
        out.append(
            RunListItem(
                run_id=row["run_id"],
                status=row["status"],
                style_prompt_version=row["style_prompt_version"],
                source_set_id=row["source_set_id"],
                model=row["model"],
                items_count=items_count,
                items_completed=counts["completed"],
                items_failed=counts["failed"],
                estimated_worktree_count=int(row["estimated_worktree_count"]),
                created_at=row["created_at"],
                completed_at=row["completed_at"],
            )
        )
    return RunListResponse(runs=out, limit=limit)


def list_sentence_candidates(
    conn: sqlite3.Connection, sentence_id: str
) -> SentenceCandidatesResponse:
    rows = conn.execute(
        """
        SELECT cc.candidate_id, cc.sentence_id, cc.style_prompt_version,
               cc.source_set_id, cc.model, cc.generated_at, cc.candidate_text,
               cc.source_snapshot_hash, cc.hidden_bool, cc.latency_ms,
               ss.payload_json AS snapshot_payload_json
        FROM claude_candidates cc
        LEFT JOIN source_snapshots ss
          ON ss.snapshot_hash = cc.source_snapshot_hash
        WHERE cc.sentence_id=?
        ORDER BY cc.generated_at DESC, cc.candidate_id DESC
        """,
        (sentence_id,),
    ).fetchall()
    candidates = [
        CandidateResponse(
            candidate_id=int(row["candidate_id"]),
            sentence_id=row["sentence_id"],
            style_prompt_version=row["style_prompt_version"],
            source_set_id=row["source_set_id"],
            model=row["model"],
            generated_at=row["generated_at"],
            candidate_text=row["candidate_text"],
            source_snapshot_hash=row["source_snapshot_hash"],
            hidden_bool=bool(row["hidden_bool"]),
            latency_ms=int(row["latency_ms"]) if row["latency_ms"] is not None else None,
            sources_seen=sources_seen_from_json(row["snapshot_payload_json"]),
        )
        for row in rows
    ]
    return SentenceCandidatesResponse(sentence_id=sentence_id, candidates=candidates)
