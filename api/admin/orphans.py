"""Read-only orphan pre-flight set for a fixture reimport (plan §4D-ii/iii).

Reads the live ``sentences`` list and every dependent-work reference from a
connection, stages the new fixture sentences and keyed red-letter ranges in
memory, aligns the old and new books via :mod:`api.admin.alignment`, and
returns the complete orphan set with a deterministic fingerprint. It never
writes to the connection.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass, fields, is_dataclass
from pathlib import Path
from typing import Literal

from api.admin.alignment import (
    BookAlignment,
    EmptiedBounds,
    MappedBounds,
    RangeBounds,
    SentenceClassification,
    SentenceRef,
    align_sentences,
    map_range_bounds,
)
from api.importer.manifest import find_file, load_manifest
from api.importer.red_letter import parse_red_letter_fixture_ranges
from api.importer.segmenter import segment_sblgnt, tokenize_greek


OrphanReason = Literal[
    "sentence_id_remapped",
    "sentence_text_changed",
    "sentence_resegmented",
    "sentence_removed",
]
RangeOrphanReason = Literal["source_range_removed", "source_range_changed"]


@dataclass(frozen=True)
class DependentCandidate:
    candidate_id: int
    style_prompt_version: str
    source_set_id: str
    model: str
    generated_at: str
    excerpt: str


@dataclass(frozen=True)
class DependentRanking:
    status: str
    entry_count: int
    has_tie_break: bool


@dataclass(frozen=True)
class SentenceDependents:
    candidates: tuple[DependentCandidate, ...] = ()
    ranking: DependentRanking | None = None
    tie_break_count: int = 0
    hidden_combo_count: int = 0
    hidden_recipe_count: int = 0
    run_item_count: int = 0
    snapshot_count: int = 0

    @property
    def has_dependent_work(self) -> bool:
        return bool(
            self.candidates
            or self.ranking is not None
            or self.tie_break_count
            or self.hidden_combo_count
            or self.hidden_recipe_count
            or self.run_item_count
            or self.snapshot_count
        )


@dataclass(frozen=True)
class OrphanSentence:
    sentence_id_old: str
    reason: OrphanReason
    classification: str
    aligned_old: tuple[str, ...]
    aligned_new: tuple[str, ...]
    old_text: str
    new_texts: tuple[str, ...]
    suggested_target: str | None
    alternatives: tuple[str, ...]
    dependents: SentenceDependents


@dataclass(frozen=True)
class OrphanRange:
    range_key: str
    reason: RangeOrphanReason
    old_bounds: RangeBounds
    new_bounds: RangeBounds | None
    head_overlay_id: int | None
    head_rejected: bool
    source_range_id: int
    mapped_old_bounds: RangeBounds | None = None


@dataclass(frozen=True)
class RangeChange:
    """A changed range whose rejected head means no disposition is needed."""

    range_key: str
    reason: RangeOrphanReason
    old_bounds: RangeBounds
    new_bounds: RangeBounds | None
    head_overlay_id: int | None
    head_rejected: bool
    source_range_id: int


@dataclass(frozen=True)
class CosmeticChange:
    sentence_id: str
    sentence_id_old: str
    old_text: str
    new_text: str


@dataclass(frozen=True)
class BoundsRewrite:
    row_kind: Literal["overlay", "source_range"]
    overlay_id: int | None
    source_range_id: int | None
    range_key: str | None
    old_bounds: RangeBounds
    new_bounds: RangeBounds


@dataclass(frozen=True)
class EmptiedRange:
    row_kind: Literal["overlay", "source_range"]
    overlay_id: int | None
    source_range_id: int | None
    range_key: str | None
    old_bounds: RangeBounds
    reason: str = "overlay_range_emptied"


@dataclass(frozen=True)
class OrphanSet:
    orphan_sentences: tuple[OrphanSentence, ...]
    orphan_ranges: tuple[OrphanRange, ...]
    cosmetic_changes: tuple[CosmeticChange, ...]
    overlay_bounds_rewritten: tuple[BoundsRewrite, ...]
    emptied_ranges: tuple[EmptiedRange, ...]
    range_changes: tuple[RangeChange, ...]
    fingerprint: str

    @property
    def total(self) -> int:
        return len(self.orphan_sentences) + len(self.orphan_ranges)

    @property
    def is_empty(self) -> bool:
        return self.total == 0


@dataclass(frozen=True)
class FixtureStage:
    sentences: tuple[SentenceRef, ...]
    range_bounds: dict[str, RangeBounds]


def _excerpt(text: str, max_chars: int = 200) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1] + "…"


def load_fixture_stage(project_root: Path) -> FixtureStage:
    """Stage the new fixture sentences and keyed red-letter ranges in memory."""
    manifest = load_manifest(project_root / "fixtures" / "manifest.json")
    sblgnt_path = project_root / find_file(manifest, "sblgnt-matthew").path
    sblgnt_text = sblgnt_path.read_text(encoding="utf-8")
    segmented = segment_sblgnt(sblgnt_text)
    refs: list[SentenceRef] = []
    sentence_index: dict[tuple[int, int], list[tuple[str, int]]] = {}
    for sentence in segmented:
        sentence_id = f"mat-{sentence.chapter}-{sentence.ordinal_in_chapter}"
        word_count = len(tokenize_greek(sentence.text))
        refs.append(SentenceRef(sentence_id, sentence.text, word_count))
        for verse_num in range(sentence.start_verse, sentence.end_verse + 1):
            sentence_index.setdefault(
                (sentence.start_chapter, verse_num), []
            ).append((sentence_id, word_count))
    red_letters_path = project_root / find_file(manifest, "red-letters-matthew").path
    entries = parse_red_letter_fixture_ranges(
        red_letters_path.read_text(encoding="utf-8"), sentence_index
    )
    range_bounds = {
        entry.key: RangeBounds(
            start_sentence_id=entry.start_sentence_id,
            start_word_offset=entry.start_word_offset,
            end_sentence_id=entry.end_sentence_id,
            end_word_offset=entry.end_word_offset,
        )
        for entry in entries
    }
    return FixtureStage(sentences=tuple(refs), range_bounds=range_bounds)


def _read_old_sentences(conn: sqlite3.Connection) -> tuple[SentenceRef, ...]:
    rows = conn.execute(
        """
        SELECT sentence_id, text_sblgnt, word_count
        FROM sentences
        ORDER BY chapter, ordinal_in_chapter
        """
    ).fetchall()
    return tuple(
        SentenceRef(str(row[0]), str(row[1]), int(row[2])) for row in rows
    )


def align_connection_with_stage(
    conn: sqlite3.Connection, stage: FixtureStage
) -> BookAlignment:
    """Align the live sentence list against a staged new sentence list."""
    return align_sentences(_read_old_sentences(conn), stage.sentences)


def align_connection_with_fixture(
    conn: sqlite3.Connection, project_root: Path
) -> BookAlignment:
    """Align the live sentence list against the fixture's new sentence list."""
    stage = load_fixture_stage(project_root)
    return align_connection_with_stage(conn, stage)


def _read_dependents(
    conn: sqlite3.Connection,
) -> dict[str, SentenceDependents]:
    candidates_by_sentence: dict[str, list[DependentCandidate]] = {}
    candidate_sentence_by_id: dict[int, str] = {}
    for row in conn.execute(
        """
        SELECT candidate_id, sentence_id, style_prompt_version, source_set_id,
               model, generated_at, candidate_text
        FROM claude_candidates
        ORDER BY candidate_id
        """
    ).fetchall():
        candidate_id = int(row[0])
        sentence_id = str(row[1])
        candidate_sentence_by_id[candidate_id] = sentence_id
        candidates_by_sentence.setdefault(sentence_id, []).append(
            DependentCandidate(
                candidate_id=candidate_id,
                style_prompt_version=str(row[2]),
                source_set_id=str(row[3]),
                model=str(row[4]),
                generated_at=str(row[5]),
                excerpt=_excerpt(str(row[6])),
            )
        )

    ranking_status: dict[str, str] = {}
    for row in conn.execute("SELECT sentence_id, status FROM rankings").fetchall():
        ranking_status[str(row[0])] = str(row[1])

    entry_counts: dict[str, int] = {}
    for row in conn.execute(
        "SELECT sentence_id, COUNT(*) FROM ranking_entries GROUP BY sentence_id"
    ).fetchall():
        entry_counts[str(row[0])] = int(row[1])

    tie_break_counts: dict[str, int] = {}
    for row in conn.execute(
        "SELECT sentence_id, COUNT(*) FROM tie_break_decisions GROUP BY sentence_id"
    ).fetchall():
        tie_break_counts[str(row[0])] = int(row[1])

    hidden_combo_counts: dict[str, int] = {}
    for row in conn.execute(
        "SELECT sentence_id, COUNT(*) FROM hidden_combos GROUP BY sentence_id"
    ).fetchall():
        hidden_combo_counts[str(row[0])] = int(row[1])

    hidden_recipe_counts: dict[str, int] = {}
    for row in conn.execute(
        "SELECT sentence_id, COUNT(*) FROM hidden_recipes GROUP BY sentence_id"
    ).fetchall():
        hidden_recipe_counts[str(row[0])] = int(row[1])

    run_items_by_sentence: dict[str, set[tuple[str, int]]] = {}
    for row in conn.execute(
        "SELECT run_id, ordinal, sentence_id, candidate_id FROM generation_run_items"
    ).fetchall():
        item_key = (str(row[0]), int(row[1]))
        sentence_id = row[2]
        if sentence_id is not None:
            run_items_by_sentence.setdefault(str(sentence_id), set()).add(item_key)
        candidate_id = row[3]
        if candidate_id is not None:
            candidate_sentence = candidate_sentence_by_id.get(int(candidate_id))
            if candidate_sentence is not None:
                run_items_by_sentence.setdefault(candidate_sentence, set()).add(
                    item_key
                )

    snapshot_counts: dict[str, int] = {}
    for row in conn.execute(
        """
        SELECT sentence_id, COUNT(*)
        FROM source_snapshots
        WHERE source_set_id != 'CHAPTER_BUNDLE'
        GROUP BY sentence_id
        """
    ).fetchall():
        snapshot_counts[str(row[0])] = int(row[1])

    sentence_ids = set(candidates_by_sentence) | set(ranking_status) | set(
        entry_counts
    ) | set(tie_break_counts) | set(hidden_combo_counts) | set(
        hidden_recipe_counts
    ) | set(run_items_by_sentence) | set(snapshot_counts)
    dependents: dict[str, SentenceDependents] = {}
    for sentence_id in sentence_ids:
        candidates = tuple(candidates_by_sentence.get(sentence_id, ()))
        tie_break_count = int(tie_break_counts.get(sentence_id, 0))
        ranking: DependentRanking | None = None
        if sentence_id in ranking_status:
            ranking = DependentRanking(
                status=ranking_status[sentence_id],
                entry_count=int(entry_counts.get(sentence_id, 0)),
                has_tie_break=tie_break_count > 0,
            )
        dependents[sentence_id] = SentenceDependents(
            candidates=candidates,
            ranking=ranking,
            tie_break_count=tie_break_count,
            hidden_combo_count=int(hidden_combo_counts.get(sentence_id, 0)),
            hidden_recipe_count=int(hidden_recipe_counts.get(sentence_id, 0)),
            run_item_count=len(run_items_by_sentence.get(sentence_id, set())),
            snapshot_count=int(snapshot_counts.get(sentence_id, 0)),
        )
    return dependents


def _classify_sentences(
    alignment: BookAlignment,
    dependents: dict[str, SentenceDependents],
) -> tuple[list[OrphanSentence], list[CosmeticChange]]:
    orphans: list[OrphanSentence] = []
    cosmetics: list[CosmeticChange] = []
    for classification in alignment.classifications:
        if classification.classification == "unchanged":
            continue
        dep = dependents.get(classification.old_sentence_id)
        if dep is None or not dep.has_dependent_work:
            continue
        if classification.classification == "cosmetic_change":
            cosmetics.append(
                CosmeticChange(
                    sentence_id=classification.old_sentence_id,
                    sentence_id_old=classification.old_sentence_id,
                    old_text=classification.old_text,
                    new_text=classification.new_texts[0],
                )
            )
            continue
        if (
            classification.classification == "sentence_id_remapped"
            and classification.cosmetic_change
            and classification.new_texts
        ):
            target = classification.suggested_target or classification.aligned_new[0]
            cosmetics.append(
                CosmeticChange(
                    sentence_id=target,
                    sentence_id_old=classification.old_sentence_id,
                    old_text=classification.old_text,
                    new_text=classification.new_texts[0],
                )
            )
        orphans.append(
            OrphanSentence(
                sentence_id_old=classification.old_sentence_id,
                reason=_orphan_reason(classification),
                classification=classification.classification,
                aligned_old=classification.aligned_old,
                aligned_new=classification.aligned_new,
                old_text=classification.old_text,
                new_texts=classification.new_texts,
                suggested_target=classification.suggested_target,
                alternatives=classification.alternatives,
                dependents=dep,
            )
        )
    return orphans, cosmetics


def _orphan_reason(classification: SentenceClassification) -> OrphanReason:
    reason = classification.classification
    if reason not in (
        "sentence_id_remapped",
        "sentence_text_changed",
        "sentence_resegmented",
        "sentence_removed",
    ):
        raise AssertionError(f"unexpected non-orphan classification {reason!r}")
    return reason


@dataclass(frozen=True)
class _RangeRow:
    source_range_id: int
    range_key: str
    bounds: RangeBounds
    retired_at: str | None


@dataclass(frozen=True)
class _OverlayHead:
    overlay_id: int
    rejected: bool


@dataclass(frozen=True)
class _OverlayRow:
    overlay_id: int
    parent_overlay_id: int | None
    source_range_id: int | None
    bounds: RangeBounds | None
    rejected: bool


def _read_ranges(conn: sqlite3.Connection) -> list[_RangeRow]:
    rows = conn.execute(
        """
        SELECT source_range_id, range_key, start_sentence_id, start_word_offset,
               end_sentence_id, end_word_offset, retired_at
        FROM red_letter_source_ranges
        ORDER BY source_range_id
        """
    ).fetchall()
    out: list[_RangeRow] = []
    for row in rows:
        source_range_id = int(row[0])
        raw_key = row[1]
        range_key = (
            str(raw_key) if raw_key is not None else f"legacy-{source_range_id}"
        )
        out.append(
            _RangeRow(
                source_range_id=source_range_id,
                range_key=range_key,
                bounds=RangeBounds(
                    start_sentence_id=str(row[2]),
                    start_word_offset=int(row[3]),
                    end_sentence_id=str(row[4]),
                    end_word_offset=int(row[5]),
                ),
                retired_at=str(row[6]) if row[6] is not None else None,
            )
        )
    return out


def _read_overlays(conn: sqlite3.Connection) -> list[_OverlayRow]:
    rows = conn.execute(
        """
        SELECT overlay_id, parent_overlay_id, source_range_id,
               start_sentence_id, start_word_offset,
               end_sentence_id, end_word_offset, rejected
        FROM red_letter_overlays
        ORDER BY overlay_id
        """
    ).fetchall()
    out: list[_OverlayRow] = []
    for row in rows:
        rejected = bool(row[7])
        bounds: RangeBounds | None = None
        if not rejected and row[3] is not None and row[5] is not None:
            bounds = RangeBounds(
                start_sentence_id=str(row[3]),
                start_word_offset=int(row[4]),
                end_sentence_id=str(row[5]),
                end_word_offset=int(row[6]),
            )
        out.append(
            _OverlayRow(
                overlay_id=int(row[0]),
                parent_overlay_id=(
                    int(row[1]) if row[1] is not None else None
                ),
                source_range_id=int(row[2]) if row[2] is not None else None,
                bounds=bounds,
                rejected=rejected,
            )
        )
    return out


def _chain_heads(
    overlays: list[_OverlayRow],
) -> dict[int, _OverlayHead]:
    by_range: dict[int, list[_OverlayRow]] = {}
    for overlay in overlays:
        if overlay.source_range_id is not None:
            by_range.setdefault(overlay.source_range_id, []).append(overlay)
    heads: dict[int, _OverlayHead] = {}
    for source_range_id, chain in by_range.items():
        parents = {
            o.parent_overlay_id
            for o in chain
            if o.parent_overlay_id is not None
        }
        leaves = [o for o in chain if o.overlay_id not in parents]
        if not leaves:
            leaves = chain
        head = max(leaves, key=lambda o: o.overlay_id)
        heads[source_range_id] = _OverlayHead(
            overlay_id=head.overlay_id, rejected=head.rejected
        )
    return heads


def _same_bounds(mapped: MappedBounds, other: RangeBounds) -> bool:
    return (
        mapped.start_sentence_id == other.start_sentence_id
        and mapped.start_word_offset == other.start_word_offset
        and mapped.end_sentence_id == other.end_sentence_id
        and mapped.end_word_offset == other.end_word_offset
    )


def _classify_ranges(
    conn: sqlite3.Connection,
    alignment: BookAlignment,
    new_ranges: dict[str, RangeBounds],
) -> tuple[list[OrphanRange], list[RangeChange]]:
    range_rows = _read_ranges(conn)
    heads = _chain_heads(_read_overlays(conn))
    orphans: list[OrphanRange] = []
    changes: list[RangeChange] = []
    for row in range_rows:
        head = heads.get(row.source_range_id)
        if row.range_key not in new_ranges:
            # A range retired by an earlier reject disposition has been
            # answered; it is not an orphan again on later reimports.
            if row.retired_at is not None:
                continue
            if head is not None:
                mapped = map_range_bounds(alignment, row.bounds)
                mapped_bounds: RangeBounds | None = None
                if isinstance(mapped, MappedBounds):
                    mapped_bounds = RangeBounds(
                        mapped.start_sentence_id,
                        mapped.start_word_offset,
                        mapped.end_sentence_id,
                        mapped.end_word_offset,
                    )
                orphans.append(
                    OrphanRange(
                        range_key=row.range_key,
                        reason="source_range_removed",
                        old_bounds=row.bounds,
                        new_bounds=None,
                        head_overlay_id=head.overlay_id,
                        head_rejected=head.rejected,
                        source_range_id=row.source_range_id,
                        mapped_old_bounds=mapped_bounds,
                    )
                )
            continue
        new_bounds = new_ranges[row.range_key]
        mapped = map_range_bounds(alignment, row.bounds)
        mapped_bounds: RangeBounds | None = None
        if isinstance(mapped, MappedBounds):
            mapped_bounds = RangeBounds(
                mapped.start_sentence_id,
                mapped.start_word_offset,
                mapped.end_sentence_id,
                mapped.end_word_offset,
            )
        unchanged = (
            isinstance(mapped, MappedBounds) and _same_bounds(mapped, new_bounds)
        )
        if unchanged:
            continue
        if head is not None and not head.rejected:
            orphans.append(
                OrphanRange(
                    range_key=row.range_key,
                    reason="source_range_changed",
                    old_bounds=row.bounds,
                    new_bounds=new_bounds,
                    head_overlay_id=head.overlay_id,
                    head_rejected=head.rejected,
                    source_range_id=row.source_range_id,
                    mapped_old_bounds=mapped_bounds,
                )
            )
        elif head is not None and head.rejected:
            changes.append(
                RangeChange(
                    range_key=row.range_key,
                    reason="source_range_changed",
                    old_bounds=row.bounds,
                    new_bounds=new_bounds,
                    head_overlay_id=head.overlay_id,
                    head_rejected=head.rejected,
                    source_range_id=row.source_range_id,
                )
            )
    orphans.sort(key=lambda r: (r.range_key, r.source_range_id))
    changes.sort(key=lambda r: (r.range_key, r.source_range_id))
    return orphans, changes


def _map_all_bounds(
    conn: sqlite3.Connection,
    alignment: BookAlignment,
) -> tuple[list[BoundsRewrite], list[EmptiedRange]]:
    overlays = _read_overlays(conn)
    range_rows = _read_ranges(conn)
    rewrites: list[BoundsRewrite] = []
    emptied: list[EmptiedRange] = []
    for overlay in overlays:
        if overlay.rejected or overlay.bounds is None:
            continue
        old_bounds = overlay.bounds
        mapped = map_range_bounds(alignment, old_bounds)
        if isinstance(mapped, EmptiedBounds):
            emptied.append(
                EmptiedRange(
                    row_kind="overlay",
                    overlay_id=overlay.overlay_id,
                    source_range_id=overlay.source_range_id,
                    range_key=None,
                    old_bounds=old_bounds,
                )
            )
            continue
        new_bounds = RangeBounds(
            mapped.start_sentence_id,
            mapped.start_word_offset,
            mapped.end_sentence_id,
            mapped.end_word_offset,
        )
        if new_bounds != old_bounds:
            rewrites.append(
                BoundsRewrite(
                    row_kind="overlay",
                    overlay_id=overlay.overlay_id,
                    source_range_id=overlay.source_range_id,
                    range_key=None,
                    old_bounds=old_bounds,
                    new_bounds=new_bounds,
                )
            )
    for row in range_rows:
        if row.retired_at is None:
            continue
        old_bounds = row.bounds
        mapped = map_range_bounds(alignment, old_bounds)
        if isinstance(mapped, EmptiedBounds):
            emptied.append(
                EmptiedRange(
                    row_kind="source_range",
                    overlay_id=None,
                    source_range_id=row.source_range_id,
                    range_key=row.range_key,
                    old_bounds=old_bounds,
                )
            )
            continue
        new_bounds = RangeBounds(
            mapped.start_sentence_id,
            mapped.start_word_offset,
            mapped.end_sentence_id,
            mapped.end_word_offset,
        )
        if new_bounds != old_bounds:
            rewrites.append(
                BoundsRewrite(
                    row_kind="source_range",
                    overlay_id=None,
                    source_range_id=row.source_range_id,
                    range_key=row.range_key,
                    old_bounds=old_bounds,
                    new_bounds=new_bounds,
                )
            )
    rewrites.sort(
        key=lambda r: (
            r.row_kind,
            r.overlay_id if r.overlay_id is not None else -1,
            r.source_range_id if r.source_range_id is not None else -1,
        )
    )
    emptied.sort(
        key=lambda r: (
            r.row_kind,
            r.overlay_id if r.overlay_id is not None else -1,
            r.source_range_id if r.source_range_id is not None else -1,
        )
    )
    return rewrites, emptied


def _jsonable(value: object) -> object:
    if is_dataclass(value) and not isinstance(value, type):
        return {
            field.name: _jsonable(getattr(value, field.name))
            for field in fields(value)
        }
    if isinstance(value, (tuple, list)):
        return [_jsonable(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return value


def _compute_fingerprint(
    orphan_sentences: list[OrphanSentence],
    orphan_ranges: list[OrphanRange],
    cosmetic_changes: list[CosmeticChange],
    rewrites: list[BoundsRewrite],
    emptied: list[EmptiedRange],
    range_changes: list[RangeChange],
) -> str:
    payload = {
        "orphan_sentences": _jsonable(orphan_sentences),
        "orphan_ranges": _jsonable(orphan_ranges),
        "cosmetic_changes": _jsonable(cosmetic_changes),
        "overlay_bounds_rewritten": _jsonable(rewrites),
        "emptied_ranges": _jsonable(emptied),
        "range_changes": _jsonable(range_changes),
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def compute_orphan_set(
    conn: sqlite3.Connection, project_root: Path
) -> OrphanSet:
    """Compute the full orphan set and deterministic fingerprint; writes nothing."""
    old_sentences = _read_old_sentences(conn)
    stage = load_fixture_stage(project_root)
    alignment = align_sentences(old_sentences, stage.sentences)
    dependents = _read_dependents(conn)
    orphan_sentences, cosmetic_changes = _classify_sentences(alignment, dependents)
    orphan_ranges, range_changes = _classify_ranges(
        conn, alignment, stage.range_bounds
    )
    rewrites, emptied = _map_all_bounds(conn, alignment)
    fingerprint = _compute_fingerprint(
        orphan_sentences,
        orphan_ranges,
        cosmetic_changes,
        rewrites,
        emptied,
        range_changes,
    )
    return OrphanSet(
        orphan_sentences=tuple(orphan_sentences),
        orphan_ranges=tuple(orphan_ranges),
        cosmetic_changes=tuple(cosmetic_changes),
        overlay_bounds_rewritten=tuple(rewrites),
        emptied_ranges=tuple(emptied),
        range_changes=tuple(range_changes),
        fingerprint=fingerprint,
    )


__all__ = [
    "BoundsRewrite",
    "CosmeticChange",
    "DependentCandidate",
    "DependentRanking",
    "EmptiedRange",
    "FixtureStage",
    "OrphanRange",
    "OrphanReason",
    "OrphanSentence",
    "OrphanSet",
    "RangeChange",
    "RangeOrphanReason",
    "SentenceDependents",
    "align_connection_with_fixture",
    "align_connection_with_stage",
    "compute_orphan_set",
    "load_fixture_stage",
]
