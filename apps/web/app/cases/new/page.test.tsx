import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import NewCasePage from "./page";

vi.mock("../../../lib/workspace-context", () => ({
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

describe("NewCasePage", () => {
  test("posts the title and links to the created case only when an id is returned", async () => {
    const fetchMock = vi.fn(() =>
      jsonResponse({ id: "case-9", title: "Harbor review", status: "draft" }, 201),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<NewCasePage />);
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Harbor review" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() =>
      expect(screen.getByTestId("new-case-message").textContent).toBe("created"),
    );

    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, RequestInit];
    expect(String(url)).toContain("/workspaces/ws-1/cases");
    expect(init.method).toBe("POST");
    expect(init.body).toBe(JSON.stringify({ title: "Harbor review" }));

    expect(screen.getByRole("link", { name: "Open case" }).getAttribute("href")).toBe(
      "/cases/case-9/claims",
    );
  });

  test("does not fabricate a link when the response has no id", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => jsonResponse({ title: "Harbor review", status: "draft" }, 201)),
    );

    render(<NewCasePage />);
    fireEvent.change(screen.getByLabelText("Title"), { target: { value: "Harbor review" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() =>
      expect(screen.getByTestId("new-case-message").textContent).toBe("created"),
    );
    expect(screen.queryByRole("link", { name: "Open case" })).toBeNull();
    expect(
      screen.getByText("The API did not return a case identifier, so no case link is available."),
    ).toBeDefined();
  });

  test("keeps the failed status message and renders the API error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() =>
        jsonResponse(
          {
            type: "https://civictrace.example/problems/validation",
            status: 422,
            code: "domain_error",
            detail: "case title is required",
          },
          422,
        ),
      ),
    );

    render(<NewCasePage />);
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    await waitFor(() =>
      expect(screen.getByTestId("new-case-message").textContent).toBe("failed: 422"),
    );
    expect(screen.getByTestId("api-error")).toBeDefined();
    expect(screen.getByTestId("api-error").textContent).toContain("case title is required");
  });
});
