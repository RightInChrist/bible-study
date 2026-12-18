from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from api.claude.schemas import SourceSetId


class HealthResponse(BaseModel):
    """Returned by ``GET /api/v1/health``.

    Implements the user-CLAUDE.md "verify your assumptions" rule: the
    ``commit_hash`` must match ``git rev-parse --short HEAD`` so Gavin can
    confirm the running server is the code he expects.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"] = "ok"
    commit_hash: str = Field(description="Short git SHA captured at process startup.")
    env: Literal["development", "staging", "production"]


class FixtureStatusResponse(BaseModel):
    """Returned by ``GET /api/v1/admin/fixture-status`` — Designer status pill."""

    model_config = ConfigDict(extra="forbid")

    disk_manifest_hash: str = Field(
        description="SHA-256 of fixtures/manifest.json computed on demand."
    )
    db_fixture_version: str | None = Field(
        default=None,
        description="manifest_hash recorded by the last successful import; null when "
        "the fixture_version table has not been populated yet.",
    )
    stale: bool = Field(
        description="True iff disk_manifest_hash != db_fixture_version (or db_fixture_version is null)."
    )
    last_imported_at: str | None = Field(
        default=None,
        description="ISO-8601 UTC timestamp recorded by the last successful import; null when not yet imported.",
    )


class ErrorResponse(BaseModel):
    """The single error shape across the API (Architect §HTTP API)."""

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    details: dict[str, object] | None = None


# ---------------------------------------------------------------------------
# Orphan-resolution and reimport contract (plan §4D-iii)
# ---------------------------------------------------------------------------


SentenceOrphanReason = Literal[
    "sentence_id_remapped",
    "sentence_text_changed",
    "sentence_resegmented",
    "sentence_removed",
]
RangeOrphanReason = Literal["source_range_removed", "source_range_changed"]
SentenceTextChangeKind = Literal[
    "cosmetic", "remap_text_changed", "remap_resegmented"
]


class RangeBoundsModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_sentence_id: str
    start_word_offset: int
    end_sentence_id: str
    end_word_offset: int


class DependentCandidateModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_id: int
    style_prompt_version: str
    source_set_id: SourceSetId
    model: str
    generated_at: str
    excerpt: str


class DependentRankingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: str
    entry_count: int
    has_tie_break: bool


class SentenceDependentsModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidates: list[DependentCandidateModel] = Field(default_factory=list)
    ranking: DependentRankingModel | None = None
    tie_break_count: int = 0
    hidden_combo_count: int = 0
    hidden_recipe_count: int = 0
    run_item_count: int = 0
    snapshot_count: int = 0


class OrphanSentenceModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sentence_id_old: str
    reason: SentenceOrphanReason
    aligned_old: list[str]
    aligned_new: list[str]
    old_text: str
    new_texts: list[str]
    suggested_target: str | None
    alternatives: list[str]
    dependents: SentenceDependentsModel


class OrphanRangeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    range_key: str
    reason: RangeOrphanReason
    old_bounds: RangeBoundsModel
    new_bounds: RangeBoundsModel | None
    head_overlay_id: int | None
    head_rejected: bool


class CosmeticChangeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sentence_id: str
    sentence_id_old: str
    old_text: str
    new_text: str
    kind: Literal["cosmetic"] = "cosmetic"


class RemapTextChangeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sentence_id: str
    sentence_id_old: str
    kind: Literal["remap_text_changed", "remap_resegmented"]
    old_text: str
    new_text: str


class BoundsRewriteModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    row_kind: Literal["overlay", "source_range"]
    overlay_id: int | None
    source_range_id: int | None
    range_key: str | None
    old_bounds: RangeBoundsModel
    new_bounds: RangeBoundsModel


class RangeChangeModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    range_key: str
    reason: RangeOrphanReason
    old_bounds: RangeBoundsModel
    new_bounds: RangeBoundsModel | None
    head_overlay_id: int | None
    head_rejected: bool


class OrphanSummary(BaseModel):
    """Shape of ``ErrorResponse.details.orphan_summary`` (plan §4D-iii)."""

    model_config = ConfigDict(extra="forbid")

    orphan_sentences: list[OrphanSentenceModel] = Field(default_factory=list)
    orphan_ranges: list[OrphanRangeModel] = Field(default_factory=list)
    cosmetic_changes: list[CosmeticChangeModel] = Field(default_factory=list)
    overlay_bounds_rewritten: list[BoundsRewriteModel] = Field(
        default_factory=list
    )
    fingerprint: str
    total: int


class SentenceDisposition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["remap", "delete"]
    to: str | None = None

    @model_validator(mode="after")
    def _validate_to(self) -> "SentenceDisposition":
        if self.action == "remap":
            if self.to is None or not self.to.strip():
                raise ValueError("to is required when action is remap")
        elif self.to is not None:
            raise ValueError("to is forbidden when action is delete")
        return self


class RangeDisposition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["reject", "reattach", "follow_source", "keep_overlay"]
    to_range_key: str | None = None

    @model_validator(mode="after")
    def _validate_to_range_key(self) -> "RangeDisposition":
        if self.action == "reattach":
            if self.to_range_key is None or not self.to_range_key.strip():
                raise ValueError("to_range_key is required when action is reattach")
        elif self.to_range_key is not None:
            raise ValueError(
                "to_range_key is forbidden unless action is reattach"
            )
        return self


class ReimportRequest(BaseModel):
    """Request body for ``POST /api/v1/admin/reimport`` (plan §4D-iii)."""

    model_config = ConfigDict(extra="forbid")

    force: bool = False
    orphan_fingerprint: str | None = None
    sentence_dispositions: dict[str, SentenceDisposition] = Field(
        default_factory=dict
    )
    range_dispositions: dict[str, RangeDisposition] = Field(default_factory=dict)


class ReimportResponse(BaseModel):
    """Returned by ``POST /api/v1/admin/reimport`` on success."""

    model_config = ConfigDict(extra="forbid")

    backup_path: str | None = None
    fixture_version: str
    files_imported: int
    sentences_built: int
    words_built: int
    byzantine_verses: int
    english_verses: int
    bib_interlinear_words: int
    red_letter_source_ranges: int
    style_prompts: int
    elapsed_ms: int
    cosmetic_changes: list[CosmeticChangeModel] = Field(default_factory=list)
    remap_text_changes: list[RemapTextChangeModel] = Field(default_factory=list)
    overlay_bounds_rewritten: list[BoundsRewriteModel] = Field(
        default_factory=list
    )
    range_changes: list[RangeChangeModel] = Field(default_factory=list)
    remapped: int = 0
    deleted: int = 0
    red_letter_effective_before: int = 0
    red_letter_effective_after: int = 0
    readings_moved: int = 0
    readings_placed: int = 0
    readings_unmatched: int = 0
    readings_rematched: int = 0


class UnmatchedVerseRange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_chapter: int
    start_verse: int
    end_chapter: int
    end_verse: int


class UnmatchedReadingMatchKey(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sentence_id: str
    verse_range: UnmatchedVerseRange
    text_sblgnt: str
    fixture_version: str


class UnmatchedReadingItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    recipe_id: str
    english: str
    generated_at: str
    match_key: UnmatchedReadingMatchKey


class UnmatchedReadingsResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    readings: list[UnmatchedReadingItem] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Build-static endpoint (Architect §Contracts)
# ---------------------------------------------------------------------------


class BuildStaticRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_unranked_placeholders: bool = True


class BuildStaticCoverage(BaseModel):
    """Architect §BuildStaticCoverage semantics (pinned)."""

    model_config = ConfigDict(extra="forbid")

    ranked: int
    total: int
    ch5_ranked: int
    ch5_total: int


class BuildStaticResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dist_path: str
    files_written: int
    coverage: BuildStaticCoverage
    took_ms: int
