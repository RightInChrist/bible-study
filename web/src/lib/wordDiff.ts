/**
 * Word-level comparison for the Compare tab's base reading.
 *
 * A word is marked when its normalised form (case and punctuation
 * ignored) does not appear anywhere in the base text. `diffWords`
 * returns plain word tokens; React builds the <mark> elements from
 * these arrays, never from an HTML string.
 */
export interface DiffWord {
  text: string;
  differs: boolean;
}

export function normalizeWord(word: string): string {
  return word.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
}

export function splitWords(text: string): string[] {
  const trimmed = text.trim();
  if (trimmed === "") return [];
  return trimmed.split(/\s+/);
}

export function diffWords(text: string, base: string): DiffWord[] {
  const baseWords = new Set(
    splitWords(base)
      .map(normalizeWord)
      .filter((word) => word.length > 0),
  );
  return splitWords(text).map((word) => {
    const normalized = normalizeWord(word);
    return {
      text: word,
      differs: normalized.length > 0 && !baseWords.has(normalized),
    };
  });
}
