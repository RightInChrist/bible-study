import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { Route, Routes } from "react-router-dom";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type {
  GsvChapterResponse,
  GsvCoverageResponse,
  GsvReadingProvenance,
  GsvSentence,
} from "../src/api/types";
import { GsvPage } from "../src/routes/GsvPage";
import { renderWithProviders } from "./test-utils";

const READING_ID = "20261217T102030Z-00000001";
const ENGLISH = "Blessed are the poor in spirit — a reading.";
const PROVENANCE_LINE =
  `reading ${READING_ID} / recipe galilean-villager / opencode / ` +
  `deepseek-v4.1-flash / high / listener: a Galilean villager / ` +
  `model ran deepseek-v4.1-flash / 2026-12-17T10:20:30Z`;

function readingProvenance(): GsvReadingProvenance {
  return {
    kind: "reading",
    reading_id: READING_ID,
    recipe: {
      id: "galilean-villager-1234abcd",
      name: "galilean-villager",
      harness: "opencode",
      model: "deepseek-v4.1-flash",
      effort: "high",
      listener: "a Galilean villager",
    },
    recipe_id: "galilean-villager-1234abcd",
    recipe_name: "galilean-villager",
    harness: "opencode",
    model: "deepseek-v4.1-flash",
    effort: "high",
    listener: "a Galilean villager",
    model_ran: "deepseek-v4.1-flash",
    generated_at: "2026-12-17T10:20:30Z",
    greek_changes: [],
  };
}

function sentence(overrides: Partial<GsvSentence> = {}): GsvSentence {
  return {
    sentence_id: "mat-5-4",
    chapter: 5,
    ordinal_in_chapter: 4,
    verse_range: "5:3",
    is_red_letter: true,
    text: ENGLISH,
    provenance: readingProvenance(),
    ...overrides,
  };
}

function fakeChapterJson(gsvSentence: GsvSentence): GsvChapterResponse {
  return {
    chapter: 5,
    coverage: {
      chapter: 5,
      total_sentences: 71,
      total_red_letter_sentences: 68,
      ranked_red_letter_sentences: 1,
      unresolved_ties: 0,
    },
    sentences: [gsvSentence],
  };
}

function fakeCoverage(): GsvCoverageResponse {
  return {
    ranked_sentences: 1,
    total_red_letter_sentences: 164,
    ch5_ranked: 1,
    ch5_total: 68,
    per_chapter: [
      {
        chapter: 5,
        total_sentences: 71,
        total_red_letter_sentences: 68,
        ranked_red_letter_sentences: 1,
        unresolved_ties: 0,
      },
    ],
  };
}

function mountFetch(gsvSentence: GsvSentence, markdownBody: string): void {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/gsv/coverage")) {
        return new Response(JSON.stringify(fakeCoverage()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      if (url.includes("/api/v1/gsv/5") && url.includes("format=json")) {
        return new Response(JSON.stringify(fakeChapterJson(gsvSentence)), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      if (url.includes("/api/v1/gsv/5") && url.includes("format=markdown")) {
        return new Response(markdownBody, {
          status: 200,
          headers: { "content-type": "text/markdown" },
        });
      }
      if (url.includes("/api/v1/gsv/5") && url.includes("format=text")) {
        return new Response(ENGLISH, {
          status: 200,
          headers: { "content-type": "text/plain" },
        });
      }
      if (url.includes("/admin/fixture-status")) {
        return new Response(
          JSON.stringify({
            disk_manifest_hash: "h",
            db_fixture_version: "h",
            stale: false,
            last_imported_at: null,
          }),
          { status: 200 },
        );
      }
      return new Response("{}", { status: 404 });
    }),
  );
}

function renderGsv() {
  return renderWithProviders(
    <Routes>
      <Route path="/gsv/:chapter" element={<GsvPage />} />
    </Routes>,
    { initialEntries: ["/gsv/5"] },
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("GSV view with reading winners", () => {
  it("shows a reading winner's English and provenance line", async () => {
    mountFetch(
      sentence(),
      `# Matthew 5\n\n**5:3** ${ENGLISH}[^mat-5-4]\n\n[^mat-5-4]: ${PROVENANCE_LINE}\n`,
    );
    renderGsv();
    const body = await screen.findByTestId("gsv-body-markdown");
    expect(body).toHaveTextContent(ENGLISH);
    expect(body).toHaveTextContent("galilean-villager");
    expect(body).toHaveTextContent("a Galilean villager");
    expect(body).toHaveTextContent("deepseek-v4.1-flash");
    expect(body).toHaveTextContent("2026-12-17T10:20:30Z");
  });

  it("shows a tie-broken winner that is a reading", async () => {
    const tieBroken = sentence({
      provenance: {
        kind: "tie-broken",
        winner: (readingProvenance() as GsvReadingProvenance),
        tied_against: [
          { kind: "translation", name: "BSB", verse_range: "5:3" },
        ],
        resolved_at: "2026-12-17T12:00:00Z",
        greek_changes: [],
      },
    });
    const markdown =
      `# Matthew 5\n\n**5:3** ${ENGLISH}[^mat-5-4]\n\n` +
      `[^mat-5-4]: tie-broken (resolved 2026-12-17T12:00:00Z) winner: ${PROVENANCE_LINE}\n`;
    mountFetch(tieBroken, markdown);
    renderGsv();
    const body = await screen.findByTestId("gsv-body-markdown");
    expect(body).toHaveTextContent(ENGLISH);
    expect(body).toHaveTextContent("tie-broken");
    expect(body).toHaveTextContent("galilean-villager");
    expect(body).toHaveTextContent("a Galilean villager");
    expect(body).toHaveTextContent("deepseek-v4.1-flash");
    expect(body).toHaveTextContent("2026-12-17T10:20:30Z");
  });

  it("renders the structured JSON reading provenance in the GSV view", async () => {
    mountFetch(sentence(), "# Matthew 5\n");
    renderGsv();
    await screen.findByTestId("gsv-body-markdown");
    await userEvent.click(screen.getByTestId("gsv-format-toggle__json"));
    const jsonBody = await screen.findByTestId("gsv-body-json");
    expect(jsonBody).toHaveTextContent(ENGLISH);
    expect(jsonBody).toHaveTextContent('"kind": "reading"');
    expect(jsonBody).toHaveTextContent("galilean-villager");
    expect(jsonBody).toHaveTextContent("a Galilean villager");
    expect(jsonBody).toHaveTextContent("deepseek-v4.1-flash");
    expect(jsonBody).toHaveTextContent("2026-12-17T10:20:30Z");
  });
});
