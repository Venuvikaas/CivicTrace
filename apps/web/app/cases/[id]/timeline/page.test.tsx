import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import TimelinePage from "./page";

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

describe("TimelinePage", () => {
  test("renders documents in API order and keeps unknown dates explicit", async () => {
    const fetchMock = vi.fn(async (_rawUrl: string, _init?: RequestInit) =>
      jsonResponse({
        contract: { id: "contract-1", identifier: "CTR-9" },
        documents: [
          {
            id: "doc-b",
            source_version_id: "ver-bbbbbbbb",
            role: "amendment",
            asserted_effective_date: "2025-02-01",
          },
          {
            id: "doc-a",
            source_version_id: "ver-aaaaaaaa",
            role: "base",
            asserted_effective_date: "",
          },
        ],
        relationships: [
          {
            id: "rel-1",
            earlier: "earl0001",
            later: "late0001",
            status: "supersedes",
            confidence: "high",
          },
        ],
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<TimelinePage />);
    fireEvent.change(screen.getByPlaceholderText("contract id"), {
      target: { value: "contract-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Load timeline" }));

    await waitFor(() =>
      expect(screen.getByTestId("timeline-message").textContent).toBe(
        "case case-1: 2 version(s), 1 relationship(s)",
      ),
    );

    const records = screen.getAllByTestId(/timeline-document-/);
    expect(records.map((record) => record.getAttribute("data-testid"))).toEqual([
      "timeline-document-doc-b",
      "timeline-document-doc-a",
    ]);
    expect(within(records[0]).getByText(/\[amendment\] ver-bbbb — effective 2025-02-01/)).toBeDefined();
    expect(within(records[1]).getByText(/\[base\] ver-aaaa — effective unknown/)).toBeDefined();
    expect(within(records[1]).getByText("unknown date")).toBeDefined();
    expect(screen.getByText("Contract CTR-9")).toBeDefined();

    expect(screen.getByText("earl0001 → late0001 — supersedes (high)")).toBeDefined();
    expect(screen.getByText("confidence: high")).toBeDefined();

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("/api/v1/contracts/contract-1/timeline?workspace_id=ws-1");
    expect(init?.method ?? "GET").toBe("GET");
  });

  test("keeps the existing load failure message and does not render stale records", async () => {
    const fetchMock = vi.fn(async (_rawUrl: string, _init?: RequestInit) =>
      jsonResponse({ code: "not_found", detail: "No contract." }, 404),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<TimelinePage />);
    fireEvent.change(screen.getByPlaceholderText("contract id"), {
      target: { value: "missing" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Load timeline" }));

    await waitFor(() =>
      expect(screen.getByTestId("timeline-message").textContent).toBe("load failed: 404"),
    );
    expect(screen.getByTestId("api-error")).toBeDefined();
    expect(screen.queryByTestId(/timeline-document-/)).toBeNull();
  });

  test("does not issue a request without a contract id", () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);

    render(<TimelinePage />);
    fireEvent.click(screen.getByRole("button", { name: "Load timeline" }));

    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.getByTestId("timeline-message").textContent).toBe("");
  });
});
