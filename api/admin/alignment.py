"""Pure whole-book sentence alignment and overlay-bound mapping (plan §4D-ii).

No database access: callers pass the old and new sentence lists. Texts are
normalised (NFC, Unicode punctuation removed, whitespace collapsed) before
``difflib.SequenceMatcher(autojunk=False)`` aligns the whole book, so
punctuation-only changes never break an alignment.
"""
from __future__ import annotations

import difflib
import unicodedata
from dataclasses import dataclass
from typing import Literal, Mapping, Sequence


Classification = Literal[
    "unchanged",
    "cosmetic_change",
    "sentence_id_remapped",
    "sentence_text_changed",
    "sentence_resegmented",
    "sentence_removed",
]
BlockKind = Literal["equal", "replace", "delete"]


@dataclass(frozen=True)
class SentenceRef:
    sentence_id: str
    text: str
    word_count: int


@dataclass(frozen=True)
class RangeBounds:
    start_sentence_id: str
    start_word_offset: int
    end_sentence_id: str
    end_word_offset: int


@dataclass(frozen=True)
class SentenceClassification:
    old_sentence_id: str
    classification: Classification
    block_kind: BlockKind
    aligned_old: tuple[str, ...]
    aligned_new: tuple[str, ...]
    old_text: str
    new_texts: tuple[str, ...]
    suggested_target: str | None
    alternatives: tuple[str, ...]
    cosmetic_change: bool
    block_old_start: int
    block_old_end: int
    block_new_start: int
    block_new_end: int


@dataclass(frozen=True)
class MappedBounds:
    start_sentence_id: str
    start_word_offset: int
    end_sentence_id: str
    end_word_offset: int


@dataclass(frozen=True)
class EmptiedBounds:
    reason: str = "overlay_range_emptied"


BoundsMapResult = MappedBounds | EmptiedBounds


@dataclass(frozen=True)
class BookAlignment:
    old_sentences: tuple[SentenceRef, ...]
    new_sentences: tuple[SentenceRef, ...]
    classifications: tuple[SentenceClassification, ...]
    old_index_by_id: Mapping[str, int]
    new_index_by_id: Mapping[str, int]

    def classification_for(self, old_sentence_id: str) -> SentenceClassification:
        try:
            index = self.old_index_by_id[old_sentence_id]
        except KeyError as exc:
            raise KeyError(
                f"old sentence {old_sentence_id!r} is not part of the alignment"
            ) from exc
        return self.classifications[index]

    def map_range_bounds(self, bounds: RangeBounds) -> BoundsMapResult:
        return map_bounds(
            self,
            start_sentence_id=bounds.start_sentence_id,
            start_word_offset=bounds.start_word_offset,
            end_sentence_id=bounds.end_sentence_id,
            end_word_offset=bounds.end_word_offset,
        )


def normalize_text(text: str) -> str:
    """NFC, drop Unicode punctuation (category P*), collapse whitespace."""
    normalized = unicodedata.normalize("NFC", text)
    without_punctuation = "".join(
        ch for ch in normalized if not unicodedata.category(ch).startswith("P")
    )
    return " ".join(without_punctuation.split())


def _classify_equal_pair(
    old_ref: SentenceRef,
    new_ref: SentenceRef,
    *,
    old_index: int,
    new_index: int,
) -> SentenceClassification:
    raw_equal = old_ref.text == new_ref.text
    same_id = old_ref.sentence_id == new_ref.sentence_id
    if same_id and raw_equal:
        classification: Classification = "unchanged"
        cosmetic = False
        suggested = None
    elif same_id:
        classification = "cosmetic_change"
        cosmetic = True
        suggested = None
    else:
        classification = "sentence_id_remapped"
        cosmetic = not raw_equal
        suggested = new_ref.sentence_id
    return SentenceClassification(
        old_sentence_id=old_ref.sentence_id,
        classification=classification,
        block_kind="equal",
        aligned_old=(old_ref.sentence_id,),
        aligned_new=(new_ref.sentence_id,),
        old_text=old_ref.text,
        new_texts=(new_ref.text,),
        suggested_target=suggested,
        alternatives=(),
        cosmetic_change=cosmetic,
        block_old_start=old_index,
        block_old_end=old_index + 1,
        block_new_start=new_index,
        block_new_end=new_index + 1,
    )


def align_sentences(
    old_sentences: Sequence[SentenceRef],
    new_sentences: Sequence[SentenceRef],
) -> BookAlignment:
    """Align old and new sentence lists over the whole book."""
    old = tuple(old_sentences)
    new = tuple(new_sentences)
    old_norm = [normalize_text(s.text) for s in old]
    new_norm = [normalize_text(s.text) for s in new]
    matcher = difflib.SequenceMatcher(a=old_norm, b=new_norm, autojunk=False)

    classifications: list[SentenceClassification | None] = [None] * len(old)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "insert":
            continue
        if tag == "equal":
            for offset in range(i2 - i1):
                old_ref = old[i1 + offset]
                new_ref = new[j1 + offset]
                classifications[i1 + offset] = _classify_equal_pair(
                    old_ref,
                    new_ref,
                    old_index=i1 + offset,
                    new_index=j1 + offset,
                )
        elif tag == "replace":
            old_ids = tuple(old[k].sentence_id for k in range(i1, i2))
            new_ids = tuple(new[k].sentence_id for k in range(j1, j2))
            new_texts = tuple(new[k].text for k in range(j1, j2))
            old_count = i2 - i1
            new_count = j2 - j1
            if old_count == 1 and new_count == 1:
                reason: Classification = "sentence_text_changed"
                suggested = new_ids[0]
                alternatives: tuple[str, ...] = ()
            elif new_count == 1:
                reason = "sentence_resegmented"
                suggested = new_ids[0]
                alternatives = ()
            else:
                reason = "sentence_resegmented"
                suggested = None
                alternatives = new_ids
            for k in range(i1, i2):
                classifications[k] = SentenceClassification(
                    old_sentence_id=old[k].sentence_id,
                    classification=reason,
                    block_kind="replace",
                    aligned_old=old_ids,
                    aligned_new=new_ids,
                    old_text=old[k].text,
                    new_texts=new_texts,
                    suggested_target=suggested,
                    alternatives=alternatives,
                    cosmetic_change=False,
                    block_old_start=i1,
                    block_old_end=i2,
                    block_new_start=j1,
                    block_new_end=j2,
                )
        elif tag == "delete":
            old_ids = tuple(old[k].sentence_id for k in range(i1, i2))
            for k in range(i1, i2):
                classifications[k] = SentenceClassification(
                    old_sentence_id=old[k].sentence_id,
                    classification="sentence_removed",
                    block_kind="delete",
                    aligned_old=old_ids,
                    aligned_new=(),
                    old_text=old[k].text,
                    new_texts=(),
                    suggested_target=None,
                    alternatives=(),
                    cosmetic_change=False,
                    block_old_start=i1,
                    block_old_end=i2,
                    block_new_start=j1,
                    block_new_end=j2,
                )
        else:  # pragma: no cover - difflib yields only these four tags
            raise ValueError(f"unexpected opcode tag {tag!r}")

    if any(c is None for c in classifications):  # pragma: no cover
        raise AssertionError("alignment left an old sentence unclassified")
    final = tuple(c for c in classifications if c is not None)
    return BookAlignment(
        old_sentences=old,
        new_sentences=new,
        classifications=final,
        old_index_by_id={r.sentence_id: i for i, r in enumerate(old)},
        new_index_by_id={r.sentence_id: i for i, r in enumerate(new)},
    )


def _map_one_bound(
    alignment: BookAlignment,
    old_sentence_id: str,
    old_offset: int,
    *,
    is_start: bool,
) -> tuple[str, int] | None:
    c = alignment.classification_for(old_sentence_id)
    if c.block_kind == "equal":
        return c.aligned_new[0], old_offset
    if c.block_kind == "replace":
        if is_start:
            new_id = c.aligned_new[0]
            return new_id, 1
        new_id = c.aligned_new[-1]
        new_ref = alignment.new_sentences[alignment.new_index_by_id[new_id]]
        return new_id, new_ref.word_count
    # delete: start goes to first new sentence after block, end to last before
    if is_start:
        pos = c.block_new_start
        if pos >= len(alignment.new_sentences):
            return None
        return alignment.new_sentences[pos].sentence_id, 1
    pos = c.block_new_start - 1
    if pos < 0:
        return None
    new_ref = alignment.new_sentences[pos]
    return new_ref.sentence_id, new_ref.word_count


def map_bounds(
    alignment: BookAlignment,
    *,
    start_sentence_id: str,
    start_word_offset: int,
    end_sentence_id: str,
    end_word_offset: int,
) -> BoundsMapResult:
    """Map an old range's sentence bounds through the alignment.

    Returns :class:`EmptiedBounds` when the mapped range is empty: a bound
    falls off the book (delete at an edge) or the mapped start lies after
    the mapped end.
    """
    start = _map_one_bound(
        alignment, start_sentence_id, start_word_offset, is_start=True
    )
    end = _map_one_bound(
        alignment, end_sentence_id, end_word_offset, is_start=False
    )
    if start is None or end is None:
        return EmptiedBounds()
    start_id, start_offset = start
    end_id, end_offset = end
    start_index = alignment.new_index_by_id[start_id]
    end_index = alignment.new_index_by_id[end_id]
    if start_index > end_index:
        return EmptiedBounds()
    if start_id == end_id and start_offset > end_offset:
        return EmptiedBounds()
    return MappedBounds(
        start_sentence_id=start_id,
        start_word_offset=start_offset,
        end_sentence_id=end_id,
        end_word_offset=end_offset,
    )


def map_range_bounds(alignment: BookAlignment, bounds: RangeBounds) -> BoundsMapResult:
    return map_bounds(
        alignment,
        start_sentence_id=bounds.start_sentence_id,
        start_word_offset=bounds.start_word_offset,
        end_sentence_id=bounds.end_sentence_id,
        end_word_offset=bounds.end_word_offset,
    )


__all__ = [
    "BlockKind",
    "BookAlignment",
    "BoundsMapResult",
    "Classification",
    "EmptiedBounds",
    "MappedBounds",
    "RangeBounds",
    "SentenceClassification",
    "SentenceRef",
    "align_sentences",
    "map_bounds",
    "map_range_bounds",
    "normalize_text",
]
