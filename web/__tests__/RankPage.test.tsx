/**
 * RankPage tests.
 *
 * Loads the rank page with mocked endpoints and exercises the draft /
 * save / unranked / hide / keyboard behaviour.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from "vitest";
import { Route, Routes } from "react-router-dom";
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type {
  AvailableCandidate,
  CandidateResponse,
  HideComboRequest,
  RankingEntry,
  RankingResponse,
  RankingWriteRequest,
  SentenceListResponse,
  SentenceParallelResponse,
} from "../src/api/types";
import { RankPage } from "../src/routes/RankPage";
import { renderWithProviders } from "./test-utils";

const SBLGNT_TEXT = "Greek text";
const BSB_TEXT =
  "Blessed are the poor in spirit, for theirs is the kingdom of heaven.";
const BLB_TEXT = "Blessed are the poor in the spirit …";
const CLAUDE_TEXT = "The poor in spirit are happy …";

function fakeParallel(sentenceId = "mat-5-3"): SentenceParallelResponse {
  const match = /^mat-(\d+)-(\d+)$/.exec(sentenceId);
  const chapter = match ? Number.parseInt(match[1] ?? "5", 10) : 5;
  const verse = match ? Number.parseInt(match[2] ?? "3", 10) : 3;
  return {
    sentence_id: sentenceId,
    chapter,
    ordinal_in_chapter: verse,
    start_chapter: chapter,
    start_verse: verse,
    end_chapter: chapter,
    end_verse: verse,
    starts_at_verse_boundary: true,
    ends_at_verse_boundary: true,
    word_count: 12,
    text_sblgnt: "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι …",
    byzantine: [
      { chapter, verse, text: "Μακαριοι οι πτωχοι τω πνευματι …" },
    ],
    english: [],
    bib_interlinear: [],
    is_red_letter: true,
  };
}

function claudeCard(
  candidateId: number,
  text: string,
  overrides: Partial<CandidateResponse> = {},
): AvailableCandidate {
  return {
    kind: "claude",
    candidate: {
      candidate_id: candidateId,
      sentence_id: "mat-5-3",
      style_prompt_version: "literal-v1",
      source_set_id: "BOTH_GREEK",
      model: "claude-opus-4-7+xhigh",
      generated_at: "2026-05-05T00:00:00Z",
      candidate_text: text,
      source_snapshot_hash: "h",
      hidden_bool: false,
      sources_seen: ["SBLGNT", "Byzantine"],
      ...overrides,
    },
  };
}

function defaultCandidates(sentenceId = "mat-5-3"): AvailableCandidate[] {
  return [
    {
      kind: "translation",
      name: "SBLGNT",
      verse_range: "5:3",
      text: SBLGNT_TEXT,
    },
    {
      kind: "translation",
      name: "BSB",
      verse_range: "5:3",
      text: BSB_TEXT,
    },
    {
      kind: "translation",
      name: "BLB",
      verse_range: "5:3",
      text: BLB_TEXT,
    },
    claudeCard(42, CLAUDE_TEXT, { sentence_id: sentenceId }),
  ];
}

function fakeRanking(
  sentenceId = "mat-5-3",
  overrides: Partial<RankingResponse> = {},
): RankingResponse {
  return {
    sentence_id: sentenceId,
    version: 0,
    notes: null,
    entries: [],
    available_candidates: defaultCandidates(sentenceId),
    hidden_combos: [],
    ...overrides,
  };
}

function fakeChapterList(): SentenceListResponse {
  return {
    chapter: 5,
    sentences: [
      {
        sentence_id: "mat-5-2",
        chapter: 5,
        ordinal_in_chapter: 2,
        start_verse: 2,
        end_verse: 2,
        starts_at_verse_boundary: true,
        ends_at_verse_boundary: true,
        text_preview: "καὶ ἀνοίξας τὸ στόμα …",
        word_count: 5,
        is_red_letter: false,
      },
      {
        sentence_id: "mat-5-3",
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
      {
        sentence_id: "mat-5-4",
        chapter: 5,
        ordinal_in_chapter: 4,
        start_verse: 4,
        end_verse: 4,
        starts_at_verse_boundary: true,
        ends_at_verse_boundary: true,
        text_preview: "Μακάριοι οἱ πενθοῦντες …",
        word_count: 6,
        is_red_letter: true,
      },
    ],
  };
}

type HandlerResult = { status: number; json: unknown };
type PutHandler = (
  sentenceId: string,
  body: RankingWriteRequest,
  headers: Headers,
) => HandlerResult | Promise<HandlerResult>;
type HideHandler = (
  sentenceId: string,
  body: HideComboRequest,
  headers: Headers,
) => HandlerResult;

interface MockOpts {
  rankings?: Record<string, Partial<RankingResponse>>;
  ranking?: Partial<RankingResponse>;
  putHandler?: PutHandler;
  hideHandler?: HideHandler;
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function sentenceIdFrom(url: string, suffix: string): string | null {
  const match = new RegExp(`/sentences/([^/]+)/${suffix}$`).exec(url);
  return match && match[1] ? decodeURIComponent(match[1]) : null;
}

function mountFetch(opts: MockOpts = {}): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(
    async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/parallel")) {
        const id = sentenceIdFrom(url, "parallel") ?? "mat-5-3";
        return jsonResponse(fakeParallel(id));
      }
      if (sentenceIdFrom(url, "ranking") !== null && method === "GET") {
        const id = sentenceIdFrom(url, "ranking") ?? "mat-5-3";
        const overrides = opts.rankings?.[id] ?? opts.ranking ?? {};
        return jsonResponse(fakeRanking(id, overrides));
      }
      if (sentenceIdFrom(url, "ranking") !== null && method === "PUT") {
        if (!opts.putHandler) return new Response("{}", { status: 404 });
        const id = sentenceIdFrom(url, "ranking") ?? "mat-5-3";
        const headers = new Headers(init?.headers);
        const body = init?.body
          ? (JSON.parse(init.body as string) as RankingWriteRequest)
          : { entries: [], notes: null };
        const result = await opts.putHandler(id, body, headers);
        return jsonResponse(result.json, result.status);
      }
      if (sentenceIdFrom(url, "hidden-combos") !== null && method === "POST") {
        if (!opts.hideHandler) return new Response("{}", { status: 404 });
        const id = sentenceIdFrom(url, "hidden-combos") ?? "mat-5-3";
        const headers = new Headers(init?.headers);
        const body = init?.body
          ? (JSON.parse(init.body as string) as HideComboRequest)
          : { style_prompt_version: "", source_set_id: "", model: "" };
        const result = opts.hideHandler(id, body, headers);
        return jsonResponse(result.json, result.status);
      }
      if (url.includes("/sentences?chapter=")) {
        return jsonResponse(fakeChapterList());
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
    },
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function renderRank(initialEntry = "/sentence/mat-5-3/rank") {
  return renderWithProviders(
    <Routes>
      <Route path="/sentence/:id/rank" element={<RankPage />} />
    </Routes>,
    { initialEntries: [initialEntry] },
  );
}

function getPutCalls(
  fetchMock: ReturnType<typeof mountFetch>,
): Array<[RequestInfo | URL, RequestInit]> {
  return fetchMock.mock.calls.filter(([, init]) => {
    const req = init as RequestInit | undefined;
    return (req?.method ?? "GET").toUpperCase() === "PUT";
  }) as Array<[RequestInfo | URL, RequestInit]>;
}

function rankedCardTexts(): string[] {
  return screen.queryAllByTestId("rank-card").map((card) => {
    const text = card.querySelector(".rank-card__text");
    return text?.textContent ?? "";
  });
}

async function addUnranked(text: string): Promise<void> {
  const card = (await screen.findAllByTestId("unranked-card")).find((el) =>
    (el.textContent ?? "").includes(text),
  );
  if (!card) throw new Error(`No unranked card containing: ${text}`);
  await userEvent.click(within(card).getByTestId("unranked-card__add"));
}

function echoPut(
  id: string,
  body: RankingWriteRequest,
  headers: Headers,
  extra: Partial<RankingResponse> = {},
): HandlerResult {
  return {
    status: 200,
    json: fakeRanking(id, {
      version: Number.parseInt(headers.get("If-Match") ?? "0", 10) + 1,
      notes: body.notes,
      entries: body.entries,
      ...extra,
    }),
  };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("RankPage", () => {
  it("renders reference strip + rank list + notes + save bar with unranked cards", async () => {
    mountFetch();
    renderRank();
    expect(await screen.findByTestId("rank-reference")).toBeInTheDocument();
    expect(await screen.findByTestId("rank-list")).toBeInTheDocument();
    expect(await screen.findByTestId("rank-notes")).toBeInTheDocument();
    expect(await screen.findByTestId("rank-savebar")).toBeInTheDocument();
    // Unranked sentence starts with an empty ranked list and all four
    // available candidates in Unranked.
    expect(screen.queryAllByTestId("rank-card")).toHaveLength(0);
    expect(screen.getByTestId("unranked-list")).toHaveTextContent("Unranked (4)");
    expect(screen.getAllByTestId("unranked-card")).toHaveLength(4);
  });

  it("sends If-Match header on save", async () => {
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("rank-list");
    await addUnranked(BSB_TEXT);
    const saveBtn = await screen.findByTestId("rank-savebar__save");
    await userEvent.click(saveBtn);
    await waitFor(() => {
      expect(putHandler).toHaveBeenCalled();
    });
    const putCall = getPutCalls(fetchMock)[0];
    expect(putCall).toBeDefined();
    const [, init] = putCall;
    const headers = new Headers(init.headers);
    expect(headers.get("If-Match")).toBe("0");
  });

  it("opens the conflict modal on a 409 response", async () => {
    const putHandler = () => ({
      status: 409,
      json: {
        code: "stale_version",
        message: "stale",
        details: {
          current_version: 7,
          current_notes: "from another tab",
          current_entries: [
            {
              position: 1,
              rank: 1,
              tied_with_above: false,
              candidate_ref: { kind: "translation", name: "WEB", verse_range: "5:3" },
            },
          ],
        },
      },
    });
    mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("rank-list");
    await addUnranked(BSB_TEXT);
    const saveBtn = await screen.findByTestId("rank-savebar__save");
    await userEvent.click(saveBtn);
    expect(await screen.findByTestId("rank-conflict-modal")).toBeInTheDocument();
    expect(screen.getByTestId("rank-conflict-modal__entries")).toHaveTextContent(/WEB/);
  });
});

describe("RankPage unranked sentence", () => {
  it("loads clean with Save disabled and all candidates in Unranked", async () => {
    mountFetch();
    renderRank();
    expect(await screen.findByTestId("rank-list__empty")).toHaveTextContent(
      "Nothing ranked yet. Add a card from below, best first.",
    );
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "no changes",
    );
    expect(screen.getByTestId("rank-savebar__save")).toBeDisabled();
    expect(screen.getByTestId("unranked-list")).toHaveTextContent(
      /Unranked \(4\)/,
    );
    expect(screen.getByTestId("unranked-list")).toHaveTextContent(
      "Cards here don't count toward your version.",
    );
    const texts = screen
      .getAllByTestId("unranked-card")
      .map((c) => c.querySelector(".rank-card__text")?.textContent);
    expect(texts).toEqual([SBLGNT_TEXT, BSB_TEXT, BLB_TEXT, CLAUDE_TEXT]);
  });

  const navCases: Array<{
    name: string;
    target: string;
    trigger: () => Promise<void> | void;
  }> = [
    {
      name: "→ key",
      target: "mat-5-4",
      trigger: () => {
        fireEvent.keyDown(window, { key: "ArrowRight" });
      },
    },
    {
      name: "n key",
      target: "mat-5-4",
      trigger: () => {
        fireEvent.keyDown(window, { key: "n" });
      },
    },
    {
      name: "← key",
      target: "mat-5-2",
      trigger: () => {
        fireEvent.keyDown(window, { key: "ArrowLeft" });
      },
    },
    {
      name: "p key",
      target: "mat-5-2",
      trigger: () => {
        fireEvent.keyDown(window, { key: "p" });
      },
    },
    {
      name: "Save & next button",
      target: "mat-5-4",
      trigger: async () => {
        await userEvent.click(screen.getByTestId("rank-savebar__save-next"));
      },
    },
    {
      name: "prev button",
      target: "mat-5-2",
      trigger: async () => {
        await userEvent.click(screen.getByTestId("rank-savebar__prev"));
      },
    },
  ];

  it.each(navCases)(
    "$name navigates without sending a PUT when clean",
    async ({ target, trigger }) => {
      const fetchMock = mountFetch();
      renderRank();
      await screen.findByTestId("rank-list");
      await trigger();
      await waitFor(() => {
        expect(screen.getByTestId("rank-reference")).toHaveTextContent(target);
      });
      expect(getPutCalls(fetchMock)).toHaveLength(0);
    },
  );

  it("s when clean does nothing", async () => {
    const fetchMock = mountFetch();
    renderRank();
    await screen.findByTestId("rank-list");
    await act(async () => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "s" }));
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(getPutCalls(fetchMock)).toHaveLength(0);
    expect(screen.getByTestId("rank-reference")).toHaveTextContent("mat-5-3");
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "no changes",
    );
  });
});

describe("RankPage unranked list and saves", () => {
  it("adds two cards and saves exactly those two in order with If-Match 0", async () => {
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("unranked-list");
    await addUnranked(BSB_TEXT);
    await addUnranked(BLB_TEXT);
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    const [input, init] = getPutCalls(fetchMock)[0];
    expect(input.toString()).toContain("/sentences/mat-5-3/ranking");
    const headers = new Headers(init.headers);
    expect(headers.get("If-Match")).toBe("0");
    const body = JSON.parse(init.body as string) as RankingWriteRequest;
    expect(body.entries.map((e) => e.candidate_ref)).toEqual([
      { kind: "translation", name: "BSB", verse_range: "5:3" },
      { kind: "translation", name: "BLB", verse_range: "5:3" },
    ]);
    expect(body.entries.map((e) => e.position)).toEqual([1, 2]);
    expect(body.entries.map((e) => e.rank)).toEqual([1, 2]);
  });

  it("shows a candidate not in the saved entries in Unranked and saves it when added", async () => {
    const savedEntry: RankingEntry = {
      position: 1,
      rank: 1,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
    };
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({
      rankings: { "mat-5-3": { version: 5, entries: [savedEntry] } },
      putHandler,
    });
    renderRank();
    await screen.findByTestId("unranked-list");
    expect(rankedCardTexts()).toEqual([BSB_TEXT]);
    const unrankedTexts = screen
      .getAllByTestId("unranked-card")
      .map((c) => c.querySelector(".rank-card__text")?.textContent);
    expect(unrankedTexts).toContain(BLB_TEXT);
    await addUnranked(BLB_TEXT);
    expect(rankedCardTexts()).toEqual([BSB_TEXT, BLB_TEXT]);
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    const [input, init] = getPutCalls(fetchMock)[0];
    expect(input.toString()).toContain("/sentences/mat-5-3/ranking");
    expect(new Headers(init.headers).get("If-Match")).toBe("5");
    const body = JSON.parse(init.body as string) as RankingWriteRequest;
    expect(body.entries.map((e) => e.candidate_ref)).toEqual([
      { kind: "translation", name: "BSB", verse_range: "5:3" },
      { kind: "translation", name: "BLB", verse_range: "5:3" },
    ]);
  });

  it("remove moves a ranked card back to Unranked", async () => {
    const bsbEntry: RankingEntry = {
      position: 1,
      rank: 1,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
    };
    const blbEntry: RankingEntry = {
      position: 2,
      rank: 2,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BLB", verse_range: "5:3" },
    };
    mountFetch({
      rankings: { "mat-5-3": { version: 2, entries: [bsbEntry, blbEntry] } },
    });
    renderRank();
    await screen.findByTestId("unranked-list");
    expect(rankedCardTexts()).toEqual([BSB_TEXT, BLB_TEXT]);
    await userEvent.click(screen.getAllByTestId("rank-card__unrank")[0]);
    expect(rankedCardTexts()).toEqual([BLB_TEXT]);
    expect(screen.getByTestId("unranked-list")).toHaveTextContent(
      /Unranked \(3\)/,
    );
    const unrankedTexts = screen
      .getAllByTestId("unranked-card")
      .map((c) => c.querySelector(".rank-card__text")?.textContent);
    expect(unrankedTexts).toContain(BSB_TEXT);
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "unsaved changes",
    );
  });

  it("warm cache 5-3 → 5-4 → 5-3 shows 5-3's own draft and saves to mat-5-3 with version 3", async () => {
    const bsbEntry: RankingEntry = {
      position: 1,
      rank: 1,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
    };
    const blbEntry: RankingEntry = {
      position: 1,
      rank: 1,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BLB", verse_range: "5:3" },
    };
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({
      rankings: {
        "mat-5-3": { version: 3, entries: [bsbEntry] },
        "mat-5-4": { version: 4, entries: [blbEntry] },
      },
      putHandler,
    });
    renderRank();
    await screen.findByTestId("unranked-list");
    await waitFor(() => expect(rankedCardTexts()).toEqual([BSB_TEXT]));

    fireEvent.keyDown(window, { key: "n" });
    await waitFor(() => {
      expect(screen.getByTestId("rank-reference")).toHaveTextContent("mat-5-4");
      expect(rankedCardTexts()).toEqual([BLB_TEXT]);
    });

    fireEvent.keyDown(window, { key: "p" });
    await waitFor(() => {
      expect(screen.getByTestId("rank-reference")).toHaveTextContent("mat-5-3");
    });
    expect(rankedCardTexts()).toEqual([BSB_TEXT]);

    const notes = screen.getByTestId("rank-notes__textarea");
    await userEvent.click(notes);
    await userEvent.type(notes, "my note");
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => {
      expect(
        getPutCalls(fetchMock).filter(([input]) =>
          input.toString().includes("/sentences/mat-5-3/ranking"),
        ),
      ).toHaveLength(1);
    });
    const to53 = getPutCalls(fetchMock).filter(([input]) =>
      input.toString().includes("/sentences/mat-5-3/ranking"),
    );
    const [, init] = to53[0];
    expect(new Headers(init.headers).get("If-Match")).toBe("3");
    const body = JSON.parse(init.body as string) as RankingWriteRequest;
    expect(body.entries.map((e) => e.candidate_ref)).toEqual([
      { kind: "translation", name: "BSB", verse_range: "5:3" },
    ]);
    expect(putHandler).toHaveBeenCalled();
  });

  it("edit and save 5-3, leave, come back: the saved order shows", async () => {
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({
      rankings: {
        "mat-5-3": { version: 0, entries: [] },
        "mat-5-4": { version: 0, entries: [] },
      },
      putHandler,
    });
    renderRank();
    await screen.findByTestId("unranked-list");
    await addUnranked(BSB_TEXT);
    await addUnranked(BLB_TEXT);
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    await waitFor(() =>
      expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
        /^saved /,
      ),
    );

    fireEvent.keyDown(window, { key: "n" });
    await waitFor(() => {
      expect(screen.getByTestId("rank-reference")).toHaveTextContent("mat-5-4");
    });
    fireEvent.keyDown(window, { key: "p" });
    await waitFor(() => {
      expect(screen.getByTestId("rank-reference")).toHaveTextContent("mat-5-3");
    });
    expect(rankedCardTexts()).toEqual([BSB_TEXT, BLB_TEXT]);
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "no changes",
    );
    expect(getPutCalls(fetchMock)).toHaveLength(1);
  });

  it("a notes-only edit on an unranked sentence PUTs entries: []", async () => {
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("unranked-list");
    const notes = screen.getByTestId("rank-notes__textarea");
    await userEvent.click(notes);
    await userEvent.type(notes, "just a note");
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "unsaved changes",
    );
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    const [, init] = getPutCalls(fetchMock)[0];
    const body = JSON.parse(init.body as string) as RankingWriteRequest;
    expect(body.entries).toEqual([]);
    expect(body.notes).toBe("just a note");
  });
});

describe("RankPage keyboard and hide", () => {
  it("two s keydowns in one tick send one PUT", async () => {
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("unranked-list");
    await addUnranked(BSB_TEXT);
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "s" }));
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "s" }));
    });
    await waitFor(() => expect(putHandler).toHaveBeenCalledTimes(1));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(getPutCalls(fetchMock)).toHaveLength(1);
  });

  it("Enter on the Save button does not lift a card and Ctrl+S sends nothing", async () => {
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers),
    );
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("unranked-list");
    await addUnranked(BSB_TEXT);

    await act(async () => {
      window.dispatchEvent(
        new KeyboardEvent("keydown", { key: "s", ctrlKey: true }),
      );
    });
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(getPutCalls(fetchMock)).toHaveLength(0);
    expect(putHandler).not.toHaveBeenCalled();

    const saveBtn = screen.getByTestId("rank-savebar__save");
    saveBtn.focus();
    expect(saveBtn).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(screen.queryByText(/Card lifted/)).not.toBeInTheDocument();
    await waitFor(() => expect(putHandler).toHaveBeenCalledTimes(1));
  });

  it("empty ranked list: j, k, t, h, Space do not throw", async () => {
    mountFetch();
    renderRank();
    await screen.findByTestId("rank-list__empty");
    act(() => {
      for (const key of ["j", "k", "ArrowUp", "ArrowDown", "t", "h", " "]) {
        window.dispatchEvent(new KeyboardEvent("keydown", { key }));
      }
    });
    expect(screen.getByTestId("rank-list__empty")).toBeInTheDocument();
    expect(screen.queryByText(/Card lifted/)).not.toBeInTheDocument();
    expect(screen.queryAllByTestId("rank-card")).toHaveLength(0);
  });

  it("shows an unranked Claude card's English and notes, and can hide it from there", async () => {
    const card = claudeCard(
      103,
      JSON.stringify({ english: "Plain English.", audience: "the crowd" }),
    );
    const hideHandler = vi.fn((id: string) => ({
      status: 200,
      json: fakeRanking(id, {
        version: 1,
        available_candidates: [],
        hidden_combos: [
          {
            sentence_id: id,
            style_prompt_version: "literal-v1",
            source_set_id: "BOTH_GREEK",
            model: "claude-opus-4-7+xhigh",
            hidden_at: "2026-05-05T00:00:00Z",
            version: 1,
          },
        ],
      }),
    }));
    mountFetch({
      rankings: { "mat-5-3": { available_candidates: [card] } },
      hideHandler,
    });
    renderRank();
    const unranked = await screen.findByTestId("unranked-card");
    expect(unranked).toHaveTextContent("Plain English.");
    expect(unranked.textContent).not.toContain("{");
    const summary = within(unranked).getByText("Notes");
    await userEvent.click(summary);
    expect(summary.closest("details")).toHaveAttribute("open");
    expect(unranked).toHaveTextContent("the crowd");

    await userEvent.click(within(unranked).getByTestId("unranked-card__hide"));
    await waitFor(() =>
      expect(screen.queryByTestId("unranked-card")).not.toBeInTheDocument(),
    );
    expect(hideHandler).toHaveBeenCalledOnce();
  });

  it("keeps an edit made while a PUT is pending and sends the newer order next", async () => {
    let sentBody: RankingWriteRequest = { entries: [], notes: null };
    let resolveFirst: (result: HandlerResult) => void = () => undefined;
    const firstPending = new Promise<HandlerResult>((resolve) => {
      resolveFirst = resolve;
    });
    let callCount = 0;
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) => {
        callCount += 1;
        if (callCount === 1) {
          sentBody = body;
          return firstPending;
        }
        return echoPut(id, body, headers);
      },
    );
    const fetchMock = mountFetch({ putHandler });
    renderRank();
    await screen.findByTestId("unranked-list");
    await addUnranked(BSB_TEXT);
    await addUnranked(BLB_TEXT);
    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    expect(rankedCardTexts()).toEqual([BSB_TEXT, BLB_TEXT]);

    fireEvent.keyDown(window, { key: " " });
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(rankedCardTexts()).toEqual([BLB_TEXT, BSB_TEXT]);

    await act(async () => {
      resolveFirst(
        echoPut("mat-5-3", sentBody, new Headers({ "If-Match": "0" })),
      );
    });
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(rankedCardTexts()).toEqual([BLB_TEXT, BSB_TEXT]);
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "unsaved changes",
    );

    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledTimes(2));
    const [, init] = getPutCalls(fetchMock)[1];
    expect(new Headers(init.headers).get("If-Match")).toBe("1");
    const body = JSON.parse(init.body as string) as RankingWriteRequest;
    expect(body.entries.map((e) => e.candidate_ref)).toEqual([
      { kind: "translation", name: "BLB", verse_range: "5:3" },
      { kind: "translation", name: "BSB", verse_range: "5:3" },
    ]);
  });

  it("stays on the page when → was pressed and the draft changed while the PUT was pending", async () => {
    const bsbEntry: RankingEntry = {
      position: 1,
      rank: 1,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
    };
    let sentBody: RankingWriteRequest = { entries: [], notes: null };
    let resolveFirst: (result: HandlerResult) => void = () => undefined;
    const firstPending = new Promise<HandlerResult>((resolve) => {
      resolveFirst = resolve;
    });
    let callCount = 0;
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) => {
        callCount += 1;
        if (callCount === 1) {
          sentBody = body;
          return firstPending;
        }
        return echoPut(id, body, headers);
      },
    );
    mountFetch({
      rankings: { "mat-5-3": { version: 0, entries: [bsbEntry] } },
      putHandler,
    });
    renderRank();
    await screen.findByTestId("unranked-list");
    expect(rankedCardTexts()).toEqual([BSB_TEXT]);
    await addUnranked(BLB_TEXT);

    fireEvent.keyDown(window, { key: "ArrowRight" });
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());

    const notes = screen.getByTestId("rank-notes__textarea");
    await userEvent.click(notes);
    await userEvent.type(notes, "typed while saving");

    await act(async () => {
      resolveFirst(
        echoPut("mat-5-3", sentBody, new Headers({ "If-Match": "0" })),
      );
    });
    await new Promise((resolve) => setTimeout(resolve, 20));

    expect(screen.getByTestId("rank-reference")).toHaveTextContent("mat-5-3");
    expect(rankedCardTexts()).toEqual([BSB_TEXT, BLB_TEXT]);
    expect(notes).toHaveValue("typed while saving");
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "unsaved changes",
    );
  });

  it("hiding one of two candidates of the same combination drops both and keeps other unsaved edits", async () => {
    const bsbCard: AvailableCandidate = {
      kind: "translation",
      name: "BSB",
      verse_range: "5:3",
      text: BSB_TEXT,
    };
    const sblgntCard: AvailableCandidate = {
      kind: "translation",
      name: "SBLGNT",
      verse_range: "5:3",
      text: SBLGNT_TEXT,
    };
    const c1 = claudeCard(101, "Candidate one");
    const c2 = claudeCard(102, "Candidate two");
    const available = [sblgntCard, bsbCard, c1, c2];
    const bsbEntry: RankingEntry = {
      position: 1,
      rank: 1,
      tied_with_above: false,
      candidate_ref: { kind: "translation", name: "BSB", verse_range: "5:3" },
    };
    const c1Entry: RankingEntry = {
      position: 2,
      rank: 2,
      tied_with_above: false,
      candidate_ref: { kind: "claude", candidate_id: 101 },
    };
    const c2Entry: RankingEntry = {
      position: 3,
      rank: 3,
      tied_with_above: false,
      candidate_ref: { kind: "claude", candidate_id: 102 },
    };
    const hiddenCombo = {
      sentence_id: "mat-5-3",
      style_prompt_version: "literal-v1",
      source_set_id: "BOTH_GREEK",
      model: "claude-opus-4-7+xhigh",
      hidden_at: "2026-05-05T00:00:00Z",
      version: 3,
    };
    const savedEntries = [bsbEntry, c1Entry, c2Entry];
    const hideHandler = vi.fn(
      (id: string, body: HideComboRequest, headers: Headers) => {
        expect(id).toBe("mat-5-3");
        expect(new Headers(headers).get("If-Match")).toBe("2");
        expect(body).toEqual({
          style_prompt_version: "literal-v1",
          source_set_id: "BOTH_GREEK",
          model: "claude-opus-4-7+xhigh",
        });
        return {
          status: 200,
          json: fakeRanking(id, {
            version: 3,
            notes: "saved note",
            entries: savedEntries,
            available_candidates: available,
            hidden_combos: [hiddenCombo],
          }),
        };
      },
    );
    const putHandler = vi.fn(
      (id: string, body: RankingWriteRequest, headers: Headers) =>
        echoPut(id, body, headers, {
          available_candidates: available,
          hidden_combos: [hiddenCombo],
        }),
    );
    const fetchMock = mountFetch({
      rankings: {
        "mat-5-3": {
          version: 2,
          notes: "saved note",
          entries: savedEntries,
          available_candidates: available,
        },
      },
      hideHandler,
      putHandler,
    });
    renderRank();
    await screen.findByTestId("rank-list");
    const notes = screen.getByTestId("rank-notes__textarea");
    await userEvent.clear(notes);
    await userEvent.type(notes, "my unsaved note");

    const cardOne = screen
      .getAllByTestId("rank-card")
      .find((el) => (el.textContent ?? "").includes("Candidate one"));
    if (!cardOne) throw new Error("Candidate one card not found");
    await userEvent.click(within(cardOne).getByTestId("rank-card__hide"));
    await waitFor(() => expect(hideHandler).toHaveBeenCalledOnce());
    await waitFor(() => expect(rankedCardTexts()).toEqual([BSB_TEXT]));
    expect(screen.queryByText("Candidate one")).not.toBeInTheDocument();
    expect(screen.queryByText("Candidate two")).not.toBeInTheDocument();
    expect(notes).toHaveValue("my unsaved note");
    expect(screen.getByTestId("rank-savebar__status")).toHaveTextContent(
      "unsaved changes",
    );

    await userEvent.click(screen.getByTestId("rank-savebar__save"));
    await waitFor(() => expect(putHandler).toHaveBeenCalledOnce());
    const [, init] = getPutCalls(fetchMock)[0];
    expect(new Headers(init.headers).get("If-Match")).toBe("3");
    const body = JSON.parse(init.body as string) as RankingWriteRequest;
    expect(body.entries.map((e) => e.candidate_ref)).toEqual([
      { kind: "translation", name: "BSB", verse_range: "5:3" },
    ]);
    expect(body.notes).toBe("my unsaved note");
  });
});
