"""Derive what a generation agent actually saw from a snapshot payload.

The snapshot stored on disk is the historical record. ``sources_seen``
reads that payload directly (D2) and tests non-empty values, never key
presence, so empty keys in older snapshots do not invent provenance.

It handles both snapshot shapes:
  - v1: adjacent neighbours carry ``bsb_text`` (BSB context);
  - v2: adjacent neighbours carry ``english_text`` with its translation
    named in ``english_source``.
"""
from __future__ import annotations

import json
import re
from collections.abc import Mapping

_VERSE_RANGE_RE = re.compile(r"^\s*(\d+)\s*:\s*(\d+)(?:\s*[\u2013-]\s*(\d+))?\s*$")
_KNOWN_ENGLISH_ORDER = ("BSB", "BLB")


def _has_nonempty_list(value: object) -> bool:
    return isinstance(value, list) and len(value) > 0


def _has_nonempty_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _as_int(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def _parse_verse_range(value: object) -> tuple[int, int, int] | None:
    if not isinstance(value, str):
        return None
    match = _VERSE_RANGE_RE.match(value)
    if match is None:
        return None
    chapter = int(match.group(1))
    start_verse = int(match.group(2))
    end_verse = int(match.group(3)) if match.group(3) is not None else start_verse
    if end_verse < start_verse:
        start_verse, end_verse = end_verse, start_verse
    return (chapter, start_verse, end_verse)


def _entry_english_source(entry: Mapping[str, object]) -> str | None:
    english_text = entry.get("english_text")
    if isinstance(english_text, str) and english_text.strip():
        source = entry.get("english_source")
        if isinstance(source, str) and source.strip():
            return source.strip()
    bsb_text = entry.get("bsb_text")
    if isinstance(bsb_text, str) and bsb_text.strip():
        return "BSB"
    return None


def _iter_context_entries(
    snapshot_payload: Mapping[str, object],
) -> list[Mapping[str, object]]:
    context = snapshot_payload.get("adjacent_context")
    if not isinstance(context, Mapping):
        return []
    entries: list[Mapping[str, object]] = []
    for side in ("before", "after"):
        rows = context.get(side)
        if not isinstance(rows, list):
            continue
        for row in rows:
            if isinstance(row, Mapping):
                entries.append(row)
    return entries


def _overlaps_focal(
    entry: Mapping[str, object], focal: tuple[int, int, int] | None
) -> bool:
    if focal is None:
        return False
    chapter = _as_int(entry.get("chapter"))
    start_verse = _as_int(entry.get("start_verse"))
    end_verse = _as_int(entry.get("end_verse"))
    if chapter is None or start_verse is None or end_verse is None:
        return False
    if end_verse < start_verse:
        start_verse, end_verse = end_verse, start_verse
    focal_chapter, focal_start, focal_end = focal
    return (
        chapter == focal_chapter
        and start_verse <= focal_end
        and end_verse >= focal_start
    )


def sources_seen(snapshot_payload: Mapping[str, object]) -> list[str]:
    """Return the ordered source labels proven by non-empty payload values."""
    out: list[str] = []
    if _has_nonempty_text(snapshot_payload.get("sblgnt")):
        out.append("SBLGNT")
    if _has_nonempty_list(snapshot_payload.get("byzantine_verses")):
        out.append("Byzantine")
    if _has_nonempty_list(snapshot_payload.get("bsb_verses")):
        out.append("BSB (focal verse)")
    if _has_nonempty_list(snapshot_payload.get("blb_verses")):
        out.append("BLB (focal verse)")
    if _has_nonempty_list(snapshot_payload.get("bib_interlinear")):
        out.append("BIB interlinear")

    focal = _parse_verse_range(snapshot_payload.get("verse_range"))
    focal_sources: set[str] = set()
    neighbour_sources: set[str] = set()
    for entry in _iter_context_entries(snapshot_payload):
        source = _entry_english_source(entry)
        if source is None:
            continue
        if _overlaps_focal(entry, focal):
            focal_sources.add(source)
        else:
            neighbour_sources.add(source)

    all_sources = focal_sources | neighbour_sources
    ordered_sources = [s for s in _KNOWN_ENGLISH_ORDER if s in all_sources] + sorted(
        all_sources - set(_KNOWN_ENGLISH_ORDER)
    )
    for source in ordered_sources:
        if source in focal_sources:
            out.append(f"{source} (focal verse, via context)")
    for source in ordered_sources:
        if source in neighbour_sources:
            out.append(f"{source} (neighbour context)")
    return out


def sources_seen_from_json(payload_json: str | None) -> list[str]:
    """Parse a stored ``source_snapshots.payload_json`` and derive sources."""
    if not payload_json:
        return []
    try:
        parsed: object = json.loads(payload_json)
    except (json.JSONDecodeError, ValueError, TypeError):
        return []
    if not isinstance(parsed, Mapping):
        return []
    return sources_seen(parsed)
