/**
 * Orphan resolution page tests (part 2 new contract; part 3 rewrites the page).
 */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { OrphanResolutionPage } from "../src/routes/OrphanResolutionPage";
import type { OrphanSummary } from "../src/api/types";

function buildSummary(): OrphanSummary {
  return {
    orphan_sentences: [
      {
        sentence_id_old: "mat-1-1",
        reason: "sentence_resegmented",
        aligned_old: ["mat-1-1", "mat-1-2"],
        aligned_new: ["mat-1-1"],
        old_text: "old greek text",
        new_texts: ["new greek text"],
        suggested_target: "mat-1-1",
        alternatives: [],
        dependents: {
          candidates: [
            {
              candidate_id: 42,
              style_prompt_version: "literal-v1",
              source_set_id: "SBLGNT_ONLY",
              model: "claude-opus-4-7+xhigh",
              generated_at: "2026-05-01T00:00:00Z",
              excerpt: "candidate text excerpt here",
            },
          ],
          ranking: {
            status: "partial",
            entry_count: 1,
            has_tie_break: false,
          },
          tie_break_count: 0,
          hidden_combo_count: 0,
          run_item_count: 1,
          snapshot_count: 1,
        },
      },
    ],
    orphan_ranges: [],
    cosmetic_changes: [
      {
        sentence_id: "mat-1-1",
        sentence_id_old: "mat-1-1",
        old_text: "old, text.",
        new_text: "old, text;",
        kind: "cosmetic",
      },
    ],
    overlay_bounds_rewritten: [],
    fingerprint: "fingerprint-1",
    total: 1,
  };
}

function renderPage(summary: OrphanSummary | null) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter
        initialEntries={[
          summary !== null
            ? { pathname: "/admin/orphans", state: { orphanSummary: summary } }
            : "/admin/orphans",
        ]}
      >
        <Routes>
          <Route path="/admin/orphans" element={<OrphanResolutionPage />} />
          <Route
            path="/chapter/1"
            element={<div data-testid="chapter-1">chapter</div>}
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("OrphanResolutionPage", () => {
  it("renders empty state when no summary is in router state", () => {
    renderPage(null);
    expect(screen.getByTestId("orphan-page-empty")).toBeInTheDocument();
  });

  it("renders orphan sentence and cosmetic section with no default choice", () => {
    renderPage(buildSummary());
    expect(screen.getByTestId("orphan-sentences")).toBeInTheDocument();
    expect(screen.getByTestId("disposition-mat-1-1")).toHaveValue("");
    expect(screen.getByTestId("orphan-cosmetic")).toBeInTheDocument();
    expect(screen.getByTestId("orphan-apply")).toBeDisabled();
  });

  it("submits the new contract with fingerprint and dispositions", async () => {
    let captured: Record<string, unknown> = {};
    const fetchMock = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      captured = JSON.parse(String(init?.body ?? "{}"));
      return new Response(
        JSON.stringify({
          backup_path: null,
          fixture_version: "ok",
          files_imported: 7,
          sentences_built: 1,
          words_built: 1,
          byzantine_verses: 1,
          english_verses: 1,
          bib_interlinear_words: 1,
          red_letter_source_ranges: 2,
          style_prompts: 4,
          elapsed_ms: 1,
          cosmetic_changes: [],
          remap_text_changes: [],
          overlay_bounds_rewritten: [],
          range_changes: [],
          remapped: 1,
          deleted: 0,
          red_letter_effective_before: 1,
          red_letter_effective_after: 1,
        }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    renderPage(buildSummary());
    await userEvent.selectOptions(
      screen.getByTestId("disposition-mat-1-1"),
      "remap",
    );
    await userEvent.click(screen.getByTestId("orphan-apply"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(captured.force).toBe(true);
    expect(captured.orphan_fingerprint).toBe("fingerprint-1");
    expect(captured.sentence_dispositions).toEqual({
      "mat-1-1": { action: "remap", to: "mat-1-1" },
    });
    expect(captured.range_dispositions).toEqual({});
  });
});
