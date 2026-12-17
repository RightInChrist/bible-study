/**
 * Orphan disposition choices: no default is ever invented, a choice is
 * complete only when it names its target, and "accept all suggested" fills
 * only untouched sentences that have a suggestion.
 */
import type {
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

export function retainSentenceChoices(
  previous: SentenceChoiceMap,
  fresh: OrphanSummary,
): SentenceChoiceMap {
  const keptIds = new Set(
    fresh.orphan_sentences.map((orphan) => orphan.sentence_id_old),
  );
  const next: SentenceChoiceMap = {};
  for (const [id, choice] of Object.entries(previous)) {
    if (choice !== undefined && keptIds.has(id)) {
      next[id] = choice;
    }
  }
  return next;
}

export function retainRangeChoices(
  previous: RangeChoiceMap,
  fresh: OrphanSummary,
): RangeChoiceMap {
  const keptKeys = new Set(
    fresh.orphan_ranges.map((orphan) => orphan.range_key),
  );
  const next: RangeChoiceMap = {};
  for (const [key, choice] of Object.entries(previous)) {
    if (choice !== undefined && keptKeys.has(key)) {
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
