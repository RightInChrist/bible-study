/**
 * Orphan disposition choices: no default is ever invented, a choice is
 * complete only when it names its target, and "accept all suggested" fills
 * only untouched sentences that have a suggestion.
 */
import type {
  OrphanRange,
  OrphanSentence,
  OrphanSummary,
  RangeDisposition,
  ReimportRequest,
  SentenceDisposition,
} from "../../api/types";

export type SentenceChoice =
  | { action: "remap"; to: string }
  | { action: "delete" };

export type RangeChoice =
  | { action: "reject" }
  | { action: "reattach"; to_range_key: string }
  | { action: "follow_source" }
  | { action: "keep_overlay" };

export type SentenceChoiceMap = Record<string, SentenceChoice | undefined>;
export type RangeChoiceMap = Record<string, RangeChoice | undefined>;

export function isSentenceChoiceComplete(
  choice: SentenceChoice | undefined,
): boolean {
  if (choice === undefined) return false;
  if (choice.action === "delete") return true;
  return choice.to.trim().length > 0;
}

export function isRangeChoiceComplete(
  choice: RangeChoice | undefined,
): boolean {
  if (choice === undefined) return false;
  if (choice.action === "reattach") {
    return choice.to_range_key.trim().length > 0;
  }
  return true;
}

export function allOrphansChosen(
  summary: OrphanSummary,
  sentenceChoices: SentenceChoiceMap,
  rangeChoices: RangeChoiceMap,
): boolean {
  return (
    summary.orphan_sentences.every((orphan) =>
      isSentenceChoiceComplete(sentenceChoices[orphan.sentence_id_old]),
    ) &&
    summary.orphan_ranges.every((orphan) =>
      isRangeChoiceComplete(rangeChoices[orphan.range_key]),
    )
  );
}

export function acceptAllSuggested(
  summary: OrphanSummary,
  previous: SentenceChoiceMap,
): SentenceChoiceMap {
  const next: SentenceChoiceMap = { ...previous };
  for (const orphan of summary.orphan_sentences) {
    const id = orphan.sentence_id_old;
    if (orphan.suggested_target !== null && previous[id] === undefined) {
      next[id] = { action: "remap", to: orphan.suggested_target };
    }
  }
  return next;
}

function deepEqual(a: unknown, b: unknown): boolean {
  if (a === b) return true;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) {
      return false;
    }
    return a.every((item, index) => deepEqual(item, b[index]));
  }
  if (
    typeof a === "object" &&
    a !== null &&
    typeof b === "object" &&
    b !== null
  ) {
    const aRecord = a as Record<string, unknown>;
    const bRecord = b as Record<string, unknown>;
    const aKeys = Object.keys(aRecord);
    if (aKeys.length !== Object.keys(bRecord).length) return false;
    return aKeys.every(
      (key) =>
        Object.prototype.hasOwnProperty.call(bRecord, key) &&
        deepEqual(aRecord[key], bRecord[key]),
    );
  }
  return false;
}

export function sameSentenceOrphan(
  a: OrphanSentence,
  b: OrphanSentence,
): boolean {
  return (
    a.reason === b.reason &&
    deepEqual(a.aligned_old, b.aligned_old) &&
    deepEqual(a.aligned_new, b.aligned_new) &&
    a.old_text === b.old_text &&
    deepEqual(a.new_texts, b.new_texts) &&
    a.suggested_target === b.suggested_target &&
    deepEqual(a.alternatives, b.alternatives) &&
    deepEqual(a.dependents, b.dependents)
  );
}

export function sameRangeOrphan(a: OrphanRange, b: OrphanRange): boolean {
  return (
    a.reason === b.reason &&
    deepEqual(a.old_bounds, b.old_bounds) &&
    deepEqual(a.new_bounds, b.new_bounds) &&
    a.head_overlay_id === b.head_overlay_id &&
    a.head_rejected === b.head_rejected
  );
}

function sentenceOrphanMaps(
  oldSummary: OrphanSummary,
  fresh: OrphanSummary,
): {
  oldById: Map<string, OrphanSentence>;
  freshById: Map<string, OrphanSentence>;
} {
  return {
    oldById: new Map(
      oldSummary.orphan_sentences.map((orphan) => [
        orphan.sentence_id_old,
        orphan,
      ]),
    ),
    freshById: new Map(
      fresh.orphan_sentences.map((orphan) => [
        orphan.sentence_id_old,
        orphan,
      ]),
    ),
  };
}

function rangeOrphanMaps(
  oldSummary: OrphanSummary,
  fresh: OrphanSummary,
): {
  oldByKey: Map<string, OrphanRange>;
  freshByKey: Map<string, OrphanRange>;
} {
  return {
    oldByKey: new Map(
      oldSummary.orphan_ranges.map((orphan) => [orphan.range_key, orphan]),
    ),
    freshByKey: new Map(
      fresh.orphan_ranges.map((orphan) => [orphan.range_key, orphan]),
    ),
  };
}

export function sentenceChoicesToRechoose(
  previous: SentenceChoiceMap,
  oldSummary: OrphanSummary,
  fresh: OrphanSummary,
): string[] {
  const { oldById, freshById } = sentenceOrphanMaps(oldSummary, fresh);
  const ids: string[] = [];
  for (const [id, choice] of Object.entries(previous)) {
    if (choice === undefined) continue;
    const freshEntry = freshById.get(id);
    if (freshEntry === undefined) continue;
    const oldEntry = oldById.get(id);
    if (oldEntry === undefined || !sameSentenceOrphan(oldEntry, freshEntry)) {
      ids.push(id);
    }
  }
  return ids;
}

export function rangeChoicesToRechoose(
  previous: RangeChoiceMap,
  oldSummary: OrphanSummary,
  fresh: OrphanSummary,
): string[] {
  const { oldByKey, freshByKey } = rangeOrphanMaps(oldSummary, fresh);
  const keys: string[] = [];
  for (const [key, choice] of Object.entries(previous)) {
    if (choice === undefined) continue;
    const freshEntry = freshByKey.get(key);
    if (freshEntry === undefined) continue;
    const oldEntry = oldByKey.get(key);
    if (oldEntry === undefined || !sameRangeOrphan(oldEntry, freshEntry)) {
      keys.push(key);
    }
  }
  return keys;
}

export function retainSentenceChoices(
  previous: SentenceChoiceMap,
  oldSummary: OrphanSummary,
  fresh: OrphanSummary,
): SentenceChoiceMap {
  const { oldById, freshById } = sentenceOrphanMaps(oldSummary, fresh);
  const next: SentenceChoiceMap = {};
  for (const [id, choice] of Object.entries(previous)) {
    if (choice === undefined) continue;
    const oldEntry = oldById.get(id);
    const freshEntry = freshById.get(id);
    if (
      oldEntry !== undefined &&
      freshEntry !== undefined &&
      sameSentenceOrphan(oldEntry, freshEntry)
    ) {
      next[id] = choice;
    }
  }
  return next;
}

export function retainRangeChoices(
  previous: RangeChoiceMap,
  oldSummary: OrphanSummary,
  fresh: OrphanSummary,
): RangeChoiceMap {
  const { oldByKey, freshByKey } = rangeOrphanMaps(oldSummary, fresh);
  const next: RangeChoiceMap = {};
  for (const [key, choice] of Object.entries(previous)) {
    if (choice === undefined) continue;
    const oldEntry = oldByKey.get(key);
    const freshEntry = freshByKey.get(key);
    if (
      oldEntry !== undefined &&
      freshEntry !== undefined &&
      sameRangeOrphan(oldEntry, freshEntry)
    ) {
      next[key] = choice;
    }
  }
  return next;
}

export function buildReimportRequest(
  summary: OrphanSummary,
  sentenceChoices: SentenceChoiceMap,
  rangeChoices: RangeChoiceMap,
): ReimportRequest {
  const sentence_dispositions: Record<string, SentenceDisposition> = {};
  for (const orphan of summary.orphan_sentences) {
    const id = orphan.sentence_id_old;
    const choice = sentenceChoices[id];
    if (!isSentenceChoiceComplete(choice) || choice === undefined) continue;
    if (choice.action === "delete") {
      sentence_dispositions[id] = { action: "delete" };
    } else {
      sentence_dispositions[id] = {
        action: "remap",
        to: choice.to.trim(),
      };
    }
  }
  const range_dispositions: Record<string, RangeDisposition> = {};
  for (const orphan of summary.orphan_ranges) {
    const key = orphan.range_key;
    const choice = rangeChoices[key];
    if (!isRangeChoiceComplete(choice) || choice === undefined) continue;
    if (choice.action === "reattach") {
      range_dispositions[key] = {
        action: "reattach",
        to_range_key: choice.to_range_key.trim(),
      };
    } else {
      range_dispositions[key] = { action: choice.action };
    }
  }
  return {
    force: true,
    orphan_fingerprint: summary.fingerprint,
    sentence_dispositions,
    range_dispositions,
  };
}
