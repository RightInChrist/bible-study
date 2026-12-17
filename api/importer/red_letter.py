"""Keyed red-letter range fixture parsing (plan §4D-i).

Each fixture range entry carries a required stable ``key``. The parser resolves
its verse-range anchors against the staged SBLGNT sentence index.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from api.importer.errors import FixtureImportError


@dataclass(frozen=True)
class RedLetterRangeEntry:
    key: str
    start_sentence_id: str
    start_word_offset: int
    end_sentence_id: str
    end_word_offset: int
    origin: str
    note: str | None


def parse_red_letter_fixture_ranges(
    content: str,
    sentence_index: dict[tuple[int, int], list[tuple[str, int]]],
) -> list[RedLetterRangeEntry]:
    """Convert keyed verse-range fixture entries to sentence-bound ranges."""
    payload = json.loads(content)
    entries: list[RedLetterRangeEntry] = []
    seen_keys: set[str] = set()
    for entry in payload.get("ranges", []):
        raw_key = entry.get("key")
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise FixtureImportError(
                code="red_letter_key_missing",
                message="red-letter range fixture entry is missing a key",
                details={"entry": entry},
            )
        key = raw_key.strip()
        if key in seen_keys:
            raise FixtureImportError(
                code="red_letter_duplicate_key",
                message=f"red-letter range fixture has duplicate key {key!r}",
                details={"key": key},
            )
        seen_keys.add(key)
        start_chapter = int(entry["start_chapter"])
        start_verse = int(entry["start_verse"])
        end_chapter = int(entry["end_chapter"])
        end_verse = int(entry["end_verse"])
        origin = entry.get("origin", "manual")
        note = entry.get("note")
        start_sids = sentence_index.get((start_chapter, start_verse))
        end_sids = sentence_index.get((end_chapter, end_verse))
        if not start_sids:
            raise FixtureImportError(
                code="red_letter_anchor_missing",
                message=(
                    f"red-letter range start {start_chapter}:{start_verse} "
                    "has no sentence"
                ),
                details={"entry": entry},
            )
        if not end_sids:
            raise FixtureImportError(
                code="red_letter_anchor_missing",
                message=(
                    f"red-letter range end {end_chapter}:{end_verse} "
                    "has no sentence"
                ),
                details={"entry": entry},
            )
        start_sid, _ = start_sids[0]
        end_sid, end_word_count = end_sids[-1]
        entries.append(
            RedLetterRangeEntry(
                key=key,
                start_sentence_id=start_sid,
                start_word_offset=1,
                end_sentence_id=end_sid,
                end_word_offset=end_word_count,
                origin=origin,
                note=note,
            )
        )
    return entries


__all__ = ["RedLetterRangeEntry", "parse_red_letter_fixture_ranges"]
