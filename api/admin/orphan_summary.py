"""Convert internal orphan dataclasses to API schemas (plan §4D-iii)."""
from __future__ import annotations

from api.admin.alignment import RangeBounds
from api.admin.orphans import (
    BoundsRewrite,
    CosmeticChange,
    OrphanSet,
    RangeChange,
)
from api.admin.schemas import (
    BoundsRewriteModel,
    CosmeticChangeModel,
    DependentCandidateModel,
    DependentRankingModel,
    OrphanRangeModel,
    OrphanSentenceModel,
    OrphanSummary,
    RangeBoundsModel,
    RangeChangeModel,
    RemapTextChangeModel,
    SentenceDependentsModel,
)


def bounds_model(bounds: RangeBounds) -> RangeBoundsModel:
    return RangeBoundsModel(
        start_sentence_id=bounds.start_sentence_id,
        start_word_offset=bounds.start_word_offset,
        end_sentence_id=bounds.end_sentence_id,
        end_word_offset=bounds.end_word_offset,
    )


def cosmetic_model(change: CosmeticChange) -> CosmeticChangeModel:
    return CosmeticChangeModel(
        sentence_id=change.sentence_id,
        sentence_id_old=change.sentence_id_old,
        old_text=change.old_text,
        new_text=change.new_text,
        kind="cosmetic",
    )


def bounds_rewrite_model(rewrite: BoundsRewrite) -> BoundsRewriteModel:
    return BoundsRewriteModel(
        row_kind=rewrite.row_kind,
        overlay_id=rewrite.overlay_id,
        source_range_id=rewrite.source_range_id,
        range_key=rewrite.range_key,
        old_bounds=bounds_model(rewrite.old_bounds),
        new_bounds=bounds_model(rewrite.new_bounds),
    )


def range_change_model(change: RangeChange) -> RangeChangeModel:
    return RangeChangeModel(
        range_key=change.range_key,
        reason=change.reason,
        old_bounds=bounds_model(change.old_bounds),
        new_bounds=(
            bounds_model(change.new_bounds)
            if change.new_bounds is not None
            else None
        ),
        head_overlay_id=change.head_overlay_id,
        head_rejected=change.head_rejected,
    )


def remap_text_change_model(
    *, sentence_id: str, sentence_id_old: str, kind: str, old_text: str, new_text: str
) -> RemapTextChangeModel:
    return RemapTextChangeModel(
        sentence_id=sentence_id,
        sentence_id_old=sentence_id_old,
        kind=kind,  # type: ignore[arg-type]
        old_text=old_text,
        new_text=new_text,
    )


def orphan_set_to_summary(orphan_set: OrphanSet) -> OrphanSummary:
    orphan_sentences = [
        OrphanSentenceModel(
            sentence_id_old=orphan.sentence_id_old,
            reason=orphan.reason,
            aligned_old=list(orphan.aligned_old),
            aligned_new=list(orphan.aligned_new),
            old_text=orphan.old_text,
            new_texts=list(orphan.new_texts),
            suggested_target=orphan.suggested_target,
            alternatives=list(orphan.alternatives),
            dependents=SentenceDependentsModel(
                candidates=[
                    DependentCandidateModel(
                        candidate_id=candidate.candidate_id,
                        style_prompt_version=candidate.style_prompt_version,
                        source_set_id=candidate.source_set_id,  # type: ignore[arg-type]
                        model=candidate.model,
                        generated_at=candidate.generated_at,
                        excerpt=candidate.excerpt,
                    )
                    for candidate in orphan.dependents.candidates
                ],
                ranking=(
                    DependentRankingModel(
                        status=orphan.dependents.ranking.status,
                        entry_count=orphan.dependents.ranking.entry_count,
                        has_tie_break=orphan.dependents.ranking.has_tie_break,
                    )
                    if orphan.dependents.ranking is not None
                    else None
                ),
                tie_break_count=orphan.dependents.tie_break_count,
                hidden_combo_count=orphan.dependents.hidden_combo_count,
                hidden_recipe_count=orphan.dependents.hidden_recipe_count,
                run_item_count=orphan.dependents.run_item_count,
                snapshot_count=orphan.dependents.snapshot_count,
            ),
        )
        for orphan in orphan_set.orphan_sentences
    ]
    orphan_ranges = [
        OrphanRangeModel(
            range_key=orphan.range_key,
            reason=orphan.reason,
            old_bounds=bounds_model(orphan.old_bounds),
            new_bounds=(
                bounds_model(orphan.new_bounds)
                if orphan.new_bounds is not None
                else None
            ),
            head_overlay_id=orphan.head_overlay_id,
            head_rejected=orphan.head_rejected,
        )
        for orphan in orphan_set.orphan_ranges
    ]
    return OrphanSummary(
        orphan_sentences=orphan_sentences,
        orphan_ranges=orphan_ranges,
        cosmetic_changes=[
            cosmetic_model(change) for change in orphan_set.cosmetic_changes
        ],
        overlay_bounds_rewritten=[
            bounds_rewrite_model(rewrite)
            for rewrite in orphan_set.overlay_bounds_rewritten
        ],
        fingerprint=orphan_set.fingerprint,
        total=orphan_set.total,
    )


__all__ = [
    "bounds_model",
    "bounds_rewrite_model",
    "cosmetic_model",
    "orphan_set_to_summary",
    "range_change_model",
    "remap_text_change_model",
]
