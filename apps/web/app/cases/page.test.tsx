import { render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import CasesPage from "./page";

vi.mock("../../lib/workspace-context", () => ({
  useWorkspaceId: () => "ws-1",
}));

function jsonResponse<T>(body: T, status = 200): Promise<Response> {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CasesPage", () => {
  test("renders the register rows with a link into each case workspace", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        jsonResponse({
          items: [
            {
              id: "case-1",
              title: "Harbor review",
              status: "active",
              disclosure_status: "internal",
            },
          ],
        }),
      ),
    );

    render(<CasesPage />);

    expect(screen.getByTestId("loading-state").textContent).toContain("Loading cases");
    expect(await screen.findByText("Harbor review")).toBeDefined();
    expect(screen.getByTestId("cases-empty").textContent).toBe("1 case(s)");
    expect(screen.getByText("Case ID: case-1")).toBeDefined();
    expect(screen.getByText("active")).toBeDefined();

    const link = screen.getByText("Harbor review").closest("a");
    expect(link?.getAttribute("href")).toBe("/cases/case-1/claims");
  });

  test("empty register keeps the membership-gated message and offers creation", async () => {
    vi.stubGlobal("fetch", vi.fn(() => jsonResponse({ items: [] })));

    render(<CasesPage />);

    await waitFor(() =>
      expect(screen.getByTestId("cases-empty").textContent).toBe(
        "No cases visible to your principal (Phase 1: membership-gated).",
      ),
    );
    const emptyState = screen.getByText("The register is empty").parentElement;
    expect(emptyState).not.toBeNull();
    expect(
      within(emptyState as HTMLElement).getByRole("link", { name: "New case" }).getAttribute("href"),
    ).toBe("/cases/new");
  });

  test("403 renders access denied instead of an empty register", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        jsonResponse(
          {
            type: "https://civictrace.example/problems/forbidden",
            status: 403,
            code: "forbidden",
            detail: "no workspace membership",
          },
          403,
        ),
      ),
    );

    render(<CasesPage />);

    expect(await screen.findByTestId("access-denied")).toBeDefined();
    expect(screen.getByTestId("access-denied").textContent).toContain("Access denied");
    expect(screen.queryByTestId("cases-empty")).toBeNull();
  });
});
