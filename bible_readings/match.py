"""Pure matching of a reading's match key to a sentence (plan §4)."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Sequence

from api.admin.alignment import normalize_text
from bible_readings.schema import MatchKey


MatchOutcome = Literal["matched", "unmatched"]


@dataclass(frozen=True)
class MatchSentence:
    sentence_id: str
    text_sblgnt: str
    start_chapter: int
    start_verse: int
    end_chapter: int
    end_verse: int


def _overlaps(key: MatchKey, sentence: MatchSentence) -> bool:
    key_start = (key.verse_range.start_chapter, key.verse_range.start_verse)
    key_end = (key.verse_range.end_chapter, key.verse_range.end_verse)
    sentence_start = (
        sentence.start_chapter,
        sentence.start_verse,
    )
    sentence_end = (sentence.end_chapter, sentence.end_verse)
    return key_start <= sentence_end and sentence_start <= key_end


def match_reading(
    key: MatchKey,
    sentences: Sequence[MatchSentence],
    current_fixture_version: str | None,
) -> tuple[str | None, MatchOutcome]:
    """Return ``(sentence_id or None, state)`` by the plan §4 rules in order."""
    key_text = normalize_text(key.text_sblgnt)

    if (
        current_fixture_version is not None
        and key.fixture_version == current_fixture_version
    ):
        for sentence in sentences:
            if sentence.sentence_id != key.sentence_id:
                continue
            if normalize_text(sentence.text_sblgnt) == key_text:
                return sentence.sentence_id, "matched"
            break

    same_text = [
        sentence
        for sentence in sentences
        if normalize_text(sentence.text_sblgnt) == key_text
    ]
    overlapping = [
        sentence for sentence in same_text if _overlaps(key, sentence)
    ]
    if len(overlapping) == 1:
        return overlapping[0].sentence_id, "matched"
    if len(same_text) == 1:
        return same_text[0].sentence_id, "matched"
    return None, "unmatched"


__all__ = ["MatchOutcome", "MatchSentence", "match_reading"]
