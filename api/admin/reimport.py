"""Safe reimport service: lock, preconditions, staging, one transaction (§4D)."""
from __future__ import annotations

import asyncio
import sqlite3
import time
from collections.abc import Mapping
from pathlib import Path

from api.admin.dispositions import validate_and_plan
from api.admin.orphan_summary import (
    bounds_rewrite_model,
    cosmetic_model,
    orphan_set_to_summary,
    range_change_model,
    remap_text_change_model,
)
from api.admin.orphans import (
    OrphanSet,
    compute_orphan_set,
    load_fixture_stage,
)
from api.admin.reimport_errors import (
    FixtureHashMismatchError,
    OrphansChangedError,
    OrphansDetectedError,
    OverlayRangeEmptiedError,
    RemapConflictError,
    RunsActiveError,
)
from api.admin.remap import find_remap_conflicts
from api.admin.schemas import (
    OrphanSummary,
    RangeDisposition,
    ReimportResponse,
    SentenceDisposition,
)
from api.admin.transaction import TransactionOutcome, run_reimport_transaction
from api.db import backup_retention as backup_retention_module
from api.db.connection import open_connection
from api.db.import_lock import acquire_import_lock
from api.importer.errors import FixtureImportError
from api.importer.manifest import (
    load_manifest,
    verify_manifest_files,
)
from api.importer.runner import has_loaded_readings
from api.logging import get_logger


_logger = get_logger("bible_study.admin.reimport")


def _summary(orphan_set: OrphanSet) -> OrphanSummary:
    return orphan_set_to_summary(orphan_set)


def _emptied_details(orphan_set: OrphanSet) -> list[dict[str, object]]:
    return [
        {
            "row_kind": item.row_kind,
            "overlay_id": item.overlay_id,
            "source_range_id": item.source_range_id,
            "range_key": item.range_key,
            "reason": item.reason,
        }
        for item in orphan_set.emptied_ranges
    ]


def _count_rows(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])


def _response_from_outcome(
    *,
    db_path: Path,
    outcome: TransactionOutcome,
    elapsed_ms: int,
) -> ReimportResponse:
    conn = open_connection(db_path)
    try:
        byzantine_count = _count_rows(conn, "byzantine_verses")
        english_count = _count_rows(conn, "english_verses")
        bib_count = _count_rows(conn, "bib_interlinear_words")
        prompt_count = _count_rows(conn, "style_prompts")
    finally:
        conn.close()
    return ReimportResponse(
        backup_path=(
            str(outcome.backup_path)
            if outcome.backup_path is not None
            else None
        ),
        fixture_version=outcome.import_result.fixture_version,
        files_imported=outcome.import_result.files_imported,
        sentences_built=outcome.import_result.sentences_built,
        words_built=outcome.import_result.words_built,
        byzantine_verses=byzantine_count,
        english_verses=english_count,
        bib_interlinear_words=bib_count,
        red_letter_source_ranges=outcome.import_result.red_letter_source_ranges,
        style_prompts=prompt_count,
        elapsed_ms=elapsed_ms,
        cosmetic_changes=[
            cosmetic_model(change) for change in outcome.cosmetic_changes
        ],
        remap_text_changes=[
            remap_text_change_model(
                sentence_id=change.sentence_id,
                sentence_id_old=change.sentence_id_old,
                kind=change.kind,
                old_text=change.old_text,
                new_text=change.new_text,
            )
            for change in outcome.remap_text_changes
        ],
        overlay_bounds_rewritten=[
            bounds_rewrite_model(change)
            for change in outcome.overlay_bounds_rewritten
        ],
        range_changes=[
            range_change_model(change) for change in outcome.range_changes
        ],
        remapped=outcome.remapped,
        deleted=outcome.deleted,
        red_letter_effective_before=outcome.red_letter_effective_before,
        red_letter_effective_after=outcome.red_letter_effective_after,
        readings_moved=outcome.readings_moved,
        readings_placed=outcome.readings_placed,
        readings_unmatched=outcome.readings_unmatched,
        readings_rematched=outcome.readings_rematched,
    )


async def run_reimport(
    *,
    project_root: Path,
    db_path: Path,
    force: bool,
    orphan_fingerprint: str | None = None,
    sentence_dispositions: (
        Mapping[str, SentenceDisposition | dict[str, object]] | None
    ) = None,
    range_dispositions: (
        Mapping[str, RangeDisposition | dict[str, object]] | None
    ) = None,
    refuse_loaded_readings: bool = False,
) -> ReimportResponse:
    """Orchestrate the full safe reimport (lock, preconditions, transaction)."""
    return await asyncio.to_thread(
        _locked_reimport_sync,
        project_root,
        db_path,
        force,
        orphan_fingerprint,
        sentence_dispositions,
        range_dispositions,
        refuse_loaded_readings,
    )


def _locked_reimport_sync(
    project_root: Path,
    db_path: Path,
    force: bool,
    orphan_fingerprint: str | None,
    sentence_dispositions: (
        Mapping[str, SentenceDisposition | dict[str, object]] | None
    ),
    range_dispositions: (
        Mapping[str, RangeDisposition | dict[str, object]] | None
    ),
    refuse_loaded_readings: bool = False,
) -> ReimportResponse:
    with acquire_import_lock(db_path):
        if refuse_loaded_readings:
            conn = open_connection(db_path)
            try:
                loaded = has_loaded_readings(conn)
            finally:
                conn.close()
            if loaded:
                raise FixtureImportError(
                    code="readings_loaded",
                    message=(
                        "readings are loaded; use re-import instead of the "
                        "plain importer"
                    ),
                )
        return _reimport_sync(
            project_root,
            db_path,
            force,
            orphan_fingerprint,
            sentence_dispositions,
            range_dispositions,
        )


def _preflight(
    *,
    conn: sqlite3.Connection,
    project_root: Path,
    force: bool,
    orphan_fingerprint: str | None,
    sentence_dispositions: (
        Mapping[str, SentenceDisposition | dict[str, object]] | None
    ),
    range_dispositions: (
        Mapping[str, RangeDisposition | dict[str, object]] | None
    ),
) -> OrphanSet:
    active_rows = conn.execute(
        """
        SELECT run_id FROM generation_runs
        WHERE status IN ('pending', 'running')
        ORDER BY run_id
        """
    ).fetchall()
    if active_rows:
        raise RunsActiveError([str(row["run_id"]) for row in active_rows])

    manifest_path = project_root / "fixtures" / "manifest.json"
    manifest = load_manifest(manifest_path)
    hash_errors = verify_manifest_files(manifest, project_root)
    if hash_errors:
        raise FixtureHashMismatchError(hash_errors)

    initial_set = compute_orphan_set(conn, project_root)
    if initial_set.total > 0:
        summary = _summary(initial_set)
        if not force:
            _logger.info(
                "import.orphans_detected",
                extra={"total": initial_set.total, "stage": "preflight"},
            )
            raise OrphansDetectedError(summary)
        if orphan_fingerprint is None:
            raise OrphansDetectedError(summary)
        if orphan_fingerprint != initial_set.fingerprint:
            raise OrphansChangedError(summary)
        stage = load_fixture_stage(project_root)
        plan = validate_and_plan(
            conn,
            orphan_set=initial_set,
            stage=stage,
            sentence_dispositions=sentence_dispositions,
            range_dispositions=range_dispositions,
        )
        conflicts = find_remap_conflicts(
            conn, plan.remap, set(plan.delete_ids)
        )
        if conflicts:
            raise RemapConflictError(conflicts)
    if initial_set.emptied_ranges:
        raise OverlayRangeEmptiedError(_emptied_details(initial_set))
    return initial_set


def _reimport_sync(
    project_root: Path,
    db_path: Path,
    force: bool,
    orphan_fingerprint: str | None = None,
    sentence_dispositions: (
        Mapping[str, SentenceDisposition | dict[str, object]] | None
    ) = None,
    range_dispositions: (
        Mapping[str, RangeDisposition | dict[str, object]] | None
    ) = None,
) -> ReimportResponse:
    started = time.monotonic()
    conn = open_connection(db_path)
    try:
        initial_set = _preflight(
            conn=conn,
            project_root=project_root,
            force=force,
            orphan_fingerprint=orphan_fingerprint,
            sentence_dispositions=sentence_dispositions,
            range_dispositions=range_dispositions,
        )
    finally:
        conn.close()

    outcome = run_reimport_transaction(
        project_root=project_root,
        db_path=db_path,
        initial_fingerprint=initial_set.fingerprint,
        sentence_dispositions=sentence_dispositions,
        range_dispositions=range_dispositions,
    )
    if outcome.backup_path is not None:
        try:
            backup_retention_module.prune_backups(db_path)
        except Exception as exc:
            _logger.error(
                "backup.prune_failed",
                extra={"reason": "pre-reimport", "error": str(exc)},
            )
    elapsed_ms = int((time.monotonic() - started) * 1000)
    return _response_from_outcome(
        db_path=db_path, outcome=outcome, elapsed_ms=elapsed_ms
    )


__all__ = ["run_reimport"]
