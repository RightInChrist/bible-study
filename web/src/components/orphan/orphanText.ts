/**
 * Plain-language wording for the orphan-resolution page. Reason codes stay
 * in the data and the request body; the UI tells Gavin what changed.
 */
import type {
  CosmeticChange,
  OrphanRange,
  OrphanSentence,
  RangeOrphanReason,
  RemapTextChange,
  SentenceDependents,
  SentenceOrphanReason,
  SentenceTextChangeKind,
} from "../../api/types";

export function sentenceReasonText(reason: SentenceOrphanReason): string {
  switch (reason) {
    case "sentence_id_remapped":
      return "The Greek text is unchanged, but this sentence's ID shifted in the new fixtures.";
    case "sentence_text_changed":
      return "The Greek text for this sentence changed in the new fixtures.";
    case "sentence_resegmented":
      return "The sentence boundaries changed: this Greek was split or merged with a neighbour.";
    case "sentence_removed":
      return "This sentence no longer exists in the new Greek fixtures.";
  }
}

export function rangeReasonText(reason: RangeOrphanReason): string {
  switch (reason) {
    case "source_range_removed":
      return "This red-letter range was removed from the fixtures.";
    case "source_range_changed":
      return "This red-letter range's start or end moved in the fixtures.";
  }
}

export function greekChangeKindText(kind: SentenceTextChangeKind): string {
  switch (kind) {
    case "cosmetic":
      return "Punctuation-only change (the wording is the same)";
    case "remap_text_changed":
      return "Moved work sits on a sentence whose Greek text changed";
    case "remap_resegmented":
      return "Moved work sits on a re-segmented sentence (split or merged)";
  }
}

function plural(count: number, singular: string, pluralForm: string): string {
  return count === 1 ? singular : pluralForm;
}

export function dependentPartList(dependents: SentenceDependents): string[] {
  const parts: string[] = [];
  const candidateCount = dependents.candidates.length;
  if (candidateCount > 0) {
    parts.push(
      `${candidateCount} Claude ${plural(candidateCount, "candidate", "candidates")}`,
    );
  }
  if (dependents.ranking !== null) {
    const ranking = dependents.ranking;
    const entries = `${ranking.entry_count} ${plural(ranking.entry_count, "entry", "entries")}`;
    const tie = ranking.has_tie_break ? ", has a saved tie-break" : "";
    parts.push(`ranking (${ranking.status}, ${entries}${tie})`);
  }
  if (dependents.tie_break_count > 0) {
    parts.push(
      `${dependents.tie_break_count} tie-break ${plural(dependents.tie_break_count, "decision", "decisions")}`,
    );
  }
  if (dependents.hidden_combo_count > 0) {
    parts.push(
      `${dependents.hidden_combo_count} hidden ${plural(dependents.hidden_combo_count, "combo", "combos")}`,
    );
  }
  if (dependents.run_item_count > 0) {
    parts.push(
      `${dependents.run_item_count} run ${plural(dependents.run_item_count, "item", "items")}`,
    );
  }
  if (dependents.snapshot_count > 0) {
    parts.push(
      `${dependents.snapshot_count} ${plural(dependents.snapshot_count, "snapshot", "snapshots")}`,
    );
  }
  return parts;
}

export function describeDelete(orphan: OrphanSentence): string {
  const dependents = orphan.dependents;
  const parts: string[] = [];
  const candidateCount = dependents.candidates.length;
  if (candidateCount > 0) {
    const candidates = dependents.candidates
      .map(
        (candidate) =>
          `#${candidate.candidate_id} (${candidate.model}, ${candidate.style_prompt_version}, ${candidate.source_set_id})`,
      )
      .join(", ");
    parts.push(
      `${candidateCount} Claude ${plural(candidateCount, "candidate", "candidates")}: ${candidates}`,
    );
  }
  if (dependents.ranking !== null) {
    const ranking = dependents.ranking;
    const tie = ranking.has_tie_break ? ", with a saved tie-break" : "";
    parts.push(
      `the ranking (${ranking.status}, ${ranking.entry_count} ${plural(ranking.entry_count, "entry", "entries")}${tie})`,
    );
  }
  if (dependents.tie_break_count > 0) {
    parts.push(
      `${dependents.tie_break_count} tie-break ${plural(dependents.tie_break_count, "decision", "decisions")}`,
    );
  }
  if (dependents.hidden_combo_count > 0) {
    parts.push(
      `${dependents.hidden_combo_count} hidden ${plural(dependents.hidden_combo_count, "combo", "combos")}`,
    );
  }
  if (dependents.run_item_count > 0) {
    parts.push(
      `${dependents.run_item_count} run ${plural(dependents.run_item_count, "item", "items")}`,
    );
  }
  if (dependents.snapshot_count > 0) {
    parts.push(
      `${dependents.snapshot_count} ${plural(dependents.snapshot_count, "snapshot", "snapshots")}`,
    );
  }
  if (parts.length === 0) {
    return "Delete will remove no dependent work.";
  }
  return `Delete will remove ${parts.join("; ")}. The pre-reimport backup keeps a copy.`;
}

export function boundsText(orphan: OrphanRange): {
  oldBounds: string;
  newBounds: string | null;
} {
  const format = (bounds: { start_sentence_id: string; start_word_offset: number; end_sentence_id: string; end_word_offset: number }): string =>
    `${bounds.start_sentence_id} word ${bounds.start_word_offset} → ${bounds.end_sentence_id} word ${bounds.end_word_offset}`;
  return {
    oldBounds: format(orphan.old_bounds),
    newBounds: orphan.new_bounds === null ? null : format(orphan.new_bounds),
  };
}

export interface GreekChangeDisplay {
  key: string;
  sentenceId: string;
  sentenceIdOld: string;
  kind: SentenceTextChangeKind;
  oldText: string;
  newText: string;
}

export function greekChangeDisplays(
  cosmeticChanges: CosmeticChange[],
  remapTextChanges: RemapTextChange[] = [],
): GreekChangeDisplay[] {
  const cosmetic = cosmeticChanges.map((change, index) => ({
    key: `cosmetic-${change.sentence_id_old}-${index}`,
    sentenceId: change.sentence_id,
    sentenceIdOld: change.sentence_id_old,
    kind: change.kind,
    oldText: change.old_text,
    newText: change.new_text,
  }));
  const remap = remapTextChanges.map((change, index) => ({
    key: `remap-${change.sentence_id_old}-${index}`,
    sentenceId: change.sentence_id,
    sentenceIdOld: change.sentence_id_old,
    kind: change.kind,
    oldText: change.old_text,
    newText: change.new_text,
  }));
  return [...cosmetic, ...remap];
}
