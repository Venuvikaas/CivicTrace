import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ReconcilePage from "./page";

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

describe("ReconcilePage", () => {
  test("submits the fixed recipe and shows deterministic output separately", async () => {
    const fetchMock = vi.fn(async (_rawUrl: string, _init?: RequestInit) =>
      jsonResponse({
        state: "complete",
        outputs: { delta: "60", delta_unit: "m", exceeds_tolerance: true },
      }),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<ReconcilePage />);
    fireEvent.change(screen.getByLabelText("claim id"), { target: { value: "claim-1" } });
    fireEvent.change(screen.getByLabelText("claim version id"), {
      target: { value: "cv-1" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));

    await waitFor(() =>
      expect(screen.getByTestId("reconcile-message").textContent).toBe(
        "complete: delta 60 m, exceeds=true",
      ),
    );

    const output = screen.getByTestId("reconcile-output");
    expect(within(output).getByText("complete")).toBeDefined();
    expect(screen.getByTestId("reconcile-delta").textContent).toBe("60 m");
    expect(within(output).getByText("exceeds tolerance: true")).toBeDefined();

    expect(screen.getByText("fixture tolerance 10 m absolute")).toBeDefined();
    expect(screen.getByText("absolute 10")).toBeDefined();
    expect(screen.getByText("ROUND_HALF_UP")).toBeDefined();
    expect(screen.getAllByText("Not supplied")).toHaveLength(2);

    const [url, init] = fetchMock.mock.calls[0];
    expect(String(url)).toBe("/api/v1/cases/case-1/computations?workspace_id=ws-1");
    expect(init?.method).toBe("POST");
    expect(JSON.parse(String(init?.body))).toEqual({
      recipe_key: "quantity_permitted_vs_invoiced",
      claim_id: "claim-1",
      claim_version_id: "cv-1",
      tolerance: {
        absolute: "10",
        precedence: "absolute_first",
        rounding: "ROUND_HALF_UP",
      },
      assumptions: ["fixture tolerance 10 m absolute"],
      inputs: {
        permitted: {
          raw: "1200 m",
          source_version_id: "",
          target_type: "table_cell",
          target_id: "",
          verification: "manual",
          reviewer: "reviewer",
        },
        invoiced: {
          raw: "1260 m",
          source_version_id: "",
          target_type: "table_cell",
          target_id: "",
          verification: "manual",
          reviewer: "reviewer",
        },
      },
    });
  });

  test("keeps the existing rejection message and clears stale output", async () => {
    const fetchMock = vi.fn(async (_rawUrl: string, _init?: RequestInit) =>
      jsonResponse(
        {
          code: "validation_error",
          detail: "Permitted quantity could not be parsed.",
        },
        422,
      ),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<ReconcilePage />);
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));

    await waitFor(() =>
      expect(screen.getByTestId("reconcile-message").textContent).toBe(
        "rejected: validation_error Permitted quantity could not be parsed.",
      ),
    );
    expect(screen.getByTestId("api-error")).toBeDefined();
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    expect(screen.getByText("No computation output was returned.")).toBeDefined();
  });
});
