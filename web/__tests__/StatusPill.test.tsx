/**
 * StatusPill tests for Slice 6:
 *   - Re-import button is enabled when stale.
 *   - Click invokes the mutation; on 200, renders a toast.
 *   - On 409 `orphans_detected`, navigates to /admin/orphans (we assert
 *     by capturing the navigation via a custom Routes setup).
 *   - On 409 `import_in_progress`, renders the "already running" toast.
 */
import { describe, it, expect, beforeEach, vi } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes, useLocation } from "react-router-dom";

import { StatusPill } from "../src/components/StatusPill";
import type { FixtureStatusResponse } from "../src/api/types";

function NavSpy({ onChange }: { onChange: (path: string) => void }) {
  const location = useLocation();
  onChange(location.pathname);
  return null;
}

function OrphanRouteSpy({
  onState,
}: {
  onState: (state: unknown) => void;
}) {
  const location = useLocation();
  onState(location.state);
  return <div data-testid="orphan-route">orphans page</div>;
}

function renderPillAt(
  path: string,
  onNav?: (p: string) => void,
  onOrphanState?: (state: unknown) => void,
) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        {onNav ? <NavSpy onChange={onNav} /> : null}
        <Routes>
          <Route path="/" element={<StatusPill />} />
          <Route
            path="/admin/orphans"
            element={
              onOrphanState ? (
                <OrphanRouteSpy onState={onOrphanState} />
              ) : (
                <div data-testid="orphan-route">orphans page</div>
              )
            }
          />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

function staleStatus(): FixtureStatusResponse {
  return {
    disk_manifest_hash: "newdiskhash00000000",
    db_fixture_version: "olddbhash00000000000",
    stale: true,
    last_imported_at: "2026-05-01T12:00:00Z",
  };
}

beforeEach(() => {
  vi.restoreAllMocks();
});

describe("StatusPill re-import button", () => {
  it("is enabled when stale, triggers the mutation, and shows counts, backup and red-letter totals", async () => {
    let calls = 0;
    const visited: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/v1/admin/fixture-status") {
        return new Response(JSON.stringify(staleStatus()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      if (url === "/api/v1/admin/reimport") {
        calls += 1;
        expect((init?.method ?? "GET").toUpperCase()).toBe("POST");
        return new Response(
          JSON.stringify({
            fixture_version: "newhash",
            files_imported: 7,
            sentences_built: 1682,
            words_built: 1,
            byzantine_verses: 1,
            english_verses: 1,
            bib_interlinear_words: 1,
            red_letter_source_ranges: 2,
            style_prompts: 4,
            elapsed_ms: 100,
            backup_path: "/data/backups/bible-pre-reimport.db",
            cosmetic_changes: [],
            remap_text_changes: [],
            overlay_bounds_rewritten: [],
            range_changes: [],
            remapped: 0,
            deleted: 0,
            red_letter_effective_before: 535,
            red_letter_effective_after: 535,
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderPillAt("/", (path) => visited.push(path));
    const btn = await screen.findByTestId("status-pill-reimport");
    expect(btn).not.toBeDisabled();
    await userEvent.click(btn);
    await waitFor(() => expect(calls).toBe(1));
    expect(await screen.findByTestId("status-pill-toast")).toHaveTextContent(
      /Re-imported/i,
    );
    const result = await screen.findByTestId("reimport-result");
    expect(result).toHaveTextContent(/Sentences: 1682/);
    expect(result).toHaveTextContent("/data/backups/bible-pre-reimport.db");
    expect(result).toHaveTextContent(/535 → 535/);
    expect(visited).not.toContain("/admin/orphans");
  });

  it.each([
    [
      "cosmetic_changes",
      [
        {
          sentence_id: "mat-5-4",
          sentence_id_old: "mat-5-4",
          old_text: "old, text.",
          new_text: "old, text;",
          kind: "cosmetic",
        },
      ],
      [],
    ],
    [
      "remap_text_changes",
      [],
      [
        {
          sentence_id: "mat-13-1",
          sentence_id_old: "mat-13-2",
          kind: "remap_resegmented",
          old_text: "old greek",
          new_text: "new greek",
        },
      ],
    ],
  ])(
    "routes to the Greek-changes section when %s is not empty",
    async (_label, cosmeticChanges, remapChanges) => {
      const visited: string[] = [];
      const states: unknown[] = [];
      const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url === "/api/v1/admin/fixture-status") {
          return new Response(JSON.stringify(staleStatus()), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        if (url === "/api/v1/admin/reimport") {
          return new Response(
            JSON.stringify({
              backup_path: "/data/backups/routed.db",
              fixture_version: "newhash",
              files_imported: 7,
              sentences_built: 1681,
              words_built: 18329,
              byzantine_verses: 1071,
              english_verses: 3207,
              bib_interlinear_words: 18373,
              red_letter_source_ranges: 2,
              style_prompts: 5,
              elapsed_ms: 100,
              cosmetic_changes: cosmeticChanges,
              remap_text_changes: remapChanges,
              overlay_bounds_rewritten: [],
              range_changes: [],
              remapped: 1,
              deleted: 0,
              red_letter_effective_before: 535,
              red_letter_effective_after: 535,
            }),
            { status: 200, headers: { "content-type": "application/json" } },
          );
        }
        return new Response("{}", { status: 404 });
      });
      vi.stubGlobal("fetch", fetchMock);

      renderPillAt(
        "/",
        (path) => visited.push(path),
        (state) => states.push(state),
      );
      const btn = await screen.findByTestId("status-pill-reimport");
      await userEvent.click(btn);
      await waitFor(() =>
        expect(visited).toContain("/admin/orphans"),
      );
      const lastState = states[states.length - 1] as Record<string, unknown>;
      expect(lastState.focusSection).toBe("greek-changes");
      expect(lastState.reimportResult).toBeDefined();
    },
  );

  it("navigates to /admin/orphans on 409 orphans_detected", async () => {
    const visited: string[] = [];
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/v1/admin/fixture-status") {
        return new Response(JSON.stringify(staleStatus()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      if (url === "/api/v1/admin/reimport") {
        return new Response(
          JSON.stringify({
            code: "orphans_detected",
            message: "1 orphan(s)",
            details: {
              orphan_summary: {
                affected_candidates: [],
                affected_rankings: [],
                affected_overlays: [],
                total: 0,
              },
            },
          }),
          { status: 409, headers: { "content-type": "application/json" } },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderPillAt("/", (p) => visited.push(p));
    const btn = await screen.findByTestId("status-pill-reimport");
    await userEvent.click(btn);
    await waitFor(() =>
      expect(visited).toContain("/admin/orphans"),
    );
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
    "does not claim nothing changed after %s on the status pill",
    async (_label, responder) => {
      const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
        const url = typeof input === "string" ? input : input.toString();
        if (url === "/api/v1/admin/fixture-status") {
          return new Response(JSON.stringify(staleStatus()), {
            status: 200,
            headers: { "content-type": "application/json" },
          });
        }
        if (url === "/api/v1/admin/reimport") {
          return responder();
        }
        return new Response("{}", { status: 404 });
      });
      vi.stubGlobal("fetch", fetchMock);

      renderPillAt("/");
      const btn = await screen.findByTestId("status-pill-reimport");
      await userEvent.click(btn);
      const error = await screen.findByTestId("status-pill-error");
      expect(error).toHaveTextContent(
        "No answer came back, so the re-import may or may not have finished. Reload the page and check the status pill before trying again.",
      );
      expect(error).not.toHaveTextContent(/Nothing was changed/i);
    },
  );

  it("shows the in-progress toast on 409 import_in_progress", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url === "/api/v1/admin/fixture-status") {
        return new Response(JSON.stringify(staleStatus()), {
          status: 200,
          headers: { "content-type": "application/json" },
        });
      }
      if (url === "/api/v1/admin/reimport") {
        return new Response(
          JSON.stringify({
            code: "import_in_progress",
            message: "An import is already running.",
            details: null,
          }),
          { status: 409, headers: { "content-type": "application/json" } },
        );
      }
      return new Response("{}", { status: 404 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderPillAt("/");
    const btn = await screen.findByTestId("status-pill-reimport");
    await userEvent.click(btn);
    expect(await screen.findByTestId("status-pill-toast")).toHaveTextContent(
      /already running/i,
    );
  });
});
