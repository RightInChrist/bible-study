/**
 * Orphan resolution page tests (plan §4D-iii, D4).
 */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router-dom";

import { OrphanResolutionPage } from "../src/routes/OrphanResolutionPage";
import type {
  OrphanRange,
  OrphanSentence,
  OrphanSummary,
  ReimportResponse,
} from "../src/api/types";

function buildSentence(
  overrides: Partial<OrphanSentence> = {},
): OrphanSentence {
  return {
    sentence_id_old: "mat-1-2",
    reason: "sentence_resegmented",
    aligned_old: ["mat-1-1", "mat-1-2"],
    aligned_new: ["mat-1-1"],
    old_text: "old greek text",
    new_texts: ["new greek text"],
    suggested_target: "mat-1-1",
    alternatives: ["mat-1-3"],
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
    ...overrides,
  };
}

function buildRange(overrides: Partial<OrphanRange> = {}): OrphanRange {
  return {
    range_key: "sermon-on-the-mount",
    reason: "source_range_removed",
    old_bounds: {
      start_sentence_id: "mat-5-3",
      start_word_offset: 1,
      end_sentence_id: "mat-7-36",
      end_word_offset: 4,
    },
    new_bounds: null,
    head_overlay_id: 5,
    head_rejected: false,
    ...overrides,
  };
}

function buildSummary(overrides: Partial<OrphanSummary> = {}): OrphanSummary {
  return {
    orphan_sentences: [buildSentence()],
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
    ...overrides,
  };
}

function buildResult(overrides: Partial<ReimportResponse> = {}): ReimportResponse {
  return {
    backup_path: "/data/backups/bible-20260923T120000Z-pre-reimport-abc123.db",
    fixture_version: "ok",
    files_imported: 7,
    sentences_built: 1681,
    words_built: 18329,
    byzantine_verses: 1071,
    english_verses: 3207,
    bib_interlinear_words: 18373,
    red_letter_source_ranges: 2,
    style_prompts: 5,
    elapsed_ms: 1,
    cosmetic_changes: [],
    remap_text_changes: [],
    overlay_bounds_rewritten: [],
    range_changes: [],
    remapped: 1,
    deleted: 0,
    red_letter_effective_before: 535,
    red_letter_effective_after: 535,
    ...overrides,
  };
}

interface RenderState {
  orphanSummary?: OrphanSummary;
  reimportResult?: ReimportResponse;
  focusSection?: string;
}

function renderPage(state: RenderState | null) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter
        initialEntries={[
          state !== null
            ? { pathname: "/admin/orphans", state }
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

function mockFetchJson(
  status: number,
  body: object,
): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(
    async (_url: RequestInfo | URL, _init?: RequestInit) =>
      new Response(JSON.stringify(body), {
        status,
        headers: { "content-type": "application/json" },
      }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

beforeEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("OrphanResolutionPage", () => {
  it("renders empty state when no summary or result is in router state", () => {
    renderPage(null);
    expect(screen.getByTestId("orphan-page-empty")).toBeInTheDocument();
  });

  it("shows old and new Greek, plain-word reasons, dependent work, and no default choice", () => {
    renderPage({ orphanSummary: buildSummary() });
    expect(screen.getByTestId("sentence-orphan-mat-1-2")).toBeInTheDocument();
    expect(screen.getByTestId("old-greek-mat-1-2")).toHaveTextContent(
      "old greek text",
    );
    expect(screen.getByTestId("new-greek-mat-1-2-0")).toHaveTextContent(
      "new greek text",
    );
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Work affected by the new Greek text",
    );
    expect(screen.getByTestId("orphan-intro")).toHaveTextContent(
      "The new source files change or renumber 1 sentence that you have work on. Choose what happens to each one, then press Apply. Nothing changes until you do, and a backup is made first.",
    );
    const row = screen.getByTestId("sentence-orphan-mat-1-2");
    expect(row).toHaveTextContent(/split or merged/i);
    expect(row).not.toHaveTextContent("sentence_resegmented");
    expect(row).toHaveTextContent(/1 Claude translation/);
    expect(row).toHaveTextContent(/ranking \(partial, 1 entry\)/);
    expect(row).not.toHaveTextContent(/run item|snapshot/i);
    expect(row).toHaveTextContent(/Suggested: mat-1-1/);
    expect(
      screen.getByTestId("use-suggested-mat-1-2"),
    ).toHaveTextContent("Move to mat-1-1");
    expect(screen.getByTestId("orphan-accept-suggested")).toHaveTextContent(
      "Accept all suggested moves",
    );
    const disclosure = screen
      .getByText("Choose another sentence")
      .closest("details");
    expect(disclosure).not.toBeNull();
    expect(disclosure).not.toHaveAttribute("open");
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /No choice yet/,
    );
    expect(screen.getByTestId("orphan-apply")).toBeDisabled();
    expect(screen.getByTestId("greek-changes")).toBeInTheDocument();
    expect(within(screen.getByTestId("greek-changes")).queryByRole("button")).toBeNull();
  });

  it("uses plain wording with correct singular and plural counts", () => {
    const summary = buildSummary({
      orphan_sentences: [
        buildSentence(),
        buildSentence({
          sentence_id_old: "mat-1-3",
          suggested_target: "mat-1-4",
        }),
      ],
      orphan_ranges: [buildRange()],
      total: 3,
    });
    renderPage({ orphanSummary: summary });
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent(
      "Work affected by the new Greek text",
    );
    expect(screen.getByTestId("orphan-intro")).toHaveTextContent(
      "The new source files change or renumber 2 sentences and 1 red-letter range that you have work on. Choose what happens to each one, then press Apply. Nothing changes until you do, and a backup is made first.",
    );
    const row = screen.getByTestId("sentence-orphan-mat-1-2");
    expect(row).toHaveTextContent("Old Greek");
    expect(row).toHaveTextContent("New Greek");
    expect(row).not.toHaveTextContent("Aligned new Greek");
    expect(row).toHaveTextContent("Suggested: mat-1-1");
    expect(
      screen.getAllByText(
        "Work depends on this sentence: 1 Claude translation, ranking (partial, 1 entry).",
      ),
    ).toHaveLength(2);
  });

  it("picks the suggested target in one click, or an alternative, or a typed id, and delete explains exactly what goes", async () => {
    renderPage({ orphanSummary: buildSummary() });
    const user = userEvent.setup();

    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /move to mat-1-1/i,
    );
    expect(screen.getByTestId("orphan-apply")).not.toBeDisabled();

    await user.selectOptions(
      screen.getByTestId("alternatives-mat-1-2"),
      "mat-1-3",
    );
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /move to mat-1-3/i,
    );

    await user.click(screen.getByText("Choose another sentence"));
    await user.type(screen.getByTestId("target-input-mat-1-2"), "mat-9-9");
    await user.click(screen.getByTestId("use-typed-mat-1-2"));
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /move to mat-9-9/i,
    );

    await user.click(screen.getByTestId("delete-mat-1-2"));
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /delete/i,
    );
    expect(screen.getByTestId("delete-mat-1-2")).toHaveClass(
      "orphan-row__delete-button",
    );
    const deleteDetail = screen.getByTestId("delete-detail-mat-1-2");
    expect(deleteDetail).toHaveTextContent(/1 Claude translation: #42/);
    expect(deleteDetail).toHaveTextContent(
      /claude-opus-4-7\+xhigh, literal-v1, SBLGNT_ONLY/,
    );
    expect(deleteDetail).toHaveTextContent(/the ranking \(partial, 1 entry\)/);
    expect(deleteDetail).toHaveTextContent(/1 run record/);
    expect(deleteDetail).toHaveTextContent(/1 source record/);
    expect(deleteDetail).toHaveTextContent(
      /The backup made just before keeps a copy/,
    );
  });

  it("offers only the actions each range reason allows", async () => {
    const removed = buildRange();
    const changed = buildRange({
      range_key: "come-to-me",
      reason: "source_range_changed",
      new_bounds: {
        start_sentence_id: "mat-11-28",
        start_word_offset: 1,
        end_sentence_id: "mat-11-28",
        end_word_offset: 4,
      },
      head_overlay_id: 7,
      head_rejected: true,
    });
    renderPage({
      orphanSummary: buildSummary({
        orphan_sentences: [],
        orphan_ranges: [removed, changed],
        total: 2,
      }),
    });
    const user = userEvent.setup();

    const removedRow = screen.getByTestId("range-orphan-sermon-on-the-mount");
    expect(within(removedRow).getByTestId("range-reject-sermon-on-the-mount")).toBeInTheDocument();
    expect(within(removedRow).getByTestId("range-reattach-sermon-on-the-mount")).toBeInTheDocument();
    expect(within(removedRow).queryByTestId("range-follow-sermon-on-the-mount")).toBeNull();
    expect(within(removedRow).queryByTestId("range-keep-sermon-on-the-mount")).toBeNull();

    const changedRow = screen.getByTestId("range-orphan-come-to-me");
    expect(within(changedRow).getByTestId("range-follow-come-to-me")).toBeInTheDocument();
    expect(within(changedRow).getByTestId("range-keep-come-to-me")).toBeInTheDocument();
    expect(within(changedRow).queryByTestId("range-reject-come-to-me")).toBeNull();
    expect(within(changedRow).queryByTestId("range-reattach-come-to-me")).toBeNull();
    expect(changedRow).toHaveTextContent(/overlay #7 is rejected/i);

    await user.click(screen.getByTestId("range-reject-sermon-on-the-mount"));
    expect(screen.getByTestId("orphan-apply")).toBeDisabled();
    await user.click(screen.getByTestId("range-reattach-sermon-on-the-mount"));
    expect(screen.getByTestId("orphan-apply")).toBeDisabled();
    await user.type(
      screen.getByTestId("range-reattach-input-sermon-on-the-mount"),
      "new-range",
    );
    await user.click(screen.getByTestId("range-follow-come-to-me"));
    expect(screen.getByTestId("orphan-apply")).not.toBeDisabled();
  });

  it("accept all suggested remaps fills only untouched sentences that have a suggestion", async () => {
    const withChoice = buildSentence({
      sentence_id_old: "mat-1-3",
      suggested_target: "mat-1-4",
    });
    const withoutSuggestion = buildSentence({
      sentence_id_old: "mat-1-5",
      reason: "sentence_removed",
      aligned_new: [],
      new_texts: [],
      suggested_target: null,
      alternatives: [],
    });
    renderPage({
      orphanSummary: buildSummary({
        orphan_sentences: [buildSentence(), withChoice, withoutSuggestion],
        total: 3,
      }),
    });
    const user = userEvent.setup();

    await user.click(screen.getByTestId("delete-mat-1-3"));
    expect(screen.getByTestId("choice-status-mat-1-3")).toHaveTextContent(
      /delete/i,
    );

    await user.click(screen.getByTestId("orphan-accept-suggested"));
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /move to mat-1-1/i,
    );
    expect(screen.getByTestId("choice-status-mat-1-3")).toHaveTextContent(
      /delete/i,
    );
    expect(screen.getByTestId("choice-status-mat-1-5")).toHaveTextContent(
      /No choice yet/,
    );
    expect(screen.getByTestId("orphan-apply")).toBeDisabled();

    await user.click(screen.getByTestId("delete-mat-1-5"));
    expect(screen.getByTestId("orphan-apply")).not.toBeDisabled();
  });

  it("accept-all on 77 orphans submits exactly the right request body", async () => {
    const sentences: OrphanSentence[] = [];
    for (let i = 1; i <= 77; i += 1) {
      sentences.push(
        buildSentence({
          sentence_id_old: `mat-5-${i}`,
          aligned_old: [`mat-5-${i}`],
          aligned_new: [`mat-5-${i + 1}`],
          old_text: `old greek ${i}`,
          new_texts: [`new greek ${i}`],
          suggested_target: `mat-5-${i + 1}`,
          alternatives: [],
        }),
      );
    }
    const summary = buildSummary({
      orphan_sentences: sentences,
      orphan_ranges: [],
      cosmetic_changes: [],
      fingerprint: "fp-77",
      total: 77,
    });
    let captured: Record<string, unknown> = {};
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL, init?: RequestInit) => {
        captured = JSON.parse(String(init?.body ?? "{}"));
        return new Response(JSON.stringify(buildResult()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    renderPage({ orphanSummary: summary });
    const user = userEvent.setup();
    expect(screen.getAllByTestId(/^sentence-orphan-mat-5-/)).toHaveLength(77);

    await user.click(screen.getByTestId("orphan-accept-suggested"));
    expect(screen.getByTestId("orphan-apply")).not.toBeDisabled();
    await user.click(screen.getByTestId("orphan-apply"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    expect(captured.force).toBe(true);
    expect(captured.orphan_fingerprint).toBe("fp-77");
    expect(captured.range_dispositions).toEqual({});
    const dispositions = captured.sentence_dispositions as Record<
      string,
      { action: string; to?: string }
    >;
    expect(Object.keys(dispositions)).toHaveLength(77);
    expect(dispositions["mat-5-1"]).toEqual({
      action: "remap",
      to: "mat-5-2",
    });
    expect(dispositions["mat-5-77"]).toEqual({
      action: "remap",
      to: "mat-5-78",
    });
  });

  it("submits range and sentence dispositions in the new contract", async () => {
    const summary = buildSummary({
      orphan_ranges: [buildRange()],
      total: 2,
    });
    let captured: Record<string, unknown> = {};
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL, init?: RequestInit) => {
        captured = JSON.parse(String(init?.body ?? "{}"));
        return new Response(JSON.stringify(buildResult()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    renderPage({ orphanSummary: summary });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("range-reattach-sermon-on-the-mount"));
    await user.type(
      screen.getByTestId("range-reattach-input-sermon-on-the-mount"),
      "come-to-me",
    );
    await user.click(screen.getByTestId("orphan-apply"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));

    expect(captured.orphan_fingerprint).toBe("fingerprint-1");
    expect(captured.sentence_dispositions).toEqual({
      "mat-1-2": { action: "remap", to: "mat-1-1" },
    });
    expect(captured.range_dispositions).toEqual({
      "sermon-on-the-mount": {
        action: "reattach",
        to_range_key: "come-to-me",
      },
    });
  });

  it("shows counts, backup path, red-letter before/after and Greek changes after success", async () => {
    const result = buildResult({
      remap_text_changes: [
        {
          sentence_id: "mat-13-1",
          sentence_id_old: "mat-13-2",
          kind: "remap_resegmented",
          old_text: "old res Greek",
          new_text: "new res Greek",
        },
      ],
      cosmetic_changes: [
        {
          sentence_id: "mat-1-1",
          sentence_id_old: "mat-1-1",
          old_text: "old, text.",
          new_text: "old, text;",
          kind: "cosmetic",
        },
      ],
    });
    mockFetchJson(200, result);
    renderPage({ orphanSummary: buildSummary() });
    const user = userEvent.setup();

    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("orphan-apply"));
    const panel = await screen.findByTestId("reimport-result");
    expect(panel).toHaveTextContent(/Files imported: 7/);
    expect(panel).toHaveTextContent(/Sentences: 1681/);
    expect(panel).toHaveTextContent(
      /bible-20260923T120000Z-pre-reimport-abc123.db/,
    );
    expect(screen.getByTestId("reimport-red-letter-count")).toHaveTextContent(
      /535 → 535/,
    );
    const greek = screen.getByTestId("greek-changes");
    expect(greek).toHaveTextContent(/old res Greek/);
    expect(greek).toHaveTextContent(/re-segmented/i);
    expect(greek).toHaveTextContent(/Punctuation-only/i);
    expect(screen.queryByTestId("orphan-apply")).toBeNull();
  });

  it("on orphans_changed loads the fresh summary, keeps valid choices, and says what happened", async () => {
    const initial = buildSummary({
      orphan_sentences: [
        buildSentence(),
        buildSentence({
          sentence_id_old: "mat-1-4",
          suggested_target: "mat-1-5",
        }),
      ],
      total: 2,
      fingerprint: "old-fp",
    });
    const fresh = buildSummary({
      orphan_sentences: [
        buildSentence(),
        buildSentence({
          sentence_id_old: "mat-1-9",
          suggested_target: "mat-1-10",
        }),
      ],
      total: 2,
      fingerprint: "fresh-fp",
    });
    let call = 0;
    const bodies: Record<string, unknown>[] = [];
    const fetchMock = vi.fn(
      async (_url: RequestInfo | URL, init?: RequestInit) => {
        call += 1;
        const body = JSON.parse(String(init?.body ?? "{}"));
        bodies.push(body);
        if (call === 1) {
          return new Response(
            JSON.stringify({
              code: "orphans_changed",
              message: "The orphan set changed since the preview",
              details: { orphan_summary: fresh },
            }),
            { status: 409, headers: { "content-type": "application/json" } },
          );
        }
        return new Response(JSON.stringify(buildResult()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      },
    );
    vi.stubGlobal("fetch", fetchMock);

    renderPage({ orphanSummary: initial });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("delete-mat-1-4"));
    await user.click(screen.getByTestId("orphan-apply"));

    const error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/Nothing was changed/i);
    expect(error).toHaveTextContent(/orphan list changed/i);
    expect(screen.getByTestId("sentence-orphan-mat-1-9")).toBeInTheDocument();
    expect(screen.queryByTestId("sentence-orphan-mat-1-4")).toBeNull();
    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /move to mat-1-1/i,
    );
    expect(screen.getByTestId("choice-status-mat-1-9")).toHaveTextContent(
      /No choice yet/,
    );
    expect(screen.getByTestId("orphan-apply")).toBeDisabled();

    await user.click(screen.getByTestId("use-suggested-mat-1-9"));
    await user.click(screen.getByTestId("orphan-apply"));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(2));
    expect(bodies[1].orphan_fingerprint).toBe("fresh-fp");
    expect(bodies[1].sentence_dispositions).toEqual({
      "mat-1-2": { action: "remap", to: "mat-1-1" },
      "mat-1-9": { action: "remap", to: "mat-1-10" },
    });
  });

  it("on orphans_changed keeps a choice only when the row is unchanged, drops changed choices, counts and marks them", async () => {
    const unchangedSentence = buildSentence();
    const changedSentence = buildSentence({
      sentence_id_old: "mat-1-3",
      suggested_target: "mat-1-4",
      alternatives: ["mat-1-5"],
    });
    const stableRange = buildRange({ range_key: "r-stable" });
    const changedBounds = {
      start_sentence_id: "mat-5-3",
      start_word_offset: 1,
      end_sentence_id: "mat-7-36",
      end_word_offset: 4,
    };
    const changedRange = buildRange({
      range_key: "r-changed",
      reason: "source_range_changed",
      new_bounds: changedBounds,
      head_overlay_id: 7,
      head_rejected: false,
    });
    const initial = buildSummary({
      orphan_sentences: [unchangedSentence, changedSentence],
      orphan_ranges: [stableRange, changedRange],
      total: 4,
      fingerprint: "old-fp",
    });
    const freshChangedSentence = buildSentence({
      sentence_id_old: "mat-1-3",
      suggested_target: "mat-1-4",
      alternatives: ["mat-1-5"],
      dependents: {
        ...changedSentence.dependents,
        candidates: [
          {
            ...changedSentence.dependents.candidates[0],
            excerpt: "changed candidate excerpt",
          },
        ],
      },
    });
    const freshChangedRange = buildRange({
      range_key: "r-changed",
      reason: "source_range_changed",
      new_bounds: { ...changedBounds, end_sentence_id: "mat-7-38" },
      head_overlay_id: 7,
      head_rejected: false,
    });
    const freshNewSentence = buildSentence({
      sentence_id_old: "mat-1-9",
      suggested_target: "mat-1-10",
    });
    const fresh = buildSummary({
      orphan_sentences: [
        unchangedSentence,
        freshChangedSentence,
        freshNewSentence,
      ],
      orphan_ranges: [stableRange, freshChangedRange],
      total: 5,
      fingerprint: "fresh-fp",
    });
    mockFetchJson(409, {
      code: "orphans_changed",
      message: "The orphan set changed since the preview",
      details: { orphan_summary: fresh },
    });

    renderPage({ orphanSummary: initial });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("delete-mat-1-3"));
    await user.click(screen.getByTestId("range-reject-r-stable"));
    await user.click(screen.getByTestId("range-keep-r-changed"));
    await user.click(screen.getByTestId("orphan-apply"));

    const error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/2 rows need choosing again/i);

    expect(screen.getByTestId("choice-status-mat-1-2")).toHaveTextContent(
      /move to mat-1-1/i,
    );
    expect(screen.queryByTestId("rechoose-mat-1-2")).toBeNull();
    expect(screen.getByTestId("choice-status-mat-1-3")).toHaveTextContent(
      /No choice yet/,
    );
    expect(screen.getByTestId("rechoose-mat-1-3")).toHaveTextContent(
      /choose again/i,
    );
    expect(screen.queryByTestId("rechoose-mat-1-9")).toBeNull();

    expect(screen.getByTestId("choice-status-r-stable")).toHaveTextContent(
      /Chosen: reject this range/i,
    );
    expect(screen.queryByTestId("rechoose-r-stable")).toBeNull();
    expect(screen.getByTestId("choice-status-r-changed")).toHaveTextContent(
      /No choice yet/,
    );
    expect(screen.getByTestId("rechoose-r-changed")).toHaveTextContent(
      /choose again/i,
    );

    await user.click(screen.getByTestId("use-suggested-mat-1-3"));
    expect(screen.queryByTestId("rechoose-mat-1-3")).toBeNull();
    await user.click(screen.getByTestId("range-keep-r-changed"));
    expect(screen.queryByTestId("rechoose-r-changed")).toBeNull();
  });

  it("drops a sentence choice when only the dependents changed", async () => {
    const changed = buildSentence({ sentence_id_old: "mat-1-3" });
    const initial = buildSummary({
      orphan_sentences: [changed],
      total: 1,
      fingerprint: "old-fp",
    });
    const fresh = buildSummary({
      orphan_sentences: [
        buildSentence({
          sentence_id_old: "mat-1-3",
          dependents: { ...changed.dependents, tie_break_count: 2 },
        }),
      ],
      total: 1,
      fingerprint: "fresh-fp",
    });
    mockFetchJson(409, {
      code: "orphans_changed",
      message: "The orphan set changed since the preview",
      details: { orphan_summary: fresh },
    });
    renderPage({ orphanSummary: initial });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("delete-mat-1-3"));
    await user.click(screen.getByTestId("orphan-apply"));
    const error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/1 row needs choosing again/i);
    expect(screen.getByTestId("choice-status-mat-1-3")).toHaveTextContent(
      /No choice yet/,
    );
    expect(screen.getByTestId("rechoose-mat-1-3")).toBeInTheDocument();
  });

  it.each([
    [
      "a network error",
      async (): Promise<Response> => {
        throw new TypeError("Failed to fetch");
      },
    ],
    [
      "a response with no error body",
      async (): Promise<Response> =>
        new Response("bad gateway", {
          status: 502,
          headers: { "content-type": "text/plain" },
        }),
    ],
  ])(
    "does not claim nothing changed after %s",
    async (_label, responder) => {
      const fetchMock = vi.fn(
        async (_url: RequestInfo | URL, _init?: RequestInit) => responder(),
      );
      vi.stubGlobal("fetch", fetchMock);
      renderPage({ orphanSummary: buildSummary() });
      const user = userEvent.setup();
      await user.click(screen.getByTestId("use-suggested-mat-1-2"));
      await user.click(screen.getByTestId("orphan-apply"));
      const error = await screen.findByTestId("orphan-error");
      expect(error).toHaveTextContent(
        "No answer came back, so the re-import may or may not have finished. Reload the page and check the status pill before trying again.",
      );
      expect(error).not.toHaveTextContent(/Nothing was changed/i);
    },
  );

  it("names conflicting pairs on remap_conflict", async () => {
    mockFetchJson(409, {
      code: "remap_conflict",
      message: "Remap dispositions would collide",
      details: {
        conflicts: [
          {
            table: "rankings",
            target_sentence_id: "mat-13-1",
            sources: ["mat-13-1", "mat-13-2"],
          },
        ],
        pairs: [],
      },
    });
    renderPage({ orphanSummary: buildSummary() });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("orphan-apply"));

    const error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/Nothing was changed/i);
    expect(error).toHaveTextContent(/mat-13-1 and mat-13-2/);
    expect(error).toHaveTextContent(/mat-13-1/);
    expect(error).toHaveTextContent(/rankings/);
  });

  it("says nothing was changed and shows the backup path on backup_failed", async () => {
    mockFetchJson(503, {
      code: "backup_failed",
      message: "disk full",
      details: { backup_path: "/data/backups/partial.db" },
    });
    renderPage({ orphanSummary: buildSummary() });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("orphan-apply"));

    const error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/Nothing was changed/i);
    expect(screen.getByTestId("orphan-backup-path")).toHaveTextContent(
      "/data/backups/partial.db",
    );
  });

  it("explains runs_active and import_in_progress in plain words with nothing changed", async () => {
    mockFetchJson(409, {
      code: "runs_active",
      message: "Runs active",
      details: { run_ids: ["run-abc"] },
    });
    renderPage({ orphanSummary: buildSummary() });
    const user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("orphan-apply"));
    let error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/Nothing was changed/i);
    expect(error).toHaveTextContent(/generation run is still pending or running/i);
    expect(error).toHaveTextContent(/run-abc/);
  });

  it("explains import_in_progress and generic failures with nothing changed", async () => {
    mockFetchJson(409, {
      code: "import_in_progress",
      message: "An import is already running.",
      details: null,
    });
    const { unmount } = renderPage({ orphanSummary: buildSummary() });
    let user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("orphan-apply"));
    let error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/Nothing was changed/i);
    expect(error).toHaveTextContent(/already running/i);
    unmount();

    vi.unstubAllGlobals();
    mockFetchJson(409, {
      code: "overlay_range_emptied",
      message: "An overlay range would be emptied.",
      details: { backup_path: "/data/backups/generic.db" },
    });
    renderPage({ orphanSummary: buildSummary() });
    user = userEvent.setup();
    await user.click(screen.getByTestId("use-suggested-mat-1-2"));
    await user.click(screen.getByTestId("orphan-apply"));
    error = await screen.findByTestId("orphan-error");
    expect(error).toHaveTextContent(/Nothing was changed/i);
    expect(error).toHaveTextContent(/overlay range would be emptied/i);
    expect(screen.getByTestId("orphan-backup-path")).toHaveTextContent(
      "/data/backups/generic.db",
    );
  });

  it("renders a reimport result and Greek changes section after the status pill routes here", () => {
    renderPage({
      reimportResult: buildResult({
        cosmetic_changes: [
          {
            sentence_id: "mat-1-1",
            sentence_id_old: "mat-1-1",
            old_text: "old, text.",
            new_text: "old, text;",
            kind: "cosmetic",
          },
        ],
      }),
      focusSection: "greek-changes",
    });
    expect(screen.getByTestId("reimport-result")).toHaveTextContent(
      /535 → 535/,
    );
    expect(screen.getByTestId("greek-changes")).toHaveTextContent(
      /old, text./,
    );
    expect(screen.queryByTestId("orphan-apply")).toBeNull();
  });
});
