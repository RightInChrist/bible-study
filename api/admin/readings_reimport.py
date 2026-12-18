"""Carry loaded readings through a re-import (plan §4 "Re-import")."""
from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection, Mapping
from dataclasses import dataclass

from api.admin.alignment import BookAlignment, normalize_text
from api.admin.reimport_errors import ReadingIntegrityError
from api.admin.text_changes import _aligned_target
from bible_readings.match import MatchSentence, match_reading
from bible_readings.schema import MatchKey


@dataclass(frozen=True)
class ReadingMove:
    reading_id: str
    target_sentence_id: str | None
    keep_state: bool


@dataclass(frozen=True)
class RemappedReading:
    reading_id: str
    old_sentence_id: str
    target_sentence_id: str
    key_text: str
    prior_state: str


@dataclass(frozen=True)
class ReadingReimportPlan:
    moves: tuple[ReadingMove, ...]
    remapped_readings: tuple[RemappedReading, ...]
    deleted_reading_ids: tuple[str, ...]
    already_unmatched: tuple[tuple[str, MatchKey], ...]


@dataclass(frozen=True)
class ReadingMoveStats:
    moved: int = 0
    unmatched: int = 0


def plan_reading_reimport(
    conn: sqlite3.Connection,
    alignment: BookAlignment,
    remap: Mapping[str, str],
    delete_ids: Collection[str],
) -> ReadingReimportPlan:
    """Plan steps 1-3 for every reading before any sentence write."""
    deleted = set(delete_ids)
    exempt: set[str] = set(remap) | deleted
    old_text_by_id = {
        ref.sentence_id: ref.text for ref in alignment.old_sentences
    }
    new_text_by_id = {
        ref.sentence_id: ref.text for ref in alignment.new_sentences
    }
    moves: list[ReadingMove] = []
    remapped: list[RemappedReading] = []
    deleted_ids: list[str] = []
    already_unmatched: list[tuple[str, MatchKey]] = []

    rows = conn.execute(
        """
        SELECT id, sentence_id, match_state, match_key_json
        FROM readings
        ORDER BY id
        """
    ).fetchall()
    for row in rows:
        reading_id = str(row[0])
        raw_sentence_id = row[1]
        state = str(row[2])
        key = MatchKey.model_validate_json(str(row[3]))
        if raw_sentence_id is None:
            if state == "unmatched":
                already_unmatched.append((reading_id, key))
            continue
        sentence_id = str(raw_sentence_id)
        if sentence_id in deleted:
            deleted_ids.append(reading_id)
            continue
        if sentence_id in remap:
            remapped.append(
                RemappedReading(
                    reading_id=reading_id,
                    old_sentence_id=sentence_id,
                    target_sentence_id=remap[sentence_id],
                    key_text=key.text_sblgnt,
                    prior_state=state,
                )
            )
            continue
        if sentence_id in exempt:
            continue
        target = (
            _aligned_target(alignment, sentence_id)
            if sentence_id in old_text_by_id
            else None
        )
        if target is None:
            moves.append(ReadingMove(reading_id, None, False))
            continue
        target_text = new_text_by_id.get(target)
        old_text = old_text_by_id[sentence_id]
        keep_state = (
            target_text is not None
            and normalize_text(target_text) == normalize_text(old_text)
        )
        if target == sentence_id and keep_state:
            continue
        moves.append(ReadingMove(reading_id, target, keep_state))

    return ReadingReimportPlan(
        moves=tuple(moves),
        remapped_readings=tuple(remapped),
        deleted_reading_ids=tuple(deleted_ids),
        already_unmatched=tuple(already_unmatched),
    )


def apply_remapped_reading_states(
    conn: sqlite3.Connection,
    remapped_readings: tuple[RemappedReading, ...],
    stage_texts: Mapping[str, str],
) -> tuple[int, int]:
    """After apply_remap, mark readings whose key text differs as placed."""
    moved = 0
    placed = 0
    for item in remapped_readings:
        new_text = stage_texts.get(item.target_sentence_id)
        same_text = (
            new_text is not None
            and normalize_text(item.key_text) == normalize_text(new_text)
        )
        if not same_text:
            conn.execute(
                "UPDATE readings SET match_state = 'placed' WHERE id = ?",
                (item.reading_id,),
            )
            if item.prior_state != "placed":
                placed += 1
        if item.old_sentence_id != item.target_sentence_id:
            moved += 1
    return moved, placed


def apply_reading_moves(
    conn: sqlite3.Connection,
    moves: tuple[ReadingMove, ...],
) -> ReadingMoveStats:
    """Apply step 2 moves, after the new sentences have been inserted."""
    moved = 0
    unmatched = 0
    for move in moves:
        if move.target_sentence_id is None or not move.keep_state:
            conn.execute(
                "UPDATE readings SET sentence_id = NULL, "
                "match_state = 'unmatched' WHERE id = ?",
                (move.reading_id,),
            )
            unmatched += 1
        else:
            conn.execute(
                "UPDATE readings SET sentence_id = ? WHERE id = ?",
                (move.target_sentence_id, move.reading_id),
            )
            moved += 1
    return ReadingMoveStats(moved=moved, unmatched=unmatched)


def rematch_unmatched_readings(
    conn: sqlite3.Connection,
    unmatched_keys: tuple[tuple[str, MatchKey], ...],
    fixture_version: str,
) -> int:
    """Step 3: retry readings that were already unmatched before this re-import."""
    if not unmatched_keys:
        return 0
    rows = conn.execute(
        """
        SELECT sentence_id, text_sblgnt, start_chapter, start_verse,
               end_chapter, end_verse
        FROM sentences
        ORDER BY sentence_id
        """
    ).fetchall()
    sentences = [
        MatchSentence(
            sentence_id=str(row[0]),
            text_sblgnt=str(row[1]),
            start_chapter=int(row[2]),
            start_verse=int(row[3]),
            end_chapter=int(row[4]),
            end_verse=int(row[5]),
        )
        for row in rows
    ]
    matched = 0
    for reading_id, key in unmatched_keys:
        sentence_id, outcome = match_reading(key, sentences, fixture_version)
        if outcome == "matched" and sentence_id is not None:
            conn.execute(
                "UPDATE readings SET sentence_id = ?, "
                "match_state = 'matched' WHERE id = ?",
                (sentence_id, reading_id),
            )
            matched += 1
    return matched


def verify_readings_precommit(conn: sqlite3.Connection) -> None:
    """Pre-commit readings hook: readings and reading-bearing choices agree."""
    existing = {
        str(row[0])
        for row in conn.execute("SELECT sentence_id FROM sentences").fetchall()
    }
    reading_sentence: dict[str, str | None] = {}
    rows = conn.execute(
        "SELECT id, sentence_id, match_state FROM readings ORDER BY id"
    ).fetchall()
    for row in rows:
        reading_id = str(row[0])
        sentence_id = row[1]
        state = str(row[2])
        reading_sentence[reading_id] = (
            None if sentence_id is None else str(sentence_id)
        )
        if sentence_id is not None and str(sentence_id) not in existing:
            raise ReadingIntegrityError(
                reading_id,
                f"sentence {sentence_id!r} does not exist",
            )
        if state == "unmatched" and sentence_id is not None:
            raise ReadingIntegrityError(
                reading_id,
                f"unmatched reading names sentence {sentence_id!r}",
            )

    entry_rows = conn.execute(
        """
        SELECT sentence_id, position, reading_id
        FROM ranking_entries
        WHERE candidate_kind = 'reading'
        ORDER BY sentence_id, position
        """
    ).fetchall()
    for row in entry_rows:
        entry_sentence = str(row[0])
        reading_id = str(row[2])
        own_sentence = reading_sentence.get(reading_id)
        if own_sentence is None or own_sentence != entry_sentence:
            raise ReadingIntegrityError(
                reading_id,
                f"ranking entry on sentence {entry_sentence!r} is not on "
                f"the reading's own sentence {own_sentence!r}",
            )

    tie_rows = conn.execute(
        """
        SELECT sentence_id, resolved_at, winner_reading_id, tied_against_json
        FROM tie_break_decisions
        ORDER BY sentence_id, resolved_at
        """
    ).fetchall()
    for row in tie_rows:
        sentence_id = str(row[0])
        if row[2] is not None:
            reading_id = str(row[2])
            own_sentence = reading_sentence.get(reading_id)
            if own_sentence is None or own_sentence != sentence_id:
                raise ReadingIntegrityError(
                    reading_id,
                    f"tie-break on sentence {sentence_id!r} names a reading "
                    f"on {own_sentence!r}",
                )
        raw = row[3]
        if not raw:
            continue
        try:
            tied = json.loads(str(raw))
        except (json.JSONDecodeError, ValueError):
            continue
        if not isinstance(tied, list):
            continue
        for item in tied:
            if not isinstance(item, dict) or item.get("kind") != "reading":
                continue
            reading_id_value = item.get("reading_id")
            if not isinstance(reading_id_value, str):
                continue
            own_sentence = reading_sentence.get(reading_id_value)
            if own_sentence is None or own_sentence != sentence_id:
                raise ReadingIntegrityError(
                    reading_id_value,
                    f"tie-break on sentence {sentence_id!r} names a reading "
                    f"on {own_sentence!r}",
                )


__all__ = [
    "ReadingMove",
    "ReadingMoveStats",
    "ReadingReimportPlan",
    "RemappedReading",
    "apply_reading_moves",
    "apply_remapped_reading_states",
    "plan_reading_reimport",
    "rematch_unmatched_readings",
    "verify_readings_precommit",
]
