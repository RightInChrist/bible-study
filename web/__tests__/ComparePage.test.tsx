import { describe, it, expect, beforeEach, vi } from "vitest";
import { Route, Routes } from "react-router-dom";
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type {
  SentenceReading,
  SentenceReadingsResponse,
} from "../src/api/types";
import { ComparePage } from "../src/routes/ComparePage";
import { renderWithProviders } from "./test-utils";

const SENTENCE_ID = "mat-5-3";

function reading(overrides: Partial<SentenceReading> = {}): SentenceReading {
  const id = overrides.id ?? "r1";
  const listener =
    overrides.recipe?.listener !== undefined
      ? overrides.recipe.listener
      : "a Galilean villager";
  const model = overrides.recipe?.model ?? "model-a";
  const name = overrides.recipe?.name ?? "recipe-a";
  const recipeId = overrides.recipe?.id ?? name;
  return {
    id,
    english: "Blessed are the poor in spirit.",
    heard_as: "heard as " + id,
    grounds: "grounds " + id,
    unsure: "unsure " + id,
    flags: [],
    generated_at: "2026-12-17T10:20:30Z",
    model_ran: model,
    recipe: {
      id: recipeId,
      name,
      harness: "opencode",
      model,
      effort: "high",
      listener,
      prompt_id: "first-century-listener-v1",
    },
    legacy_candidate_id: null,
    legacy_candidate_present: false,
    hidden: false,
    match_state: "matched",
    ...overrides,
  };
}

function baseResponse(
  readings: SentenceReading[],
): SentenceReadingsResponse {
  const recipesMap = new Map<string, string>();
  for (const r of readings) {
    recipesMap.set(r.recipe.id, r.recipe.name);
  }
  const recipes = Array.from(recipesMap.entries())
    .map(([id, name]) => ({ id, name }))
    .sort((a, b) => a.name.localeCompare(b.name));
  const models = Array.from(new Set(readings.map((r) => r.recipe.model))).sort();
  const listeners = Array.from(
    new Set(readings.map((r) => r.recipe.listener ?? "")),
  ).sort();
  return {
    sentence_id: SENTENCE_ID,
    verse_label: "5:3",
    text_sblgnt: "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
    readings,
    recipes,
    models,
    listeners,
  };
}

function fixtureResponse(): SentenceReadingsResponse {
  return baseResponse([
    reading({ id: "r1" }),
    reading({
      id: "r2",
      english: "Blessed are the poor in spirit, truly joyful.",
      recipe: {
        id: "recipe-b",
        name: "recipe-b",
        harness: "opencode",
        model: "model-a",
        effort: "high",
        listener: "a Pharisee",
        prompt_id: "first-century-listener-v1",
      },
    }),
    reading({
      id: "r3",
      english: "Happy are the poor in spirit.",
      recipe: {
        id: "recipe-c",
        name: "recipe-c",
        harness: "opencode",
        model: "model-b",
        effort: "high",
        listener: "a Galilean villager",
        prompt_id: "first-century-listener-v1",
      },
    }),
    reading({
      id: "r4",
      recipe: {
        id: "recipe-d",
        name: "recipe-d",
        harness: "claude",
        model: "model-b",
        effort: "medium",
        listener: null,
        prompt_id: "literal-v1",
      },
      heard_as: null,
      grounds: null,
      unsure: null,
    }),
  ]);
}

function mockFetch(body: SentenceReadingsResponse | { status: number; body: unknown }): void {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === "string" ? input : input.toString();
    if (url.includes(`/api/v1/sentences/${SENTENCE_ID}/readings`)) {
      if ("status" in body) {
        return new Response(JSON.stringify(body.body), {
          status: body.status,
          headers: { "content-type": "application/json" },
        });
      }
      return new Response(JSON.stringify(body), {
        status: 200,
        headers: { "content-type": "application/json" },
      });
    }
    return new Response(JSON.stringify({ code: "not_found", message: "nope", details: null }), {
      status: 404,
      headers: { "content-type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fetchMock);
}

function renderCompare(): void {
  renderWithProviders(
    <Routes>
      <Route path="/sentence/:id/compare" element={<ComparePage />} />
      <Route path="/sentence/:id/rank" element={<div data-testid="rank-route">rank</div>} />
    </Routes>,
    { initialEntries: [`/sentence/${SENTENCE_ID}/compare`] },
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("ComparePage", () => {
  it("puts one column per listener, a no listener column, and one row per model", async () => {
    mockFetch(fixtureResponse());
    renderCompare();
    const grid = await screen.findByTestId("compare-grid");

    expect(screen.getByTestId("compare-greek")).toHaveTextContent(
      "Μακάριοι οἱ πτωχοὶ τῷ πνεύματι.",
    );
    expect(
      within(grid).getByRole("columnheader", {
        name: "Imagined listener: a Galilean villager",
      }),
    ).toBeInTheDocument();
    expect(
      within(grid).getByRole("columnheader", {
        name: "Imagined listener: a Pharisee",
      }),
    ).toBeInTheDocument();
    expect(
      within(grid).getByRole("columnheader", { name: "no listener" }),
    ).toBeInTheDocument();
    expect(
      within(grid).getByRole("rowheader", { name: "model-a" }),
    ).toBeInTheDocument();
    expect(
      within(grid).getByRole("rowheader", { name: "model-b" }),
    ).toBeInTheDocument();

    expect(
      within(
        screen.getByTestId("compare-cell:model-a:a Galilean villager"),
      ).getByTestId("compare-reading-r1"),
    ).toBeInTheDocument();
    expect(
      within(
        screen.getByTestId("compare-cell:model-a:a Pharisee"),
      ).getByTestId("compare-reading-r2"),
    ).toBeInTheDocument();
    expect(
      within(
        screen.getByTestId("compare-cell:model-b:a Galilean villager"),
      ).getByTestId("compare-reading-r3"),
    ).toBeInTheDocument();
    expect(
      within(screen.getByTestId("compare-cell:model-b:")).getByTestId(
        "compare-reading-r4",
      ),
    ).toBeInTheDocument();
    expect(screen.getByTestId("compare-reading-r1")).toHaveTextContent("heard as r1");
  });

  it("filters hide and show cells without refetching", async () => {
    mockFetch(fixtureResponse());
    const user = userEvent.setup();
    renderCompare();
    await screen.findByTestId("compare-grid");
    const fetchMock = vi.mocked(fetch);
    const callsAfterLoad = fetchMock.mock.calls.length;

    await user.click(screen.getByRole("checkbox", { name: "a Pharisee" }));
    expect(screen.queryByTestId("compare-reading-r2")).toBeNull();
    expect(screen.getByTestId("compare-reading-r1")).toBeInTheDocument();
    expect(
      screen.queryByRole("columnheader", { name: "a Pharisee" }),
    ).toBeNull();

    await user.click(screen.getByRole("checkbox", { name: "a Pharisee" }));
    expect(screen.getByTestId("compare-reading-r2")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "model-b" }));
    expect(screen.queryByTestId("compare-reading-r3")).toBeNull();
    expect(screen.queryByTestId("compare-reading-r4")).toBeNull();
    expect(screen.getByTestId("compare-reading-r1")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "model-b" }));
    await user.click(screen.getByRole("checkbox", { name: "recipe-a" }));
    expect(screen.queryByTestId("compare-reading-r1")).toBeNull();
    expect(screen.getByTestId("compare-reading-r2")).toBeInTheDocument();

    await user.click(screen.getByRole("checkbox", { name: "recipe-a" }));
    expect(screen.getByTestId("compare-reading-r1")).toBeInTheDocument();
    expect(fetchMock.mock.calls.length).toBe(callsAfterLoad);
  });

  it("marks exactly the differing words against a chosen base and clears on choosing again", async () => {
    mockFetch(fixtureResponse());
    const user = userEvent.setup();
    renderCompare();
    await screen.findByTestId("compare-grid");
    const r1 = screen.getByTestId("compare-reading-r1");
    const r2 = screen.getByTestId("compare-reading-r2");

    await user.click(within(r1).getByRole("button", { name: /use as base/i }));
    const r2Marks = Array.from(r2.querySelectorAll("mark")).map((m) => m.textContent);
    expect(r2Marks).toEqual(["truly", "joyful."]);
    expect(r1.querySelectorAll("mark")).toHaveLength(0);

    await user.click(within(r1).getByRole("button", { name: /use as base/i }));
    expect(r2.querySelectorAll("mark")).toHaveLength(0);
  });

  it("renders script and img text inert in english, heard_as and grounds", async () => {
    const evil = baseResponse([
      reading({
        id: "evil",
        english: "<script>alert(1)</script> Blessed are the poor.",
        heard_as: "<img src=x onerror=alert(1)>",
        grounds: "<script>evil()</script>",
      }),
    ]);
    mockFetch(evil);
    renderCompare();
    const card = await screen.findByTestId("compare-reading-evil");
    expect(card.querySelector("script")).toBeNull();
    expect(card.querySelector("img")).toBeNull();
    expect(document.querySelector("script")).toBeNull();
    expect(document.querySelector("img")).toBeNull();
    expect(card).toHaveTextContent("<script>alert(1)</script> Blessed are the poor.");
    expect(card).toHaveTextContent("<img src=x onerror=alert(1)>");
    expect(card).toHaveTextContent("<script>evil()</script>");
  });

  it("links rank this to the Rank page and omits it for hidden and legacy-shadowed readings", async () => {
    mockFetch(
      baseResponse([
        reading({ id: "normal" }),
        reading({ id: "hidden", hidden: true, recipe: {
          id: "hidden-recipe",
          name: "hidden-recipe",
          harness: "opencode",
          model: "model-a",
          effort: "high",
          listener: "a Galilean villager",
          prompt_id: "p",
        } }),
        reading({ id: "legacy", legacy_candidate_id: 777, legacy_candidate_present: true, recipe: {
          id: "legacy-recipe",
          name: "legacy-recipe",
          harness: "opencode",
          model: "model-a",
          effort: "high",
          listener: "a Galilean villager",
          prompt_id: "p",
        } }),
      ]),
    );
    renderCompare();
    const normal = await screen.findByTestId("compare-reading-normal");
    const normalLink = within(normal).getByRole("link", { name: /rank this/i });
    expect(normalLink).toHaveAttribute("href", `/sentence/${SENTENCE_ID}/rank`);
    expect(within(normal).queryByText(/hidden on Rank/i)).toBeNull();
    expect(within(normal).queryByText(/also a candidate/i)).toBeNull();

    const hidden = screen.getByTestId("compare-reading-hidden");
    expect(within(hidden).queryByRole("link", { name: /rank this/i })).toBeNull();
    expect(within(hidden).getByText(/hidden on Rank/i)).toBeInTheDocument();

    const legacy = screen.getByTestId("compare-reading-legacy");
    expect(within(legacy).queryByRole("link", { name: /rank this/i })).toBeNull();
    expect(within(legacy).getByText(/also a candidate/i)).toBeInTheDocument();
  });

  it("labels listener readings as imagined listener but not no-listener readings", async () => {
    mockFetch(fixtureResponse());
    renderCompare();
    const grid = await screen.findByTestId("compare-grid");
    const listenerCard = screen.getByTestId("compare-reading-r1");
    expect(listenerCard).toHaveTextContent(
      "Imagined listener: a Galilean villager",
    );
    expect(within(listenerCard).getByText("Heard as")).toBeInTheDocument();
    expect(listenerCard).toHaveTextContent("heard as r1");
    expect(
      within(grid).getByRole("columnheader", {
        name: "Imagined listener: a Galilean villager",
      }),
    ).toBeInTheDocument();

    const noListenerCard = screen.getByTestId("compare-reading-r4");
    expect(noListenerCard).not.toHaveTextContent(/Imagined listener/i);
    expect(
      within(grid).getByRole("columnheader", { name: "no listener" }),
    ).toBeInTheDocument();
  });

  it("shows harness and model+effort on cards and distinguishes same-named recipes in the filter", async () => {
    mockFetch(
      baseResponse([
        reading({
          id: "same-a",
          recipe: {
            id: "same-recipe-a",
            name: "same-name",
            harness: "opencode",
            model: "model-a",
            effort: "high",
            listener: "a Galilean villager",
            prompt_id: "p",
          },
        }),
        reading({
          id: "same-b",
          recipe: {
            id: "same-recipe-b",
            name: "same-name",
            harness: "claude",
            model: "model-a",
            effort: "medium",
            listener: "a Galilean villager",
            prompt_id: "p",
          },
        }),
      ]),
    );
    renderCompare();
    const cardA = await screen.findByTestId("compare-reading-same-a");
    const cardB = screen.getByTestId("compare-reading-same-b");
    expect(within(cardA).getByText("opencode · model-a+high")).toBeInTheDocument();
    expect(within(cardB).getByText("claude · model-a+medium")).toBeInTheDocument();

    const checkboxA = screen.getByRole("checkbox", {
      name: /same-name.*opencode.*model-a\+high/,
    });
    const checkboxB = screen.getByRole("checkbox", {
      name: /same-name.*claude.*model-a\+medium/,
    });
    expect(checkboxA).not.toBe(checkboxB);
    expect(checkboxA).toHaveAccessibleName(/same-name.*opencode.*model-a\+high/);
    expect(checkboxB).toHaveAccessibleName(/same-name.*claude.*model-a\+medium/);
  });

  it("does not mark or withhold rank this when the legacy candidate row is gone", async () => {
    mockFetch(
      baseResponse([
        reading({
          id: "legacy-gone",
          legacy_candidate_id: 777,
          legacy_candidate_present: false,
          recipe: {
            id: "legacy-gone-recipe",
            name: "legacy-gone-recipe",
            harness: "opencode",
            model: "model-a",
            effort: "high",
            listener: "a Galilean villager",
            prompt_id: "p",
          },
        }),
      ]),
    );
    renderCompare();
    const card = await screen.findByTestId("compare-reading-legacy-gone");
    expect(within(card).getByRole("link", { name: /rank this/i })).toHaveAttribute(
      "href",
      `/sentence/${SENTENCE_ID}/rank`,
    );
    expect(within(card).queryByText(/also a candidate/i)).toBeNull();
  });

  it("says marked words are not in the base reading when a base is chosen", async () => {
    mockFetch(fixtureResponse());
    const user = userEvent.setup();
    renderCompare();
    await screen.findByTestId("compare-grid");
    expect(
      screen.queryByText("Marked words are not in the base reading."),
    ).toBeNull();

    const r1 = screen.getByTestId("compare-reading-r1");
    const baseButton = within(r1).getByRole("button", { name: /use as base/i });
    await user.click(baseButton);
    expect(
      within(r1).getByText("Marked words are not in the base reading."),
    ).toBeInTheDocument();

    await user.click(baseButton);
    expect(
      screen.queryByText("Marked words are not in the base reading."),
    ).toBeNull();
  });

  it("shows an empty state when the sentence has no readings", async () => {
    mockFetch(baseResponse([]));
    renderCompare();
    expect(await screen.findByTestId("compare-empty")).toHaveTextContent(
      /no readings/i,
    );
    expect(screen.queryByTestId("compare-grid")).toBeNull();
  });

  it("shows the 404 error state for an unknown sentence", async () => {
    mockFetch({
      status: 404,
      body: {
        code: "sentence_not_found",
        message: "sentence 'mat-5-3' is not in the current fixture set",
        details: null,
      },
    });
    renderCompare();
    expect(await screen.findByRole("alert")).toHaveTextContent(/not in the current fixture set/i);
  });
});
