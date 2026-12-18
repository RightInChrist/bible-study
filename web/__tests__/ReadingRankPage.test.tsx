import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { Route, Routes } from "react-router-dom";
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type {
  HiddenRecipe,
  RankingResponse,
  RankingWriteRequest,
  ReadingBody,
  ReadingCandidateCard,
  ReadingCandidateResponseRef,
  ReadingRecipeInfo,
  SentenceListResponse,
  SentenceParallelResponse,
  TieBreakRequest,
  TieBreakResponse,
} from "../src/api/types";
import { RankPage } from "../src/routes/RankPage";
import { renderWithProviders } from "./test-utils";

const SENTENCE_ID = "mat-5-3";
const READING_ID = "20261217T102030Z-00000001";
const RECIPE_ID = "galilean-villager-1234abcd";
const READING_ENGLISH = "Blessed are the poor in spirit — a reading.";
const BSB_TEXT =
  "Blessed are the poor in spirit, for theirs is the kingdom of heaven.";

function recipe(): ReadingRecipeInfo {
  return {
    id: RECIPE_ID,
    name: "galilean-villager",
    harness: "opencode",
    model: "deepseek-v4.1-flash",
    effort: "high",
    listener: "a Galilean villager",
  };
}

function readingBody(overrides: Partial<ReadingBody> = {}): ReadingBody {
  return {
    english: READING_ENGLISH,
    heard_as: "He meant the poor are God's clients.",
    grounds: "πτωχοί is concrete poverty.",
    unsure: "Whether spirit means Holy Spirit.",
    ...overrides,
  };
}

function readingCard(overrides: Partial<ReadingCandidateCard> = {}): ReadingCandidateCard {
  return {
    kind: "reading",
    id: READING_ID,
    reading_id: READING_ID,
    sentence_id: SENTENCE_ID,
    recipe: recipe(),
    recipe_id: RECIPE_ID,
    recipe_name: "galilean-villager",
    harness: "opencode",
    model: "deepseek-v4.1-flash",
    effort: "high",
    listener: "a Galilean villager",
    english: READING_ENGLISH,
    body: readingBody(),
    generated_at: "2026-12-17T10:20:30Z",
    model_ran: "deepseek-v4.1-flash",
    ...overrides,
  };
}

function readingResponseRef(
  overrides: Partial<ReadingCandidateResponseRef> = {},
): ReadingCandidateResponseRef {
  return {
    kind: "reading",
    reading_id: READING_ID,
    id: READING_ID,
    sentence_id: SENTENCE_ID,
    recipe: recipe(),
    recipe_id: RECIPE_ID,
    recipe_name: "galilean-villager",
    harness: "opencode",
    model: "deepseek-v4.1-flash",
    effort: "high",
    listener: "a Galilean villager",
    english: READING_ENGLISH,
    body: readingBody(),
    generated_at: "2026-12-17T10:20:30Z",
    model_ran: "deepseek-v4.1-flash",
    ...overrides,
  };
}

function bsbCard() {
  return {
    kind: "translation" as const,
    name: "BSB" as const,
    verse_range: "5:3",
    text: BSB_TEXT,
  };
}

function fakeParallel(): SentenceParallelResponse {
  return {
    sentence_id: SENTENCE_ID,
    chapter: 5,
    ordinal_in_chapter: 3,
    start_chapter: 5,
    start_verse: 3,
    end_chapter: 5,
    end_verse: 3,
    starts_at_verse_boundary: true,
    ends_at_verse_boundary: true,
    word_count: 12,
    text_sblgnt: "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι …",
    byzantine: [{ chapter: 5, verse: 3, text: "Μακαριοι οι πτωχοι …" }],
    english: [],
    bib_interlinear: [],
    is_red_letter: true,
  };
}

function fakeChapterList(): SentenceListResponse {
  return {
    chapter: 5,
    sentences: [
      {
        sentence_id: SENTENCE_ID,
        chapter: 5,
        ordinal_in_chapter: 3,
        start_verse: 3,
        end_verse: 3,
        starts_at_verse_boundary: true,
        ends_at_verse_boundary: true,
        text_preview: "Μακάριοι οἱ πτωχοὶ …",
        word_count: 12,
        is_red_letter: true,
      },
    ],
  };
}

function fakeRanking(overrides: Partial<RankingResponse> = {}): RankingResponse {
  return {
    sentence_id: SENTENCE_ID,
    version: 0,
    notes: null,
    entries: [],
    available_candidates: [bsbCard(), readingCard()],
    hidden_combos: [],
    hidden_recipes: [],
    ...overrides,
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

interface MockHandlers {
  ranking?: RankingResponse;
  putHandler?: (
    body: RankingWriteRequest,
    headers: Headers,
  ) => { status: number; json: unknown } | Promise<{ status: number; json: unknown }>;
  hideRecipeHandler?: (
    body: { recipe_id: string },
    headers: Headers,
  ) => { status: number; json: unknown };
  unhideRecipeHandler?: (recipeId: string, headers: Headers) => { status: number; json: unknown };
  unhideComboHandler?: (comboId: string, headers: Headers) => { status: number; json: unknown };
  tieBreakHandler?: (
    body: TieBreakRequest,
    headers: Headers,
  ) => { status: number; json: unknown };
}

function mountFetch(handlers: MockHandlers = {}): ReturnType<typeof vi.fn> {
  const initialRanking = handlers.ranking ?? fakeRanking();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input.toString();
    const method = (init?.method ?? "GET").toUpperCase();
    const headers = new Headers(init?.headers);
    if (url.includes("/parallel")) {
      return jsonResponse(fakeParallel());
    }
    if (url.includes("/ranking") && method === "GET") {
      return jsonResponse(initialRanking);
    }
    if (url.includes("/ranking") && method === "PUT") {
      if (!handlers.putHandler) return jsonResponse({}, 404);
      const body = init?.body
        ? (JSON.parse(init.body as string) as RankingWriteRequest)
        : { entries: [], notes: null };
      const result = await handlers.putHandler(body, headers);
      return jsonResponse(result.json, result.status);
    }
    if (url.includes("/hidden-recipes") && method === "POST") {
      if (!handlers.hideRecipeHandler) return jsonResponse({}, 404);
      const body = init?.body
        ? (JSON.parse(init.body as string) as { recipe_id: string })
        : { recipe_id: "" };
      const result = handlers.hideRecipeHandler(body, headers);
      return jsonResponse(result.json, result.status);
    }
    if (url.includes("/hidden-recipes/") && method === "DELETE") {
      if (!handlers.unhideRecipeHandler) return jsonResponse({}, 404);
      const recipeId = decodeURIComponent(
        url.slice(url.indexOf("/hidden-recipes/") + "/hidden-recipes/".length),
      );
      const result = handlers.unhideRecipeHandler(recipeId, headers);
      return jsonResponse(result.json, result.status);
    }
    if (url.includes("/hidden-combos/") && method === "DELETE") {
      if (!handlers.unhideComboHandler) return jsonResponse({}, 404);
      const comboId = decodeURIComponent(
        url.slice(url.indexOf("/hidden-combos/") + "/hidden-combos/".length),
      );
      const result = handlers.unhideComboHandler(comboId, headers);
      return jsonResponse(result.json, result.status);
    }
    if (url.includes("/tie-break") && method === "POST") {
      if (!handlers.tieBreakHandler) return jsonResponse({}, 404);
      const body = init?.body
        ? (JSON.parse(init.body as string) as TieBreakRequest)
        : { winner: { kind: "translation" as const, name: "BSB" as const, verse_range: "5:3" }, tied_against: [] };
      const result = handlers.tieBreakHandler(body, headers);
      return jsonResponse(result.json, result.status);
    }
    if (url.includes("/sentences?chapter=")) {
      return jsonResponse(fakeChapterList());
    }
    return jsonResponse({}, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderRank() {
  return renderWithProviders(
    <Routes>
      <Route path="/sentence/:id/rank" element={<RankPage />} />
    </Routes>,
    { initialEntries: [`/sentence/${SENTENCE_ID}/rank`] },
  );
}

function calls(fetchMock: ReturnType<typeof mountFetch>, method: string, suffix: string) {
  return fetchMock.mock.calls.filter(([input, init]) => {
    const url = typeof input === "string" ? input : input.toString();
    const m = ((init as RequestInit | undefined)?.method ?? "GET").toUpperCase();
    return m === method && url.endsWith(suffix);
  }) as Array<[RequestInfo | URL, RequestInit]>;
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("RankPage readings", () => {
  it("shows a reading in Unranked with its recipe line and saves an id-only request ref", async () => {
    const putHandler = vi.fn((body: RankingWriteRequest, headers: Headers) => ({
      status: 200,
      json: fakeRanking({
        version: Number.parseInt(headers.get("If-Match") ?? "0", 10) + 1,
        entries: body.entries.map((entry) => ({
          ...entry,
          candidate_ref:
            entry.candidate_ref.kind === "reading"
              ? readingResponseRef()
              : entry.candidate_ref,
        })),
      }),
    }));
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    const unrankedCard = (await screen.findAllByTestId("unranked-card")).find((el) =>
      (el.textContent ?? "").includes(READING_ENGLISH),
    );
    expect(unrankedCard).toBeDefined();
    expect(unrankedCard).toHaveTextContent("galilean-villager");
    expect(unrankedCard).toHaveTextContent("a Galilean villager");
    expect(unrankedCard).toHaveTextContent("opencode");
    expect(unrankedCard).toHaveTextContent("deepseek-v4.1-flash");
    expect(unrankedCard).toHaveTextContent("high");
    expect(unrankedCard).toHaveTextContent("model ran deepseek-v4.1-flash");
    expect(unrankedCard).toHaveTextContent("2026-12-17T10:20:30Z");

    await userEvent.click(
      within(unrankedCard as HTMLElement).getByTestId("unranked-card__add"),
    );
    expect(screen.getByTestId("rank-card")).toHaveTextContent(READING_ENGLISH);
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    const putCall = calls(fetchMock, "PUT", `/sentences/${SENTENCE_ID}/ranking`)[0];
    expect(putCall).toBeDefined();
    const body = JSON.parse(putCall[1].body as string) as RankingWriteRequest;
    expect(body.entries).toHaveLength(1);
    expect(body.entries[0].candidate_ref).toEqual({
      kind: "reading",
      reading_id: READING_ID,
    });
    expect(Object.keys(body.entries[0].candidate_ref).sort()).toEqual([
      "kind",
      "reading_id",
    ]);
    expect(body.entries[0].position).toBe(1);
    expect(body.entries[0].rank).toBe(1);
  });

  it("renders a saved reading entry from its response ref card fields when no card is listed", async () => {
    mountFetch({
      ranking: fakeRanking({
        version: 2,
        available_candidates: [],
        entries: [
          {
            position: 1,
            rank: 1,
            tied_with_above: false,
            candidate_ref: readingResponseRef(),
          },
        ],
      }),
    });
    renderRank();
    const card = await screen.findByTestId("rank-card");
    expect(card).toHaveTextContent(READING_ENGLISH);
    expect(card).toHaveTextContent("galilean-villager");
    expect(card).toHaveTextContent("Imagined listener: a Galilean villager");
    expect(card).toHaveTextContent("model ran deepseek-v4.1-flash");
    expect(card).toHaveTextContent("2026-12-17T10:20:30Z");
  });

  it("renders reading text as plain text and never creates script or img elements", async () => {
    const injected =
      "<script>alert(1)</script><img src=x onerror=alert(1)>";
    mountFetch({
      ranking: fakeRanking({
        available_candidates: [
          readingCard({ id: READING_ID, reading_id: READING_ID, english: injected }),
        ],
        entries: [],
      }),
    });
    renderRank();
    const card = await screen.findByTestId("unranked-card");
    expect(card.textContent).toContain(injected);
    expect(document.querySelector("script")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
  });

  it("shows a reading's body parts in the Notes fold-out and shows the length flag", async () => {
    const body = readingBody({
      notes: [{ label: "Context", text: "A first-century Galilean setting." }],
      intertexts: [{ reference: "Isa 61:1", type: "allusion", note: "good news to the poor" }],
      custom_field: "extra reading body text",
      maybe_more_than_the_sentence: true,
    });
    mountFetch({
      ranking: fakeRanking({
        available_candidates: [readingCard({ body })],
      }),
    });
    renderRank();
    const card = await screen.findByTestId("unranked-card");
    expect(card).toHaveTextContent(/maybe more than the sentence/);
    expect(card).not.toHaveTextContent("maybe_more_than_the_sentence");
    const details = within(card).getByText("Notes").closest("details");
    expect(details).not.toBeNull();
    expect(details).not.toHaveAttribute("open");
    await userEvent.click(within(card).getByText("Notes"));
    expect(details).toHaveAttribute("open");
    expect(card).toHaveTextContent("He meant the poor are God's clients.");
    expect(card).toHaveTextContent("πτωχοί is concrete poverty.");
    expect(card).toHaveTextContent("Whether spirit means Holy Spirit.");
    expect(card).toHaveTextContent("A first-century Galilean setting.");
    expect(card).toHaveTextContent("Isa 61:1");
    expect(card).toHaveTextContent("extra reading body text");
  });

  it("shows the API's 422 message on save", async () => {
    const message = "reading 'missing' is not on sentence 'mat-5-3'";
    mountFetch({
      putHandler: () => ({
        status: 422,
        json: {
          code: "invalid_reading_reference",
          message,
          details: null,
        },
      }),
    });
    renderRank();
    const unrankedCard = (await screen.findAllByTestId("unranked-card")).find((el) =>
      (el.textContent ?? "").includes(READING_ENGLISH),
    );
    await userEvent.click(
      within(unrankedCard as HTMLElement).getByTestId("unranked-card__add"),
    );
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    const error = await screen.findByTestId("rank-save-error");
    expect(error).toHaveAttribute("role", "alert");
    expect(error).toHaveTextContent(message);
  });
});

describe("RankPage reading tie-breaks", () => {
  function tiedRanking(): RankingResponse {
    return fakeRanking({
      version: 4,
      available_candidates: [bsbCard(), readingCard()],
      entries: [
        {
          position: 1,
          rank: 1,
          tied_with_above: false,
          candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
        },
        {
          position: 2,
          rank: 1,
          tied_with_above: true,
          candidate_ref: readingResponseRef(),
        },
      ],
    });
  }

  it("breaks a tie for the reading, posting id-only refs", async () => {
    let posted: TieBreakRequest | null = null;
    let postedHeaders: Headers | null = null;
    const tieBreakHandler = vi.fn((body: TieBreakRequest, headers: Headers) => {
      posted = body;
      postedHeaders = headers;
      const response: TieBreakResponse = {
        sentence_id: SENTENCE_ID,
        resolved_at: "2026-12-17T12:00:00Z",
        winner: readingResponseRef(),
        tied_against: [
          { kind: "translation", name: "BSB", verse_range: "5:3" },
        ],
        reason: "tie-broken-by-Gavin",
        version: 5,
      };
      return { status: 200, json: response };
    });
    mountFetch({ ranking: tiedRanking(), tieBreakHandler });
    renderRank();
    await screen.findByTestId("tie-break-control");
    const readingOption = screen
      .getAllByTestId("tie-break-option")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    expect(readingOption).toBeDefined();
    expect(readingOption).toHaveTextContent(READING_ENGLISH);
    await userEvent.click(
      within(readingOption as HTMLElement).getByTestId("tie-break-winner"),
    );
    await waitFor(() => expect(tieBreakHandler).toHaveBeenCalledOnce());
    expect(postedHeaders).not.toBeNull();
    expect((postedHeaders as unknown as Headers).get("If-Match")).toBe("4");
    expect(posted).toEqual({
      winner: { kind: "reading", reading_id: READING_ID },
      tied_against: [{ kind: "translation", name: "BSB", verse_range: "5:3" }],
    });
    const readingWinner = (posted as unknown as TieBreakRequest).winner;
    expect(Object.keys(readingWinner).sort()).toEqual(["kind", "reading_id"]);
    const result = await screen.findByTestId("tie-break-result");
    expect(result).toHaveTextContent("galilean-villager");
    expect(result).toHaveTextContent(READING_ENGLISH);
  });

  it("breaks a tie for the translation, posting the reading in tied_against as an id-only ref", async () => {
    let posted: TieBreakRequest | null = null;
    const tieBreakHandler = vi.fn((body: TieBreakRequest) => {
      posted = body;
      return {
        status: 200,
        json: {
          sentence_id: SENTENCE_ID,
          resolved_at: "2026-12-17T12:00:00Z",
          winner: { kind: "translation", name: "BSB", verse_range: "5:3" },
          tied_against: [readingResponseRef()],
          reason: "tie-broken-by-Gavin",
          version: 5,
        } satisfies TieBreakResponse,
      };
    });
    mountFetch({ ranking: tiedRanking(), tieBreakHandler });
    renderRank();
    await screen.findByTestId("tie-break-control");
    const translationOption = screen
      .getAllByTestId("tie-break-option")
      .find((el) => el.getAttribute("data-candidate-kind") === "translation");
    expect(translationOption).toBeDefined();
    await userEvent.click(
      within(translationOption as HTMLElement).getByTestId("tie-break-winner"),
    );
    await waitFor(() => expect(tieBreakHandler).toHaveBeenCalledOnce());
    expect(posted).toEqual({
      winner: { kind: "translation", name: "BSB", verse_range: "5:3" },
      tied_against: [{ kind: "reading", reading_id: READING_ID }],
    });
    const tied = (posted as unknown as TieBreakRequest).tied_against[0];
    expect(Object.keys(tied).sort()).toEqual(["kind", "reading_id"]);
  });
  function readingTieBreakHandler(version = 5): ReturnType<typeof vi.fn> {
    return vi.fn((_body: TieBreakRequest) => ({
      status: 200,
      json: {
        sentence_id: SENTENCE_ID,
        resolved_at: "2026-12-17T12:00:00Z",
        winner: readingResponseRef(),
        tied_against: [
          { kind: "translation", name: "BSB", verse_range: "5:3" },
        ],
        reason: "tie-broken-by-Gavin",
        version,
      } satisfies TieBreakResponse,
    }));
  }

  function putEchoingTiedEntries() {
    return vi.fn((body: RankingWriteRequest, headers: Headers) => ({
      status: 200,
      json: fakeRanking({
        version: Number.parseInt(headers.get("If-Match") ?? "0", 10) + 1,
        entries: body.entries.map((entry) => ({
          position: entry.position,
          rank: entry.rank,
          tied_with_above: entry.tied_with_above,
          candidate_ref:
            entry.candidate_ref.kind === "reading"
              ? readingResponseRef()
              : entry.candidate_ref,
        })),
      }),
    }));
  }

  it("clears the tie-break result when the tie is undone and saved", async () => {
    const tieBreakHandler = readingTieBreakHandler();
    const putHandler = putEchoingTiedEntries();
    mountFetch({ ranking: tiedRanking(), tieBreakHandler, putHandler });
    renderRank();
    await screen.findByTestId("tie-break-control");
    const readingOption = screen
      .getAllByTestId("tie-break-option")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    await userEvent.click(
      within(readingOption as HTMLElement).getByTestId("tie-break-winner"),
    );
    await screen.findByTestId("tie-break-result");

    const readingCard = screen
      .getAllByTestId("rank-card")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    await userEvent.click(
      within(readingCard as HTMLElement).getByTestId("rank-card__tie"),
    );
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    await waitFor(() =>
      expect(screen.queryByTestId("tie-break-result")).not.toBeInTheDocument(),
    );
  });

  it("clears the tie-break result when the winning recipe is hidden", async () => {
    const tieBreakHandler = readingTieBreakHandler();
    const hideRecipeHandler = vi.fn(
      (body: { recipe_id: string }, headers: Headers) => {
        expect(headers.get("If-Match")).toBe("5");
        expect(body).toEqual({ recipe_id: RECIPE_ID });
        return {
          status: 200,
          json: fakeRanking({
            version: 6,
            available_candidates: [bsbCard()],
            entries: [
              {
                position: 1,
                rank: 1,
                tied_with_above: false,
                candidate_ref: {
                  kind: "translation" as const,
                  name: "BSB" as const,
                  verse_range: "5:3",
                },
              },
            ],
            hidden_recipes: [
              {
                sentence_id: SENTENCE_ID,
                recipe_id: RECIPE_ID,
                hidden_at: "2026-12-17T12:00:00Z",
              },
            ],
          }),
        };
      },
    );
    mountFetch({ ranking: tiedRanking(), tieBreakHandler, hideRecipeHandler });
    renderRank();
    await screen.findByTestId("tie-break-control");
    const readingOption = screen
      .getAllByTestId("tie-break-option")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    await userEvent.click(
      within(readingOption as HTMLElement).getByTestId("tie-break-winner"),
    );
    await screen.findByTestId("tie-break-result");

    const readingCard = screen
      .getAllByTestId("rank-card")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    await userEvent.click(
      within(readingCard as HTMLElement).getByTestId("rank-card__hide"),
    );
    await waitFor(() => expect(hideRecipeHandler).toHaveBeenCalledOnce());
    await waitFor(() =>
      expect(screen.queryByTestId("tie-break-result")).not.toBeInTheDocument(),
    );
  });

  it("requires the rank-1 tie to be saved before a winner can be chosen", async () => {
    let posted: TieBreakRequest | null = null;
    const tieBreakHandler = vi.fn((body: TieBreakRequest) => {
      posted = body;
      return {
        status: 200,
        json: {
          sentence_id: SENTENCE_ID,
          resolved_at: "2026-12-17T12:00:00Z",
          winner: readingResponseRef(),
          tied_against: [
            { kind: "translation", name: "BSB", verse_range: "5:3" },
          ],
          reason: "tie-broken-by-Gavin",
          version: 2,
        } satisfies TieBreakResponse,
      };
    });
    const putHandler = putEchoingTiedEntries();
    const fetchMock = mountFetch({
      ranking: fakeRanking({ version: 0, entries: [] }),
      putHandler,
      tieBreakHandler,
    });
    renderRank();
    const unranked = await screen.findAllByTestId("unranked-card");
    const bsbUnranked = unranked.find((el) =>
      (el.textContent ?? "").includes(BSB_TEXT),
    );
    const readingUnranked = unranked.find((el) =>
      (el.textContent ?? "").includes(READING_ENGLISH),
    );
    await userEvent.click(
      within(bsbUnranked as HTMLElement).getByTestId("unranked-card__add"),
    );
    await userEvent.click(
      within(readingUnranked as HTMLElement).getByTestId("unranked-card__add"),
    );
    const readingCard = screen
      .getAllByTestId("rank-card")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    await userEvent.click(
      within(readingCard as HTMLElement).getByTestId("rank-card__tie"),
    );

    const hint = await screen.findByText(
      "Save the ranking first, then pick the winner.",
    );
    expect(hint).toBeInTheDocument();
    const disabledButtons = screen.getAllByTestId("tie-break-winner");
    expect(disabledButtons).toHaveLength(2);
    for (const button of disabledButtons) {
      expect(button).toBeDisabled();
    }
    expect(calls(fetchMock, "POST", "/tie-break")).toHaveLength(0);

    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    await waitFor(() =>
      expect(
        screen.queryByText("Save the ranking first, then pick the winner."),
      ).not.toBeInTheDocument(),
    );
    const enabledButtons = screen.getAllByTestId("tie-break-winner");
    for (const button of enabledButtons) {
      expect(button).toBeEnabled();
    }
    const readingOption = screen
      .getAllByTestId("tie-break-option")
      .find((el) => el.getAttribute("data-candidate-kind") === "reading");
    await userEvent.click(
      within(readingOption as HTMLElement).getByTestId("tie-break-winner"),
    );
    await waitFor(() => expect(tieBreakHandler).toHaveBeenCalledOnce());
    expect(posted).toEqual({
      winner: { kind: "reading", reading_id: READING_ID },
      tied_against: [
        { kind: "translation", name: "BSB", verse_range: "5:3" },
      ],
    });
  });
});

describe("RankPage mutation errors", () => {
  it("clears an earlier action error when a later action succeeds", async () => {
    const hiddenCombo = {
      sentence_id: SENTENCE_ID,
      style_prompt_version: "literal-v1",
      source_set_id: "BOTH_GREEK",
      model: "claude-opus-4-7+xhigh",
      hidden_at: "2026-12-17T12:00:00Z",
      version: 2,
    };
    const hideRecipeHandler = vi.fn(() => ({
      status: 422,
      json: {
        code: "invalid_reading_reference",
        message: "cannot hide this recipe",
        details: null,
      },
    }));
    const unhideComboHandler = vi.fn(() => ({
      status: 200,
      json: fakeRanking({ version: 3, hidden_combos: [] }),
    }));
    mountFetch({
      ranking: fakeRanking({
        version: 2,
        hidden_combos: [hiddenCombo],
        available_candidates: [bsbCard(), readingCard()],
      }),
      hideRecipeHandler,
      unhideComboHandler,
    });
    renderRank();
    const readingUnranked = (await screen.findAllByTestId("unranked-card")).find(
      (el) => (el.textContent ?? "").includes(READING_ENGLISH),
    );
    await userEvent.click(
      within(readingUnranked as HTMLElement).getByTestId("unranked-card__hide"),
    );
    const error = await screen.findByTestId("rank-save-error");
    expect(error).toHaveTextContent("cannot hide this recipe");

    await userEvent.click(screen.getByTestId("hidden-combo__unhide"));
    await waitFor(() => expect(unhideComboHandler).toHaveBeenCalledOnce());
    await waitFor(() =>
      expect(screen.queryByTestId("rank-save-error")).not.toBeInTheDocument(),
    );
  });
});

describe("RankPage hidden recipes", () => {
  it("hides a reading's recipe with If-Match, removes the card, lists it and un-hides it", async () => {
    const hidden: HiddenRecipe = {
      sentence_id: SENTENCE_ID,
      recipe_id: RECIPE_ID,
      hidden_at: "2026-12-17T12:00:00Z",
    };
    const hiddenResponse = fakeRanking({
      version: 3,
      available_candidates: [bsbCard()],
      hidden_recipes: [hidden],
    });
    const unhiddenResponse = fakeRanking({
      version: 4,
      available_candidates: [bsbCard(), readingCard()],
      hidden_recipes: [],
    });
    const hideRecipeHandler = vi.fn(
      (body: { recipe_id: string }, headers: Headers) => {
        expect(headers.get("If-Match")).toBe("2");
        expect(body).toEqual({ recipe_id: RECIPE_ID });
        return { status: 200, json: hiddenResponse };
      },
    );
    const unhideRecipeHandler = vi.fn((recipeId: string, headers: Headers) => {
      expect(recipeId).toBe(RECIPE_ID);
      expect(headers.get("If-Match")).toBe("3");
      return { status: 200, json: unhiddenResponse };
    });
    const fetchMock = mountFetch({
      ranking: fakeRanking({ version: 2 }),
      hideRecipeHandler,
      unhideRecipeHandler,
    });
    renderRank();
    const readingUnranked = (await screen.findAllByTestId("unranked-card")).find(
      (el) => (el.textContent ?? "").includes(READING_ENGLISH),
    );
    expect(readingUnranked).toBeDefined();
    await userEvent.click(
      within(readingUnranked as HTMLElement).getByTestId("unranked-card__hide"),
    );
    await waitFor(() => expect(hideRecipeHandler).toHaveBeenCalledOnce());
    const postCalls = fetchMock.mock.calls.filter(([input, init]) => {
      const url = String(input);
      return (
        url.endsWith(`/sentences/${SENTENCE_ID}/hidden-recipes`) &&
        ((init as RequestInit | undefined)?.method ?? "GET").toUpperCase() === "POST"
      );
    });
    expect(postCalls).toHaveLength(1);
    await waitFor(() =>
      expect(screen.queryByText(READING_ENGLISH)).not.toBeInTheDocument(),
    );
    const hiddenRecipeItem = await screen.findByTestId("hidden-recipe");
    expect(hiddenRecipeItem).toHaveTextContent(RECIPE_ID);
    await userEvent.click(
      within(hiddenRecipeItem).getByTestId("hidden-recipe__unhide"),
    );
    await waitFor(() => expect(unhideRecipeHandler).toHaveBeenCalledOnce());
    const deleteCalls = fetchMock.mock.calls.filter(([input, init]) => {
      const url = String(input);
      return (
        url.endsWith(
          `/sentences/${SENTENCE_ID}/hidden-recipes/${encodeURIComponent(RECIPE_ID)}`,
        ) &&
        ((init as RequestInit | undefined)?.method ?? "GET").toUpperCase() === "DELETE"
      );
    });
    expect(deleteCalls).toHaveLength(1);
    await waitFor(() =>
      expect(screen.queryByTestId("hidden-recipe")).not.toBeInTheDocument(),
    );
  });

  it("lists hidden combos next to hidden recipes and un-hides a combo", async () => {
    const hiddenCombo = {
      sentence_id: SENTENCE_ID,
      style_prompt_version: "literal-v1",
      source_set_id: "BOTH_GREEK",
      model: "claude-opus-4-7+xhigh",
      hidden_at: "2026-12-17T12:00:00Z",
      version: 2,
    };
    const hidden: HiddenRecipe = {
      sentence_id: SENTENCE_ID,
      recipe_id: RECIPE_ID,
      hidden_at: "2026-12-17T12:00:00Z",
    };
    const unhideComboHandler = vi.fn((comboId: string, headers: Headers) => {
      expect(comboId).toBe("literal-v1|BOTH_GREEK|claude-opus-4-7+xhigh");
      expect(headers.get("If-Match")).toBe("5");
      return {
        status: 200,
        json: fakeRanking({
          version: 6,
          hidden_combos: [],
          hidden_recipes: [hidden],
        }),
      };
    });
    mountFetch({
      ranking: fakeRanking({
        version: 5,
        hidden_combos: [hiddenCombo],
        hidden_recipes: [hidden],
        available_candidates: [bsbCard()],
      }),
      unhideComboHandler,
    });
    renderRank();
    expect(await screen.findByTestId("hidden-combo")).toHaveTextContent(
      "literal-v1",
    );
    expect(screen.getByTestId("hidden-recipe")).toHaveTextContent(RECIPE_ID);
    await userEvent.click(screen.getByTestId("hidden-combo__unhide"));
    await waitFor(() => expect(unhideComboHandler).toHaveBeenCalledOnce());
  });
});
