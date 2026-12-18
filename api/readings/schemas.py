"""Pydantic schemas for the Compare tab's readings endpoint."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


MatchState = Literal["matched", "placed"]


class SentenceReadingRecipe(BaseModel):
    """Recipe fields a reading is labelled with on the Compare tab."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    harness: str
    model: str
    effort: str
    listener: str | None = None
    prompt_id: str | None = None


class SentenceReading(BaseModel):
    """One reading on a sentence as Compare shows it."""

    model_config = ConfigDict(extra="forbid")

    id: str
    english: str
    heard_as: str | None = None
    grounds: str | None = None
    unsure: str | None = None
    flags: list[str] = Field(default_factory=list)
    generated_at: str
    model_ran: str
    recipe: SentenceReadingRecipe
    legacy_candidate_id: int | None = None
    legacy_candidate_present: bool
    hidden: bool = False
    match_state: MatchState


class ReadingRecipeOption(BaseModel):
    """A recipe value present on the sentence, for the filter checklist."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str


class SentenceReadingsResponse(BaseModel):
    """Returned by ``GET /api/v1/sentences/{id}/readings``."""

    model_config = ConfigDict(extra="forbid")

    sentence_id: str
    verse_label: str
    text_sblgnt: str
    readings: list[SentenceReading] = Field(default_factory=list)
    recipes: list[ReadingRecipeOption] = Field(default_factory=list)
    models: list[str] = Field(default_factory=list)
    listeners: list[str] = Field(default_factory=list)
