"""Which runs are finished, judged from the files in the readings root.

A reading doesn't say which repeat it was. The plan's earlier reports do;
readings no report names fill the lowest repeats still open. So a lost
report, or a plan whose repeats went up, never runs a finished one again.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Mapping, Sequence

from api.admin.alignment import normalize_text
from bible_readings.run.plan import RunKey
from bible_readings.store import ReadingStore


def finished_runs(
    root: Path,
    keys: Sequence[RunKey],
    greek: Mapping[str, str],
    claims: Mapping[RunKey, str],
) -> dict[RunKey, str]:
    """Map each finished run to its reading id."""
    available: dict[tuple[str, str], list[str]] = defaultdict(list)
    for stored in ReadingStore(root).list():
        # Sentence ids can move (plan R6): only the same Greek counts.
        text = greek.get(stored.sentence_id)
        if text is not None and normalize_text(text) == normalize_text(
            stored.run.match_key.text_sblgnt
        ):
            available[(stored.sentence_id, stored.recipe_id)].append(stored.id)
    finished: dict[RunKey, str] = {}
    for key in keys:
        ids = available[(key.sentence_id, key.recipe_id)]
        claimed = claims.get(key)
        if claimed in ids:
            ids.remove(claimed)
            finished[key] = claimed
    for key in sorted(set(keys) - set(finished)):
        ids = available[(key.sentence_id, key.recipe_id)]
        if ids:
            finished[key] = min(ids)
            ids.remove(finished[key])
    return finished
