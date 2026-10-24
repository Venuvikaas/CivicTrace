import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import SearchPage from "./page";

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: "case-1" }),
}));

function jsonResponse<T>(body: T, status = 200): Response {
  return {
    ok: status < 400,
    status,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SearchPage", () => {
  test("shows candidates, source versions, ranks, and route failures separately", async () => {
    const fetchMock = vi.fn(async (_rawUrl: string, _init?: RequestInit) =>
      jsonResponse({
        candidates: [
          {
            id: "cand-1",
            route: "lexical",
            source_version_id: "ver-aaaaaaaaaaaa",
            target_type: "table_cell",
            target_id: "cell-1234567890",
            route_rank: 1,
            fused_rank: 1,
            fused_score: 0.91,
            matched_text: "LI-042 1200 m",
            superseded_warning: true,
            reason: { route_ranks: { lexical: 1, semantic: 2 } },
          },
          {
            id: "cand-2",
            route: "semantic",
            source_version_id: "ver-bbbbbbbbbbbb",
            target_type: "clause",
            target_id: "clause-99",
            route_rank: 1,
            fused_rank: 2,
            fused_score: 0.42,
            matched_text: "",
            superseded_warning: false,
            reason: { route_ranks: { semantic: 1 } },
          },
        ],
        routes: ["lexical", "semantic"],
        errors: [{ route: "visual", detail: "fixture unavailable" }],
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<SearchPage />);
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() =>
      expect(screen.getByTestId("search-message").textContent).toBe(
        "2 candidate(s) via lexical+semantic",
      ),
    );

    const first = screen.getByTestId("search-candidate-cand-1");
    expect(
      within(first).getByText(
        /\[lexical #1\] table_cell:cell-123 — LI-042 1200 m \(superseded warning\)/,
      ),
    ).toBeDefined();
    expect(within(first).getByText("ver-aaaaaaaaaaaa")).toBeDefined();
    expect(within(first).getByText("table_cell / cell-1234567890")).toBeDefined();
    expect(within(first).getByText("lexical #1")).toBeDefined();
    expect(within(first).getByText("semantic #2")).toBeDefined();

    const second = screen.getByTestId("search-candidate-cand-2");
    expect(within(second).getByText(/\[semantic #2\] clause:clause-9 — —/)).toBeDefined();

    expect(screen.getByText("routes: lexical, semantic")).toBeDefined();
    expect(screen.getByText("route visual unavailable: fixture unavailable")).toBeDefined();

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("/api/v1/cases/case-1/retrieval-runs?workspace_id=ws-1");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({ query_text: "LI-042" });
  });

  test("keeps the existing search failure message and error view", async () => {
    const fetchMock = vi.fn(async (_rawUrl: string, _init?: RequestInit) =>
      jsonResponse({ code: "retrieval_unavailable", detail: "Index offline." }, 503),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<SearchPage />);
    fireEvent.click(screen.getByRole("button", { name: "Search" }));

    await waitFor(() =>
      expect(screen.getByTestId("search-message").textContent).toBe(
        "search failed: retrieval_unavailable",
      ),
    );
    expect(screen.getByTestId("api-error")).toBeDefined();
    expect(screen.getByText("No candidates returned for this query.")).toBeDefined();
  });
});
