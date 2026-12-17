import type { FirstCenturyJewishCandidate } from "../api/types";

type UnknownRecord = Record<string, unknown>;
type Intertext = NonNullable<FirstCenturyJewishCandidate["intertexts"]>[number];

function asRecord(value: unknown): UnknownRecord | null {
  if (value === null || typeof value !== "object" || Array.isArray(value)) {
    return null;
  }
  return value as UnknownRecord;
}

function stringField(record: UnknownRecord, key: string): string | undefined {
  const value = record[key];
  return typeof value === "string" ? value : undefined;
}

function parseIntertext(value: unknown): Intertext | null {
  const record = asRecord(value);
  if (!record) {
    return null;
  }
  const reference = stringField(record, "reference");
  const type = stringField(record, "type");
  const note = stringField(record, "note");
  if (reference === undefined && type === undefined && note === undefined) {
    return null;
  }
  const intertext: Intertext = {};
  if (reference !== undefined) {
    intertext.reference = reference;
  }
  if (type !== undefined) {
    intertext.type = type;
  }
  if (note !== undefined) {
    intertext.note = note;
  }
  return intertext;
}

export function parseStructured(
  text: string,
): FirstCenturyJewishCandidate | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text) as unknown;
  } catch {
    return null;
  }
  const record = asRecord(parsed);
  if (!record) {
    return null;
  }
  const english = stringField(record, "english");
  if (english === undefined) {
    return null;
  }
  const candidate: FirstCenturyJewishCandidate = { english };
  const underlyingHypothesis = stringField(record, "underlying_hypothesis");
  if (underlyingHypothesis !== undefined) {
    candidate.underlying_hypothesis = underlyingHypothesis;
  }
  const culturalNotes = stringField(record, "cultural_notes");
  if (culturalNotes !== undefined) {
    candidate.cultural_notes = culturalNotes;
  }
  const intertextsRaw = record.intertexts;
  if (Array.isArray(intertextsRaw)) {
    const intertexts = intertextsRaw
      .map(parseIntertext)
      .filter((it): it is Intertext => it !== null);
    if (intertexts.length > 0) {
      candidate.intertexts = intertexts;
    }
  }
  const audience = stringField(record, "audience");
  if (audience !== undefined) {
    candidate.audience = audience;
  }
  const pragmaticAct = stringField(record, "pragmatic_act");
  if (pragmaticAct !== undefined) {
    candidate.pragmatic_act = pragmaticAct;
  }
  const confidence = stringField(record, "confidence");
  if (confidence !== undefined) {
    candidate.confidence = confidence;
  }
  return candidate;
}
