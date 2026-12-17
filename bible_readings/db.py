"""Database interface the readings loader writes through.

Only SQLite is implemented (``bible_readings.sqlite_db``); a Postgres
implementation is a later port. The loader uses only these methods.
"""
from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal, Protocol


MatchState = Literal["matched", "placed", "unmatched"]


class ReadingsDbError(Exception):
    """Raised when the readings database cannot be used."""


class UnsupportedUrlError(ReadingsDbError):
    """Raised when ``--to`` names a database scheme we do not support yet."""


@dataclass(frozen=True)
class SentenceRow:
    sentence_id: str
    text_sblgnt: str
    start_chapter: int
    start_verse: int
    end_chapter: int
    end_verse: int


@dataclass(frozen=True)
class RecipeRow:
    id: str
    name: str
    harness: str
    model: str
    effort: str
    prompt_id: str
    prompt_sha256: str
    source_set_id: str
    listener: str | None
    body_json: str


@dataclass(frozen=True)
class ReadingRow:
    id: str
    sentence_id: str | None
    recipe_id: str
    english: str
    body_json: str
    model_ran: str
    generated_at: str
    source_sha256: str
    match_key_json: str
    match_state: MatchState
    legacy_candidate_id: int | None


@dataclass(frozen=True)
class ExistingReading:
    id: str
    sentence_id: str | None
    match_state: MatchState


class ReadingsDb(Protocol):
    def missing_tables(self) -> list[str]: ...

    def fixture_version(self) -> str | None: ...

    def sentences(self) -> list[SentenceRow]: ...

    def existing_readings(self) -> Mapping[str, ExistingReading]: ...

    def upsert_recipe(self, recipe: RecipeRow) -> None: ...

    def add_reading(self, reading: ReadingRow) -> None: ...

    def update_reading_match(
        self,
        reading_id: str,
        sentence_id: str,
        match_state: MatchState,
    ) -> None: ...

    def transaction(self) -> AbstractContextManager[None]: ...

    def close(self) -> None: ...


__all__ = [
    "ExistingReading",
    "MatchState",
    "ReadingRow",
    "ReadingsDb",
    "ReadingsDbError",
    "RecipeRow",
    "SentenceRow",
    "UnsupportedUrlError",
]
