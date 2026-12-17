"""Disposition validation and sentence text-change records (plan §4D-iii/ii)."""
from __future__ import annotations

import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

from api.admin.orphans import (
    CosmeticChange,
    FixtureStage,
    OrphanSet,
)
from api.admin.reimport_errors import (
    DispositionsIncompleteError,
    InvalidDispositionError,
    RangeReattachConflictError,
)
from api.admin.schemas import RangeDisposition, SentenceDisposition


@dataclass(frozen=True)
class DispositionPlan:
    remap: dict[str, str]
    delete_ids: tuple[str, ...]
    range_dispositions: dict[str, RangeDisposition]


@dataclass(frozen=True)
class RemapTextChangeRecord:
    sentence_id: str
    sentence_id_old: str
    kind: Literal["remap_text_changed", "remap_resegmented"]
    old_text: str
    new_text: str


def _sentence_disposition(value: object) -> SentenceDisposition:
    if isinstance(value, SentenceDisposition):
        return value
    return SentenceDisposition.model_validate(value)


def _range_disposition(value: object) -> RangeDisposition:
    if isinstance(value, RangeDisposition):
        return value
    return RangeDisposition.model_validate(value)


def _validate_reattach(
    conn: sqlite3.Connection,
    range_key: str,
    target_key: str,
    *,
    fixture_keys: set[str],
) -> None:
    if target_key == range_key:
        raise RangeReattachConflictError(
            "reattach target is the same source range",
            details={"range_key": range_key, "to_range_key": target_key},
        )
    if target_key not in fixture_keys:
        raise RangeReattachConflictError(
            f"reattach target range {target_key!r} is not in the new fixture",
            details={"range_key": range_key, "to_range_key": target_key},
        )
    target = conn.execute(
        "SELECT source_range_id FROM red_letter_source_ranges WHERE range_key = ?",
        (target_key,),
    ).fetchone()
    if target is None:
        return
    target_id = int(target[0])
    chain = conn.execute(
        "SELECT 1 FROM red_letter_overlays WHERE source_range_id = ? LIMIT 1",
        (target_id,),
    ).fetchone()
    if chain is not None:
        raise RangeReattachConflictError(
            f"reattach target range {target_key!r} already has an overlay chain",
            details={
                "range_key": range_key,
                "to_range_key": target_key,
                "target_source_range_id": target_id,
            },
        )


def validate_and_plan(
    conn: sqlite3.Connection,
    *,
    orphan_set: OrphanSet,
    stage: FixtureStage,
    sentence_dispositions: Mapping[str, object] | None,
    range_dispositions: Mapping[str, object] | None,
) -> DispositionPlan:
    """Check completeness and action compatibility; build the remap/delete plan."""
    raw_sentence = dict(sentence_dispositions or {})
    raw_range = dict(range_dispositions or {})

    missing_sentences = sorted(
        {
            orphan.sentence_id_old
            for orphan in orphan_set.orphan_sentences
        }
        - set(raw_sentence)
    )
    missing_ranges = sorted(
        {orphan.range_key for orphan in orphan_set.orphan_ranges}
        - set(raw_range)
    )
    if missing_sentences or missing_ranges:
        raise DispositionsIncompleteError(
            missing_sentence_ids=missing_sentences,
            missing_range_keys=missing_ranges,
        )

    live_ids = {ref.sentence_id for ref in stage.sentences}
    remap: dict[str, str] = {}
    delete_ids: list[str] = []
    for orphan in orphan_set.orphan_sentences:
        disposition = _sentence_disposition(
            raw_sentence[orphan.sentence_id_old]
        )
        if disposition.action == "delete":
            delete_ids.append(orphan.sentence_id_old)
            continue
        target = disposition.to
        assert target is not None
        if target not in live_ids:
            raise InvalidDispositionError(
                f"remap target {target!r} for {orphan.sentence_id_old!r} "
                "is not a live sentence in the new fixture",
                details={
                    "sentence_id_old": orphan.sentence_id_old,
                    "to": target,
                },
            )
        remap[orphan.sentence_id_old] = target

    fixture_keys = set(stage.range_bounds)
    reattach_sources: dict[str, list[str]] = {}
    checked_ranges: dict[str, RangeDisposition] = {}
    for orphan in orphan_set.orphan_ranges:
        disposition = _range_disposition(raw_range[orphan.range_key])
        if orphan.reason == "source_range_removed":
            allowed = {"reject", "reattach"}
        else:
            allowed = {"follow_source", "keep_overlay"}
        if disposition.action not in allowed:
            raise InvalidDispositionError(
                f"action {disposition.action!r} does not apply to "
                f"{orphan.reason} orphan {orphan.range_key!r}",
                details={
                    "range_key": orphan.range_key,
                    "reason": orphan.reason,
                    "action": disposition.action,
                    "allowed": sorted(allowed),
                },
            )
        if disposition.action == "reattach":
            assert disposition.to_range_key is not None
            _validate_reattach(
                conn,
                orphan.range_key,
                disposition.to_range_key,
                fixture_keys=fixture_keys,
            )
            reattach_sources.setdefault(
                disposition.to_range_key, []
            ).append(orphan.range_key)
        checked_ranges[orphan.range_key] = disposition

    for target_key, sources in sorted(reattach_sources.items()):
        if len(sources) > 1:
            ordered_sources = sorted(sources)
            raise RangeReattachConflictError(
                f"reattach target range {target_key!r} is named by more than "
                f"one range: {', '.join(ordered_sources)}",
                details={
                    "to_range_key": target_key,
                    "range_keys": ordered_sources,
                },
            )

    return DispositionPlan(
        remap=remap,
        delete_ids=tuple(sorted(delete_ids)),
        range_dispositions=checked_ranges,
    )


def build_text_change_records(
    orphan_set: OrphanSet,
    plan: DispositionPlan,
    stage: FixtureStage,
) -> tuple[list[CosmeticChange], list[RemapTextChangeRecord]]:
    stage_by_id = {ref.sentence_id: ref for ref in stage.sentences}
    orphan_ids = {o.sentence_id_old for o in orphan_set.orphan_sentences}
    kept_orphan_cosmetics: dict[str, str] = {}
    remap_records: list[RemapTextChangeRecord] = []
    for orphan in orphan_set.orphan_sentences:
        target = plan.remap.get(orphan.sentence_id_old)
        if target is None:
            continue
        new_text = stage_by_id[target].text
        if orphan.old_text == new_text:
            continue
        orphan_cosmetic = next(
            (
                change
                for change in orphan_set.cosmetic_changes
                if change.sentence_id_old == orphan.sentence_id_old
            ),
            None,
        )
        if orphan_cosmetic is not None and orphan_cosmetic.sentence_id == target:
            kept_orphan_cosmetics[orphan.sentence_id_old] = target
            continue
        kind: Literal["remap_text_changed", "remap_resegmented"] = (
            "remap_resegmented"
            if orphan.reason == "sentence_resegmented"
            else "remap_text_changed"
        )
        remap_records.append(
            RemapTextChangeRecord(
                sentence_id=target,
                sentence_id_old=orphan.sentence_id_old,
                kind=kind,
                old_text=orphan.old_text,
                new_text=new_text,
            )
        )
    cosmetics: list[CosmeticChange] = []
    for change in orphan_set.cosmetic_changes:
        if change.sentence_id_old not in orphan_ids:
            cosmetics.append(change)
        elif (
            kept_orphan_cosmetics.get(change.sentence_id_old)
            == change.sentence_id
        ):
            cosmetics.append(change)
    return cosmetics, remap_records


def write_sentence_text_changes(
    conn: sqlite3.Connection,
    *,
    cosmetic_changes: list[CosmeticChange],
    remap_changes: list[RemapTextChangeRecord],
    fixture_version: str,
    recorded_at: str,
) -> None:
    rows: list[tuple[object, ...]] = []
    for change in cosmetic_changes:
        rows.append(
            (
                change.sentence_id,
                "cosmetic",
                change.old_text,
                change.new_text,
                fixture_version,
                recorded_at,
            )
        )
    for change in remap_changes:
        rows.append(
            (
                change.sentence_id,
                change.kind,
                change.old_text,
                change.new_text,
                fixture_version,
                recorded_at,
            )
        )
    if not rows:
        return
    conn.executemany(
        """
        INSERT INTO sentence_text_changes (
            sentence_id, kind, old_text, new_text, fixture_version, recorded_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        rows,
    )


__all__ = [
    "DispositionPlan",
    "RemapTextChangeRecord",
    "build_text_change_records",
    "validate_and_plan",
    "write_sentence_text_changes",
]
