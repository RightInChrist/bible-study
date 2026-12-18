"""The one reimport transaction in the exact order of plan §4D-iv."""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from api.admin import orphan_summary
from api.admin.delete import delete_sentence_work
from api.admin.dispositions import (
    DispositionPlan,
    RemapTextChangeRecord,
    build_text_change_records,
    validate_and_plan,
    write_sentence_text_changes,
)
from api.admin.orphans import (
    BoundsRewrite,
    CosmeticChange,
    OrphanSet,
    RangeChange,
    align_connection_with_stage,
    compute_orphan_set,
    load_fixture_stage,
)
from api.admin.range_apply import apply_bound_mapping, apply_range_dispositions
from api.admin.readings_reimport import (
    apply_reading_moves,
    apply_remapped_reading_states,
    plan_reading_reimport,
    rematch_unmatched_readings,
    verify_readings_precommit,
)
from api.admin.remap import (
    apply_remap,
    deduplicate_hidden_combos,
    deduplicate_hidden_recipes,
    find_remap_conflicts,
)
from api.admin.reimport_errors import (
    BackupFailedError,
    FixtureHashMismatchError,
    ForeignKeyViolationError,
    OrphansChangedError,
    OrphansDetectedError,
    OverlayRangeEmptiedError,
    ReimportFailedError,
    RemapConflictError,
    RunsActiveError,
    attach_backup_path,
)
from api.admin.schemas import OrphanSummary, RangeDisposition, SentenceDisposition
from api.admin.text_changes import (
    apply_unattached_text_changes,
    plan_unattached_text_changes,
)
from api.db import backup as backup_module
from api.db.connection import open_connection
from api.errors import DomainError
from api.importer import runner as importer_runner
from api.importer.errors import FixtureImportError
from api.importer.runner import ImportResult
from api.logging import get_logger
from api.red_letter.effective import effective_red_letter_set


_logger = get_logger("bible_study.admin.reimport")


@dataclass(frozen=True)
class TransactionOutcome:
    backup_path: Path | None
    import_result: ImportResult
    cosmetic_changes: list[CosmeticChange]
    remap_text_changes: list[RemapTextChangeRecord]
    overlay_bounds_rewritten: list[BoundsRewrite]
    range_changes: list[RangeChange]
    remapped: int
    deleted: int
    red_letter_effective_before: int
    red_letter_effective_after: int
    readings_moved: int
    readings_placed: int
    readings_unmatched: int
    readings_rematched: int


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _active_run_ids(conn: sqlite3.Connection) -> list[str]:
    rows = conn.execute(
        """
        SELECT run_id FROM generation_runs
        WHERE status IN ('pending', 'running')
        ORDER BY run_id
        """
    ).fetchall()
    return [str(row["run_id"]) for row in rows]


def _summary(orphan_set: OrphanSet) -> OrphanSummary:
    return orphan_summary.orphan_set_to_summary(orphan_set)


def _rewrites_with_rejects(
    orphan_set: OrphanSet, plan: DispositionPlan
) -> list[BoundsRewrite]:
    rewrites = list(orphan_set.overlay_bounds_rewritten)
    for orphan in orphan_set.orphan_ranges:
        disposition = plan.range_dispositions.get(orphan.range_key)
        if disposition is None or disposition.action != "reject":
            continue
        mapped = orphan.mapped_old_bounds
        if mapped is None or mapped == orphan.old_bounds:
            continue
        rewrites.append(
            BoundsRewrite(
                row_kind="source_range",
                overlay_id=None,
                source_range_id=orphan.source_range_id,
                range_key=orphan.range_key,
                old_bounds=orphan.old_bounds,
                new_bounds=mapped,
            )
        )
    rewrites.sort(
        key=lambda r: (
            r.row_kind,
            r.overlay_id if r.overlay_id is not None else -1,
            r.source_range_id if r.source_range_id is not None else -1,
        )
    )
    return rewrites


def run_reimport_transaction(
    *,
    project_root: Path,
    db_path: Path,
    initial_fingerprint: str | None,
    sentence_dispositions: Mapping[str, SentenceDisposition | dict[str, object]] | None,
    range_dispositions: Mapping[str, RangeDisposition | dict[str, object]] | None,
) -> TransactionOutcome:
    stage = load_fixture_stage(project_root)
    conn = open_connection(db_path)
    in_transaction = False
    backup_path: Path | None = None
    try:
        conn.execute("BEGIN IMMEDIATE")
        in_transaction = True
        conn.execute("PRAGMA defer_foreign_keys = ON")

        active = _active_run_ids(conn)
        if active:
            raise RunsActiveError(active)

        effective_before = len(effective_red_letter_set(conn))

        dependent_work = backup_module.has_dependent_work(conn)
        if dependent_work:
            try:
                backup_path = backup_module.backup_now(db_path, "pre-reimport")
            except Exception as exc:
                raise BackupFailedError(str(exc)) from exc

        fresh_set = compute_orphan_set(conn, project_root)
        if fresh_set.total > 0 and initial_fingerprint is None:
            raise OrphansDetectedError(_summary(fresh_set))
        if (
            initial_fingerprint is not None
            and fresh_set.fingerprint != initial_fingerprint
        ):
            raise OrphansChangedError(_summary(fresh_set))
        if fresh_set.emptied_ranges:
            raise OverlayRangeEmptiedError(
                [
                    {
                        "row_kind": item.row_kind,
                        "overlay_id": item.overlay_id,
                        "source_range_id": item.source_range_id,
                        "range_key": item.range_key,
                        "reason": item.reason,
                    }
                    for item in fresh_set.emptied_ranges
                ]
            )
        plan = validate_and_plan(
            conn,
            orphan_set=fresh_set,
            stage=stage,
            sentence_dispositions=sentence_dispositions,
            range_dispositions=range_dispositions,
        )
        conflicts = find_remap_conflicts(
            conn, plan.remap, set(plan.delete_ids)
        )
        if conflicts:
            raise RemapConflictError(conflicts)

        alignment = align_connection_with_stage(conn, stage)
        unattached_moves = plan_unattached_text_changes(
            conn,
            alignment,
            {orphan.sentence_id_old for orphan in fresh_set.orphan_sentences},
        )
        rewrites = _rewrites_with_rejects(fresh_set, plan)
        reading_plan = plan_reading_reimport(
            conn,
            alignment,
            plan.remap,
            plan.delete_ids,
        )
        stage_texts = {
            ref.sentence_id: ref.text for ref in stage.sentences
        }

        # Apply sentence dispositions: deletes first, then the two-phase remap.
        delete_sentence_work(conn, plan.delete_ids)
        deduplicate_hidden_combos(conn, plan.remap, set(plan.delete_ids))
        deduplicate_hidden_recipes(conn, plan.remap, set(plan.delete_ids))
        apply_remap(conn, plan.remap)
        remap_moved, readings_placed = apply_remapped_reading_states(
            conn,
            reading_plan.remapped_readings,
            stage_texts,
        )
        apply_unattached_text_changes(conn, unattached_moves)

        # Then overlay-bound mapping, then range dispositions.
        apply_bound_mapping(conn, rewrites)
        apply_range_dispositions(conn, fresh_set, plan, stage)

        # Import on A, inside this same transaction.
        import_result = importer_runner.import_fixtures(
            project_root=project_root, conn=conn
        )

        move_stats = apply_reading_moves(conn, reading_plan.moves)
        readings_rematched = rematch_unmatched_readings(
            conn,
            reading_plan.already_unmatched,
            import_result.fixture_version,
        )
        verify_readings_precommit(conn)

        cosmetic_changes, remap_text_changes = build_text_change_records(
            fresh_set, plan, stage
        )
        write_sentence_text_changes(
            conn,
            cosmetic_changes=cosmetic_changes,
            remap_changes=remap_text_changes,
            fixture_version=import_result.fixture_version,
            recorded_at=_utc_now(),
        )

        violations = conn.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            raise ForeignKeyViolationError(
                _summary(fresh_set), [list(row) for row in violations]
            )

        effective_after = len(effective_red_letter_set(conn))
        conn.execute("COMMIT")
        in_transaction = False
        return TransactionOutcome(
            backup_path=backup_path,
            import_result=import_result,
            cosmetic_changes=cosmetic_changes,
            remap_text_changes=remap_text_changes,
            overlay_bounds_rewritten=rewrites,
            range_changes=list(fresh_set.range_changes),
            remapped=len(plan.remap),
            deleted=len(plan.delete_ids),
            red_letter_effective_before=effective_before,
            red_letter_effective_after=effective_after,
            readings_moved=remap_moved + move_stats.moved,
            readings_placed=readings_placed,
            readings_unmatched=(
                len(reading_plan.deleted_reading_ids) + move_stats.unmatched
            ),
            readings_rematched=readings_rematched,
        )
    except Exception as exc:
        if in_transaction:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                _logger.error(
                    "reimport.rollback_failed",
                    extra={"error": str(exc)},
                )
        if isinstance(exc, DomainError):
            raise attach_backup_path(exc, backup_path) from exc
        if isinstance(exc, FixtureImportError):
            if exc.code == "fixture_hash_mismatch":
                error: DomainError = FixtureHashMismatchError(
                    list(exc.details.get("errors", []))  # type: ignore[arg-type]
                )
            else:
                error = ReimportFailedError(exc.message, backup_path=backup_path)
            raise error from exc
        raise ReimportFailedError(str(exc), backup_path=backup_path) from exc
    finally:
        conn.close()


__all__ = ["TransactionOutcome", "run_reimport_transaction"]
