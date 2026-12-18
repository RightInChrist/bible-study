/**
 * TypeScript mirrors of the Pydantic response models served by `api/`.
 * Kept in lock-step with `api/sentences/schemas.py` and
 * `api/admin/schemas.py`. Architect §HTTP API: the Pydantic models are
 * the contract; these are the read-side projection of that contract for
 * the React UI.
 *
 * If a backend schema changes, update here in the same slice — the
 * type-checker becomes the alarm bell.
 */

export type TranslationName = "BSB" | "BLB" | "WEB";

export interface SentenceListItem {
  sentence_id: string;
  chapter: number;
  ordinal_in_chapter: number;
  start_verse: number;
  end_verse: number;
  starts_at_verse_boundary: boolean;
  ends_at_verse_boundary: boolean;
  text_preview: string;
  word_count: number;
  is_red_letter: boolean;
}

export interface SentenceListResponse {
  chapter: number;
  sentences: SentenceListItem[];
}

export interface ByzantineVerse {
  chapter: number;
  verse: number;
  text: string;
}

export interface TranslationVerse {
  chapter: number;
  verse: number;
  text: string;
}

export interface TranslationColumn {
  translation: TranslationName;
  verses: TranslationVerse[];
}

export interface BibInterlinearWord {
  chapter: number;
  verse: number;
  position: number;
  greek_form: string;
  strong_id: string;
  transliteration: string;
  english_gloss: string;
  inflected_meaning?: string | null;
}

export interface SentenceParallelResponse {
  sentence_id: string;
  chapter: number;
  ordinal_in_chapter: number;
  start_chapter: number;
  start_verse: number;
  end_chapter: number;
  end_verse: number;
  starts_at_verse_boundary: boolean;
  ends_at_verse_boundary: boolean;
  word_count: number;
  text_sblgnt: string;
  byzantine: ByzantineVerse[];
  english: TranslationColumn[];
  bib_interlinear: BibInterlinearWord[];
  is_red_letter: boolean;
  red_letter_provenance?: RedLetterProvenance | null;
}

// ---------------------------------------------------------------------------
// Red-letter overlays (Slice 7) — mirrors api/red_letter/schemas.py
// ---------------------------------------------------------------------------

export type OverlayOperation =
  | "create"
  | "split"
  | "merge"
  | "extend"
  | "retract"
  | "reject";

export type OverlayOrigin = "berean" | "manual";
export type RedLetterProvenanceOrigin = "berean" | "manual" | "rejected";

export interface Overlay {
  overlay_id: number;
  parent_overlay_id?: number | null;
  source_range_id?: number | null;
  operation: OverlayOperation;
  start_sentence_id?: string | null;
  start_word_offset?: number | null;
  end_sentence_id?: string | null;
  end_word_offset?: number | null;
  rejected: boolean;
  origin: OverlayOrigin;
  created_at: string;
  version: number;
}

export interface OverlayChain {
  source_range_id?: number | null;
  head: Overlay;
  history: Overlay[];
}

export interface OverlayChainResponse {
  chain: OverlayChain;
}

export interface ChapterOverlaysResponse {
  chapter: number;
  chains: OverlayChain[];
  effective_sentence_ids: string[];
}

export interface MarkRedLetterRequest {
  chapter: number;
  start_verse: number;
  end_verse: number;
}

export interface UnmarkRedLetterRequest {
  scope: "source_range" | "manual_overlay";
  target_id: number;
}

export interface RestoreRedLetterRequest {
  scope: "source_range" | "manual_overlay";
  target_id: number;
}

export interface MarkRedLetterResponse {
  overlay: Overlay;
  affected_sentence_ids: string[];
}

export interface UnmarkRedLetterResponse {
  overlay: Overlay;
  affected_sentence_ids: string[];
}

export interface RedLetterProvenance {
  origin: RedLetterProvenanceOrigin;
  source_range_id?: number | null;
  head_overlay_id?: number | null;
}

export interface FixtureStatusResponse {
  disk_manifest_hash: string;
  db_fixture_version: string | null;
  stale: boolean;
  last_imported_at: string | null;
}

export interface ErrorResponse {
  code: string;
  message: string;
  details: Record<string, unknown> | null;
}

// ---------------------------------------------------------------------------
// Generation runs (Slice 3a) — mirrors api/runs/schemas.py
// ---------------------------------------------------------------------------

export type SourceSetId =
  | "SBLGNT_ONLY"
  | "BYZ_ONLY"
  | "BOTH_GREEK"
  | "GREEK_PLUS_BIB"
  | "GREEK_PLUS_BLB"
  | "GREEK_PLUS_BSB"
  | "ENGLISH_ONLY_BSB";

export type RunStatus =
  | "pending"
  | "running"
  | "completed"
  | "failed"
  | "cancelled"
  | "interrupted";

export type ItemStatus = RunStatus;

export type RunScope =
  | { kind: "one_sentence"; sentence_id: string }
  | { kind: "verse_range"; chapter: number; start_verse: number; end_verse: number }
  | { kind: "whole_chapter"; chapter: number }
  | { kind: "all_unranked_red_letter"; as_of?: string | null }
  | { kind: "chapter_summary"; chapter: number };

export type RequestSourceSetId = SourceSetId | "CHAPTER_BUNDLE";

export interface CreateRunRequest {
  scope: RunScope;
  style_prompt_version: string;
  source_set_id: RequestSourceSetId;
  model: string;
  effort?: string;
}

export interface RunResponse {
  run_id: string;
  status: RunStatus;
  style_prompt_version: string;
  source_set_id: RequestSourceSetId;
  model: string;
  items_count: number;
  items_completed: number;
  items_failed: number;
  items_pending: number;
  items_running: number;
  items_cancelled: number;
  items_interrupted: number;
  estimated_worktree_count: number;
  sentence_ids: string[];
  chapter?: number | null;
  parent_run_id?: string | null;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
}

export type StylePromptVersion =
  | "literal-v1"
  | "dynamic-v1"
  | "plainspoken-v1"
  | "first-century-jewish-v1"
  | "first-century-jewish-v2"
  | "chapter-summary-v1";

export interface FirstCenturyJewishCandidate {
  english: string;
  underlying_hypothesis?: string;
  cultural_notes?: string;
  intertexts?: Array<{
    reference?: string;
    type?: string;
    note?: string;
  }>;
  audience?: string;
  pragmatic_act?: string;
  confidence?: string;
}

export interface CandidateResponse {
  candidate_id: number;
  sentence_id: string;
  style_prompt_version: string;
  source_set_id: SourceSetId;
  model: string;
  generated_at: string;
  candidate_text: string;
  source_snapshot_hash: string;
  hidden_bool: boolean;
  latency_ms?: number | null;
  sources_seen: string[];
}

export interface SentenceCandidatesResponse {
  sentence_id: string;
  candidates: CandidateResponse[];
}

// ---------------------------------------------------------------------------
// Rankings (Slice 4) — mirrors api/rankings/schemas.py
// ---------------------------------------------------------------------------

export type RankingTranslationName =
  | "SBLGNT"
  | "BYZ"
  | "BSB"
  | "BLB"
  | "WEB";

export interface TranslationCandidateRef {
  kind: "translation";
  name: RankingTranslationName;
  verse_range: string;
}

export interface ClaudeCandidateRef {
  kind: "claude";
  candidate_id: number;
}

export interface ReadingRecipeInfo {
  id: string;
  name: string;
  harness: string;
  model: string;
  effort: string;
  listener?: string | null;
}

export interface ReadingNote {
  label: string;
  text: string;
}

export interface ReadingIntertext {
  reference?: string;
  type?: string;
  note?: string;
}

export interface ReadingBody {
  english?: string;
  heard_as?: string | null;
  notes?: ReadingNote[];
  intertexts?: ReadingIntertext[];
  grounds?: string | null;
  unsure?: string | null;
  maybe_more_than_the_sentence?: boolean;
  [key: string]: unknown;
}

export interface ReadingCandidateRef {
  kind: "reading";
  reading_id: string;
}

export interface ReadingCandidateResponseRef {
  kind: "reading";
  reading_id: string;
  id?: string | null;
  sentence_id?: string | null;
  recipe?: ReadingRecipeInfo | null;
  recipe_id?: string | null;
  recipe_name?: string | null;
  harness?: string | null;
  model?: string | null;
  effort?: string | null;
  listener?: string | null;
  english?: string | null;
  body?: ReadingBody | null;
  generated_at?: string | null;
  model_ran?: string | null;
}

export type CandidateRef =
  | TranslationCandidateRef
  | ClaudeCandidateRef
  | ReadingCandidateRef;

export type CandidateResponseRef =
  | TranslationCandidateRef
  | ClaudeCandidateRef
  | ReadingCandidateResponseRef;

export interface RankingEntry {
  position: number;
  rank: number;
  tied_with_above: boolean;
  candidate_ref: CandidateResponseRef;
}

export interface RankingEntryRequest {
  position: number;
  rank: number;
  tied_with_above: boolean;
  candidate_ref: CandidateRef;
}

export interface HiddenCombo {
  sentence_id: string;
  style_prompt_version: string;
  source_set_id: string;
  model: string;
  hidden_at: string;
  version: number;
}

export interface TranslationCandidateCard {
  kind: "translation";
  name: RankingTranslationName;
  verse_range: string;
  text: string;
}

export interface ClaudeCandidateCard {
  kind: "claude";
  candidate: CandidateResponse;
}

export interface ReadingCandidateCard {
  kind: "reading";
  id: string;
  reading_id: string;
  sentence_id: string;
  recipe: ReadingRecipeInfo;
  recipe_id: string;
  recipe_name: string;
  harness: string;
  model: string;
  effort: string;
  listener?: string | null;
  english: string;
  body: ReadingBody;
  generated_at: string;
  model_ran: string;
}

export type AvailableCandidate =
  | TranslationCandidateCard
  | ClaudeCandidateCard
  | ReadingCandidateCard;

export interface HiddenRecipe {
  sentence_id: string;
  recipe_id: string;
  hidden_at: string;
}

export type HiddenRecipeResponse = HiddenRecipe;

export interface HideRecipeRequest {
  recipe_id: string;
}

export interface RankingResponse {
  sentence_id: string;
  version: number;
  notes?: string | null;
  entries: RankingEntry[];
  available_candidates: AvailableCandidate[];
  hidden_combos: HiddenCombo[];
  hidden_recipes?: HiddenRecipe[];
}

export interface RankingWriteRequest {
  entries: RankingEntryRequest[];
  notes: string | null;
}

export interface HideComboRequest {
  style_prompt_version: string;
  source_set_id: string;
  model: string;
}

export interface TieBreakRequest {
  winner: CandidateRef;
  tied_against: CandidateRef[];
}

export interface TieBreakResponse {
  sentence_id: string;
  resolved_at: string;
  winner: CandidateResponseRef;
  tied_against: CandidateResponseRef[];
  reason: string;
  version: number;
}


// ---------------------------------------------------------------------------
// Compare tab readings — mirrors api/readings/schemas.py
// ---------------------------------------------------------------------------

export interface SentenceReadingRecipe {
  id: string;
  name: string;
  harness: string;
  model: string;
  effort: string;
  listener?: string | null;
  prompt_id?: string | null;
}

export interface SentenceReading {
  id: string;
  english: string;
  heard_as?: string | null;
  grounds?: string | null;
  unsure?: string | null;
  flags: string[];
  generated_at: string;
  model_ran: string;
  recipe: SentenceReadingRecipe;
  legacy_candidate_id?: number | null;
  legacy_candidate_present: boolean;
  hidden: boolean;
  match_state: "matched" | "placed";
}

export interface ReadingRecipeOption {
  id: string;
  name: string;
}

export interface SentenceReadingsResponse {
  sentence_id: string;
  verse_label: string;
  text_sblgnt: string;
  readings: SentenceReading[];
  recipes: ReadingRecipeOption[];
  models: string[];
  listeners: string[];
}

// ---------------------------------------------------------------------------
// GSV (Slice 5) — mirrors api/gsv/schemas.py
// ---------------------------------------------------------------------------

export interface TranslationWinner {
  kind: "translation";
  name: RankingTranslationName;
  verse_range: string;
}

export interface ClaudeWinner {
  kind: "claude";
  candidate_id: number;
  style_prompt_version: string;
  source_set_id: SourceSetId;
  model: string;
  generated_at: string;
  sources_seen: string[];
}

export interface ReadingWinner {
  kind: "reading";
  reading_id: string;
  recipe: ReadingRecipeInfo;
  recipe_id: string;
  recipe_name: string;
  harness: string;
  model: string;
  effort: string;
  listener?: string | null;
  model_ran: string;
  generated_at: string;
}

export type SingleWinner = TranslationWinner | ClaudeWinner | ReadingWinner;

export interface GsvGreekChange {
  kind: SentenceTextChangeKind;
  old_text: string;
  new_text: string;
  recorded_at: string;
  warning: boolean;
}

export interface GsvTranslationProvenance {
  kind: "translation";
  name: RankingTranslationName;
  verse_range: string;
  greek_changes: GsvGreekChange[];
}

export interface GsvClaudeProvenance {
  kind: "claude";
  candidate_id: number;
  style_prompt_version: string;
  source_set_id: SourceSetId;
  model: string;
  generated_at: string;
  sources_seen: string[];
  greek_changes: GsvGreekChange[];
}

export interface GsvReadingProvenance {
  kind: "reading";
  reading_id: string;
  recipe: ReadingRecipeInfo;
  recipe_id: string;
  recipe_name: string;
  harness: string;
  model: string;
  effort: string;
  listener?: string | null;
  model_ran: string;
  generated_at: string;
  greek_changes: GsvGreekChange[];
}

export interface GsvTieProvenance {
  kind: "tie";
  entries: SingleWinner[];
  greek_changes: GsvGreekChange[];
}

export interface GsvTieBrokenProvenance {
  kind: "tie-broken";
  winner: SingleWinner;
  tied_against: SingleWinner[];
  resolved_at: string;
  greek_changes: GsvGreekChange[];
}

export interface GsvUnrankedProvenance {
  kind: "unranked";
  greek_changes: GsvGreekChange[];
}

export type GsvProvenance =
  | GsvTranslationProvenance
  | GsvClaudeProvenance
  | GsvReadingProvenance
  | GsvTieProvenance
  | GsvTieBrokenProvenance
  | GsvUnrankedProvenance;

export interface GsvSentence {
  sentence_id: string;
  chapter: number;
  ordinal_in_chapter: number;
  verse_range: string;
  is_red_letter: boolean;
  text: string;
  provenance: GsvProvenance;
}

export interface GsvCoverage {
  chapter: number;
  total_sentences: number;
  total_red_letter_sentences: number;
  ranked_red_letter_sentences: number;
  unresolved_ties: number;
}

export interface GsvChapterResponse {
  chapter: number;
  coverage: GsvCoverage;
  sentences: GsvSentence[];
}

export interface GsvPerChapterCoverage {
  chapter: number;
  total_sentences: number;
  total_red_letter_sentences: number;
  ranked_red_letter_sentences: number;
  unresolved_ties: number;
}

export interface GsvCoverageResponse {
  ranked_sentences: number;
  total_red_letter_sentences: number;
  ch5_ranked: number;
  ch5_total: number;
  per_chapter: GsvPerChapterCoverage[];
}

export type GsvFormat = "json" | "text" | "markdown";

// ---------------------------------------------------------------------------
// Admin (Slice 6) — mirrors api/admin/schemas.py
// ---------------------------------------------------------------------------

export type SentenceOrphanReason =
  | "sentence_id_remapped"
  | "sentence_text_changed"
  | "sentence_resegmented"
  | "sentence_removed";

export type RangeOrphanReason =
  | "source_range_removed"
  | "source_range_changed";

export type SentenceTextChangeKind =
  | "cosmetic"
  | "remap_text_changed"
  | "remap_resegmented";

export interface RangeBounds {
  start_sentence_id: string;
  start_word_offset: number;
  end_sentence_id: string;
  end_word_offset: number;
}

export interface DependentCandidate {
  candidate_id: number;
  style_prompt_version: string;
  source_set_id: SourceSetId;
  model: string;
  generated_at: string;
  excerpt: string;
}

export interface DependentRanking {
  status: string;
  entry_count: number;
  has_tie_break: boolean;
}

export interface SentenceDependents {
  candidates: DependentCandidate[];
  ranking: DependentRanking | null;
  tie_break_count: number;
  hidden_combo_count: number;
  run_item_count: number;
  snapshot_count: number;
}

export interface OrphanSentence {
  sentence_id_old: string;
  reason: SentenceOrphanReason;
  aligned_old: string[];
  aligned_new: string[];
  old_text: string;
  new_texts: string[];
  suggested_target: string | null;
  alternatives: string[];
  dependents: SentenceDependents;
}

export interface OrphanRange {
  range_key: string;
  reason: RangeOrphanReason;
  old_bounds: RangeBounds;
  new_bounds: RangeBounds | null;
  head_overlay_id: number | null;
  head_rejected: boolean;
}

export interface CosmeticChange {
  sentence_id: string;
  sentence_id_old: string;
  old_text: string;
  new_text: string;
  kind: "cosmetic";
}

export interface RemapTextChange {
  sentence_id: string;
  sentence_id_old: string;
  kind: "remap_text_changed" | "remap_resegmented";
  old_text: string;
  new_text: string;
}

export interface BoundsRewrite {
  row_kind: "overlay" | "source_range";
  overlay_id: number | null;
  source_range_id: number | null;
  range_key: string | null;
  old_bounds: RangeBounds;
  new_bounds: RangeBounds;
}

export interface RangeChange {
  range_key: string;
  reason: RangeOrphanReason;
  old_bounds: RangeBounds;
  new_bounds: RangeBounds | null;
  head_overlay_id: number | null;
  head_rejected: boolean;
}

export interface OrphanSummary {
  orphan_sentences: OrphanSentence[];
  orphan_ranges: OrphanRange[];
  cosmetic_changes: CosmeticChange[];
  overlay_bounds_rewritten: BoundsRewrite[];
  fingerprint: string;
  total: number;
}

export interface SentenceDisposition {
  action: "remap" | "delete";
  to?: string | null;
}

export interface RangeDisposition {
  action: "reject" | "reattach" | "follow_source" | "keep_overlay";
  to_range_key?: string | null;
}

export interface ReimportRequest {
  force: boolean;
  orphan_fingerprint?: string | null;
  sentence_dispositions?: Record<string, SentenceDisposition>;
  range_dispositions?: Record<string, RangeDisposition>;
}

export interface ReimportResponse {
  backup_path: string | null;
  fixture_version: string;
  files_imported: number;
  sentences_built: number;
  words_built: number;
  byzantine_verses: number;
  english_verses: number;
  bib_interlinear_words: number;
  red_letter_source_ranges: number;
  style_prompts: number;
  elapsed_ms: number;
  cosmetic_changes: CosmeticChange[];
  remap_text_changes: RemapTextChange[];
  overlay_bounds_rewritten: BoundsRewrite[];
  range_changes: RangeChange[];
  remapped: number;
  deleted: number;
  red_letter_effective_before: number;
  red_letter_effective_after: number;
}

export interface BuildStaticRequest {
  include_unranked_placeholders: boolean;
}

export interface BuildStaticCoverage {
  ranked: number;
  total: number;
  ch5_ranked: number;
  ch5_total: number;
}

export interface BuildStaticResponse {
  dist_path: string;
  files_written: number;
  coverage: BuildStaticCoverage;
  took_ms: number;
}

// ---------------------------------------------------------------------------
// Chapter summaries (Slice 8) — mirrors api/chapters/schemas.py
// ---------------------------------------------------------------------------

export interface ChapterSummaryIntertext {
  reference?: string | null;
  type?: string | null;
  note?: string | null;
}

export interface ChapterSummaryKeySentence {
  sentence_id?: string | null;
  verse_range?: string | null;
  why_pivotal?: string | null;
}

export interface ChapterSummaryStructured {
  summary?: string | null;
  narrative_arc?: string | null;
  audience_dynamics?: string | null;
  cultural_throughline?: string | null;
  rhetorical_strategy?: string | null;
  key_intertexts?: ChapterSummaryIntertext[];
  pragmatic_arc?: string | null;
  key_sentences?: ChapterSummaryKeySentence[];
  open_questions?: string | null;
  candidate_ids_consulted?: number[];
}

export interface ChapterSummaryResponse {
  summary_id: number;
  chapter: number;
  prompt_version: string;
  source_set_id: string;
  model: string;
  source_snapshot_hash: string;
  summary: ChapterSummaryStructured;
  raw_summary_text: string;
  generated_at: string;
  run_id?: string | null;
  candidate_ids_consulted: number[];
  candidates_drawn_on: number;
  hidden_bool: boolean;
}

export interface ChapterSummaryListResponse {
  chapter: number;
  summaries: ChapterSummaryResponse[];
}

export interface CreateChapterSummaryRunRequest {
  scope: { kind: "chapter_summary"; chapter: number };
  style_prompt_version: "chapter-summary-v1";
  source_set_id: "CHAPTER_BUNDLE";
  model: string;
  effort?: string;
}
