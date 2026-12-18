from __future__ import annotations

from pathlib import Path

from api.admin.alignment import (
    EmptiedBounds,
    MappedBounds,
    RangeBounds,
    SentenceRef,
    align_sentences,
    map_bounds,
    normalize_text,
)
from api.tests.support import sentence_refs_from_project


def test_normalize_text_removes_punctuation_and_collapses_whitespace() -> None:
    assert normalize_text("  Ἐν  τῇ, ἡμέρᾳ·\n") == "Ἐν τῇ ἡμέρᾳ"
    # NFC normalisation folds decomposed accents.
    assert normalize_text("Ἰησοῦς.") == normalize_text("Ἰησοῦς")


def test_p12_alignment_classifies_merged_sentence(
    project_root: Path, p12_project_root: Path
) -> None:
    old = sentence_refs_from_project(project_root)
    new = sentence_refs_from_project(p12_project_root)
    alignment = align_sentences(old, new)

    first = alignment.classification_for("mat-13-1")
    second = alignment.classification_for("mat-13-2")
    assert first.classification == "sentence_resegmented"
    assert second.classification == "sentence_resegmented"
    assert first.suggested_target == "mat-13-1"
    assert second.suggested_target == "mat-13-1"
    assert first.aligned_old == ("mat-13-1", "mat-13-2")
    assert first.aligned_new == ("mat-13-1",)
    assert second.aligned_old == ("mat-13-1", "mat-13-2")
    assert second.aligned_new == ("mat-13-1",)
    assert first.alternatives == ()
    assert len(first.new_texts) == 1


def test_p12_alignment_remaps_shifted_ids_including_duplicate_text(
    project_root: Path, p12_project_root: Path
) -> None:
    old = sentence_refs_from_project(project_root)
    new = sentence_refs_from_project(p12_project_root)
    alignment = align_sentences(old, new)

    remapped = [
        c for c in alignment.classifications if c.classification == "sentence_id_remapped"
    ]
    assert len(remapped) == 88
    duplicate = alignment.classification_for("mat-13-9")
    assert duplicate.classification == "sentence_id_remapped"
    assert duplicate.suggested_target == "mat-13-8"
    assert duplicate.suggested_target not in {"mat-13-65", "mat-11-24"}
    # A non-shifted sentence stays unchanged.
    assert alignment.classification_for("mat-5-3").classification == "unchanged"


def test_cosmetic_change_classification() -> None:
    old = [SentenceRef("mat-1-1", "λόγος, ἐστιν.", 2)]
    new = [SentenceRef("mat-1-1", "λόγος ἐστιν;", 2)]
    alignment = align_sentences(old, new)
    c = alignment.classification_for("mat-1-1")
    assert c.classification == "cosmetic_change"
    assert c.cosmetic_change is True
    assert c.suggested_target is None
    assert c.alternatives == ()


def test_remapped_id_with_punctuation_change_is_cosmetic_too() -> None:
    old = [SentenceRef("mat-1-1", "λόγος, ἐστιν.", 2)]
    new = [SentenceRef("mat-1-2", "λόγος ἐστιν;", 2)]
    alignment = align_sentences(old, new)
    c = alignment.classification_for("mat-1-1")
    assert c.classification == "sentence_id_remapped"
    assert c.suggested_target == "mat-1-2"
    assert c.cosmetic_change is True


def test_bound_mapping_p12_chained_overlay_and_range_one_chain(
    project_root: Path, p12_project_root: Path
) -> None:
    old = sentence_refs_from_project(project_root)
    new = sentence_refs_from_project(p12_project_root)
    alignment = align_sentences(old, new)
    new_by_id = {r.sentence_id: r for r in new}

    old_end = next(r for r in old if r.sentence_id == "mat-13-79")
    # Overlay 7: mat-13-3..79 becomes mat-13-2..78 (equal block, offsets kept).
    mapped = map_bounds(
        alignment,
        start_sentence_id="mat-13-3",
        start_word_offset=1,
        end_sentence_id="mat-13-79",
        end_word_offset=old_end.word_count,
    )
    assert isinstance(mapped, MappedBounds)
    assert mapped.start_sentence_id == "mat-13-2"
    assert mapped.start_word_offset == 1
    assert mapped.end_sentence_id == "mat-13-78"
    assert mapped.end_word_offset == new_by_id["mat-13-78"].word_count

    # Range 1's chain (bounds in chapters 5 and 7) maps to itself.
    old_start = next(r for r in old if r.sentence_id == "mat-5-3")
    old_r1_end = next(r for r in old if r.sentence_id == "mat-7-27")
    range_one = map_bounds(
        alignment,
        start_sentence_id="mat-5-3",
        start_word_offset=1,
        end_sentence_id="mat-7-27",
        end_word_offset=old_r1_end.word_count,
    )
    assert range_one == MappedBounds(
        start_sentence_id="mat-5-3",
        start_word_offset=1,
        end_sentence_id="mat-7-27",
        end_word_offset=old_r1_end.word_count,
    )
    assert old_start.word_count > 0


def test_bound_mapping_replace_uses_block_edges_and_whole_sentence_offsets() -> None:
    old = [
        SentenceRef("mat-1-1", "one two.", 2),
        SentenceRef("mat-1-2", "three four.", 2),
    ]
    new = [SentenceRef("mat-1-1", "one two three four.", 4)]
    alignment = align_sentences(old, new)
    mapped = map_bounds(
        alignment,
        start_sentence_id="mat-1-1",
        start_word_offset=1,
        end_sentence_id="mat-1-2",
        end_word_offset=2,
    )
    assert mapped == MappedBounds("mat-1-1", 1, "mat-1-1", 4)


def test_bound_mapping_1_to_n_has_no_suggested_target_and_alternatives() -> None:
    old = [SentenceRef("mat-1-1", "one two.", 2)]
    new = [
        SentenceRef("mat-1-1", "one.", 1),
        SentenceRef("mat-1-2", "two.", 1),
    ]
    alignment = align_sentences(old, new)
    c = alignment.classification_for("mat-1-1")
    assert c.classification == "sentence_resegmented"
    assert c.suggested_target is None
    assert c.alternatives == ("mat-1-1", "mat-1-2")
    mapped = map_bounds(
        alignment,
        start_sentence_id="mat-1-1",
        start_word_offset=1,
        end_sentence_id="mat-1-1",
        end_word_offset=2,
    )
    assert mapped == MappedBounds("mat-1-1", 1, "mat-1-2", 1)


def test_bound_mapping_deleted_sentence_can_empty_a_range() -> None:
    old = [
        SentenceRef("mat-1-1", "alpha.", 1),
        SentenceRef("mat-1-2", "beta.", 1),
        SentenceRef("mat-1-3", "gamma.", 1),
    ]
    new = [
        SentenceRef("mat-1-1", "alpha.", 1),
        SentenceRef("mat-1-3", "gamma.", 1),
    ]
    alignment = align_sentences(old, new)
    assert alignment.classification_for("mat-1-2").classification == "sentence_removed"
    mapped = map_bounds(
        alignment,
        start_sentence_id="mat-1-2",
        start_word_offset=1,
        end_sentence_id="mat-1-2",
        end_word_offset=1,
    )
    assert isinstance(mapped, EmptiedBounds)
    # A range anchored before and after the deleted sentence maps to the
    # surrounding new sentences.
    spanning = map_bounds(
        alignment,
        start_sentence_id="mat-1-1",
        start_word_offset=1,
        end_sentence_id="mat-1-3",
        end_word_offset=1,
    )
    assert spanning == MappedBounds("mat-1-1", 1, "mat-1-3", 1)


def test_replace_one_to_one_is_sentence_text_changed() -> None:
    old = [SentenceRef("mat-1-1", "alpha one.", 1)]
    new = [SentenceRef("mat-1-1", "alpha two.", 1)]
    alignment = align_sentences(old, new)
    c = alignment.classification_for("mat-1-1")
    assert c.classification == "sentence_text_changed"
    assert c.suggested_target == "mat-1-1"
    assert c.alternatives == ()
    assert c.aligned_old == ("mat-1-1",)
    assert c.aligned_new == ("mat-1-1",)
    assert c.cosmetic_change is False


def test_replace_n_to_m_has_no_target_and_lists_all_new_ids() -> None:
    old = [
        SentenceRef("mat-1-1", "one two.", 2),
        SentenceRef("mat-1-2", "three four.", 2),
    ]
    new = [
        SentenceRef("mat-1-1", "one.", 1),
        SentenceRef("mat-1-2", "two three.", 2),
        SentenceRef("mat-1-3", "four.", 1),
    ]
    alignment = align_sentences(old, new)
    first = alignment.classification_for("mat-1-1")
    second = alignment.classification_for("mat-1-2")
    for c in (first, second):
        assert c.classification == "sentence_resegmented"
        assert c.suggested_target is None
        assert c.alternatives == ("mat-1-1", "mat-1-2", "mat-1-3")
        assert c.aligned_old == ("mat-1-1", "mat-1-2")
        assert c.aligned_new == ("mat-1-1", "mat-1-2", "mat-1-3")
