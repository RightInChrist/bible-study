import { describe, it, expect } from "vitest";

import { diffWords, normalizeWord, splitWords } from "../src/lib/wordDiff";

describe("wordDiff", () => {
  it("marks nothing when the text is the same as the base", () => {
    expect(diffWords("Blessed are the poor in spirit.", "Blessed are the poor in spirit.")).toEqual([
      { text: "Blessed", differs: false },
      { text: "are", differs: false },
      { text: "the", differs: false },
      { text: "poor", differs: false },
      { text: "in", differs: false },
      { text: "spirit.", differs: false },
    ]);
  });

  it("marks only the extra words in the reading", () => {
    const words = diffWords(
      "Blessed are the poor in spirit, truly joyful.",
      "Blessed are the poor in spirit.",
    );
    expect(words.filter((w) => w.differs).map((w) => w.text)).toEqual([
      "truly",
      "joyful.",
    ]);
  });

  it("ignores case and punctuation when comparing words", () => {
    const words = diffWords(
      "BLESSED are the poor, in spirit!",
      "blessed are the poor in spirit",
    );
    expect(words.every((w) => !w.differs)).toBe(true);
  });

  it("handles empty input", () => {
    expect(diffWords("", "Blessed are the poor.")).toEqual([]);
    expect(diffWords("", "")).toEqual([]);
    expect(diffWords("Blessed are the poor.", "")).toEqual([
      { text: "Blessed", differs: true },
      { text: "are", differs: true },
      { text: "the", differs: true },
      { text: "poor.", differs: true },
    ]);
    expect(splitWords("   ")).toEqual([]);
    expect(normalizeWord("Spirit,")).toBe("spirit");
  });
});
