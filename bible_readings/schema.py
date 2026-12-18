"""Pydantic schemas for the readings files (reading, source, run, recipe)."""
from __future__ import annotations

import json
from typing import Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, RootModel, model_validator


SCHEMA_VERSION = 1
MAX_FILE_BYTES = 64 * 1024

SourceSetId = Literal[
    "SBLGNT_ONLY",
    "BYZ_ONLY",
    "BOTH_GREEK",
    "GREEK_PLUS_BIB",
    "GREEK_PLUS_BLB",
    "GREEK_PLUS_BSB",
    "ENGLISH_ONLY_BSB",
]

# Where a run's ``model_reported`` came from: the provider's own response, or
# only the setting the harness was given.
ModelSource = Literal["provider", "harness_config"]


class ReadingNote(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1)
    text: str = Field(min_length=1)


class Reading(BaseModel):
    """The contents of ``reading.json``."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_version: Literal[1] = Field(alias="schema")
    english: str = Field(min_length=1)
    heard_as: str | None = None
    notes: list[ReadingNote] = Field(default_factory=list)
    intertexts: list[dict[str, object]] = Field(default_factory=list)
    grounds: str | None = None
    unsure: str | None = None
    legacy_candidate_id: int | None = None
    # Set by the runner, never by a model: the English is long for its Greek.
    maybe_more_than_the_sentence: Literal[True] | None = None


class SourceDocument(RootModel[dict[str, object]]):
    """``source.json`` is any JSON object: the bundle as shown."""


class VerseRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_chapter: int = Field(ge=1, le=28)
    start_verse: int = Field(ge=1)
    end_chapter: int = Field(ge=1, le=28)
    end_verse: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> "VerseRange":
        if self.start_chapter > self.end_chapter:
            raise ValueError("start_chapter must be <= end_chapter")
        if (
            self.start_chapter == self.end_chapter
            and self.start_verse > self.end_verse
        ):
            raise ValueError("start_verse must be <= end_verse")
        return self


class MatchKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sentence_id: str = Field(min_length=1)
    verse_range: VerseRange
    text_sblgnt: str
    fixture_version: str = Field(min_length=1)


class TokenCounts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)
    total_tokens: int | None = Field(default=None, ge=0)


class Run(BaseModel):
    """The contents of ``run.json``."""

    model_config = ConfigDict(extra="forbid")

    recipe_id: str = Field(min_length=1)
    harness: str = Field(min_length=1)
    harness_version: str | None = None
    model_requested: str = Field(min_length=1)
    model_reported: str = Field(min_length=1)
    # Absent in files written before it existed: not known.
    model_reported_by: ModelSource | None = None
    effort: str = ""
    started_at: str | None = None
    ended_at: str | None = None
    generated_at: str = Field(min_length=1)
    latency_ms: int | None = Field(default=None, ge=0)
    tokens: TokenCounts | None = None
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    match_key: MatchKey


class Recipe(BaseModel):
    """The contents of ``recipes/<recipe id>.json``."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    harness: str = Field(min_length=1)
    model: str = Field(min_length=1)
    effort: str
    prompt_id: str = Field(
        min_length=1, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
    )
    prompt_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    source_set_id: SourceSetId
    listener: str | None = None

    @model_validator(mode="after")
    def _listener_nonempty(self) -> "Recipe":
        if self.listener is not None and not self.listener.strip():
            raise ValueError("listener must be null or a non-empty string")
        return self


def missing_listener_fields(reading: Reading, recipe: Recipe) -> list[str]:
    """Return the listener-only reading fields missing from a listener reading."""
    if recipe.listener is None:
        return []
    missing: list[str] = []
    for field in ("heard_as", "grounds", "unsure"):
        value = getattr(reading, field)
        if value is None or not value.strip():
            missing.append(field)
    return missing


def _jsonable(
    payload: BaseModel | Mapping[str, object], *, exclude_none: bool
) -> object:
    if isinstance(payload, BaseModel):
        return payload.model_dump(
            mode="json", by_alias=True, exclude_none=exclude_none
        )
    return dict(payload)


def canonical_json_bytes(
    payload: BaseModel | Mapping[str, object], *, exclude_none: bool = False
) -> bytes:
    """Canonical UTF-8 JSON: sorted keys, no whitespace, ensure_ascii=False."""
    data = _jsonable(payload, exclude_none=exclude_none)
    return json.dumps(
        data,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def json_file_bytes(
    payload: BaseModel | Mapping[str, object], *, exclude_none: bool = False
) -> bytes:
    """Readable deterministic JSON file bytes (indented, trailing newline)."""
    data = _jsonable(payload, exclude_none=exclude_none)
    return (
        json.dumps(
            data,
            ensure_ascii=False,
            sort_keys=True,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")
