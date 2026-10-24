import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ClaimsBoardPage from "./page";

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: "case-1" }),
}));

function jsonResponse<T>(body: T, status = 200): Promise<Response> {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response);
}

const CLAIMS = {
  items: [
    {
      id: "claim-1",
      title: "Invoiced quantity exceeds permitted",
      state: "ready_for_challenge",
      version_no: 2,
      versions: [
        {
          version_no: 1,
          wording: "Invoiced quantity may exceed the permitted quantity.",
          reason: "initial",
        },
        {
          version_no: 2,
          wording: "The invoiced quantity exceeds the permitted quantity.",
          reason: "tightened wording",
        },
      ],
    },
  ],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ClaimsBoardPage", () => {
  test("loads the register on demand and links each claim to its dossier", async () => {
    const fetchMock = vi.fn(() => jsonResponse(CLAIMS));
    vi.stubGlobal("fetch", fetchMock);

    render(<ClaimsBoardPage />);

    expect(screen.getByText("The claim register is not loaded")).toBeDefined();
    expect(fetchMock).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));

    const link = await screen.findByTestId("claim-link-claim-1");
    expect(link.getAttribute("href")).toBe("/cases/case-1/claims/claim-1");
    expect(screen.getByText("Invoiced quantity exceeds permitted")).toBeDefined();
    expect(screen.getByText("ready_for_challenge")).toBeDefined();
    expect(screen.getAllByText("v2")).toHaveLength(2);
    expect(
      screen.getByText("The invoiced quantity exceeds the permitted quantity."),
    ).toBeDefined();
    expect(screen.getByText("reason: tightened wording")).toBeDefined();
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/cases/case-1/claims?workspace_id=ws-1",
      expect.objectContaining({ method: "GET" }),
    );
  });

  test("creates a claim with the frozen template payload and refreshes the register", async () => {
    const fetchMock = vi.fn((_url: string, init?: RequestInit) => {
      if ((init?.method ?? "GET").toUpperCase() === "POST") {
        return jsonResponse({ id: "claim-created" });
      }
      return jsonResponse({ items: [] });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<ClaimsBoardPage />);
    fireEvent.change(screen.getByLabelText("claim title"), {
      target: { value: "Quantity variance at M-04" },
    });
    fireEvent.click(screen.getByRole("button", { name: "New quantity-variance claim" }));

    await waitFor(() =>
      expect(screen.getByTestId("claims-message").textContent).toBe("created claim claim-created"),
    );

    const post = fetchMock.mock.calls.find(
      ([, init]) => (init?.method ?? "GET").toUpperCase() === "POST",
    );
    expect(post?.[0]).toBe("/api/v1/cases/case-1/claims?workspace_id=ws-1");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      template_key: "quantity-variance-v1",
      title: "Quantity variance at M-04",
      wording: "Neutral wording under review.",
      assertion: {
        line_item_ref: "LI-042",
        permitted_quantity: "1200 m",
        invoiced_quantity: "1260 m",
        unit: "m",
      },
      scope: "M-04 / LI-042",
    });
    expect(screen.getByText("No claims in this case yet")).toBeDefined();
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  test("shows a load failure without pretending the register is empty", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => jsonResponse({ code: "forbidden", detail: "no workspace membership" }, 403)),
    );

    render(<ClaimsBoardPage />);
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));

    await waitFor(() =>
      expect(screen.getByTestId("claims-message").textContent).toBe("load failed: 403"),
    );
    expect(screen.getByTestId("access-denied")).toBeDefined();
    expect(screen.getByText("The claim register is not loaded")).toBeDefined();
    expect(screen.queryByText("No claims in this case yet")).toBeNull();
  });
});
