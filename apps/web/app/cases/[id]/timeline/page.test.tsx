import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import TimelinePage from "./page";

const caseContext = vi.hoisted(() => ({
  workspaceId: "0193a002-0000-7000-8000-000000000001",
  caseId: "0193a002-0000-7000-8000-000000000002",
}));

vi.mock("../../../../lib/workspace-context", () => ({ useCase: () => caseContext }));

const workspaceId = caseContext.workspaceId;
const caseId = caseContext.caseId;
const contracts = [
  {
    id: "0193a002-0000-7000-8000-000000000003",
    identifier: "CTR-9",
    title: "Drainage works",
    status: "active",
  },
  {
    id: "0193a002-0000-7000-8000-000000000004",
    identifier: "CTR-10",
    title: "Road works",
    status: "draft",
  },
];
const timeline = {
  contract: { id: contracts[0].id, identifier: contracts[0].identifier },
  documents: [
    { id: "doc-b", source_version_id: "ver-bbbbbbbb", role: "amendment", asserted_effective_date: "2025-02-01" },
    { id: "doc-a", source_version_id: "ver-aaaaaaaa", role: "original", asserted_effective_date: "" },
  ],
  clauses: [
    { id: "clause-1", clause_ref: "BOQ-7", line_item_ref: "LI-042", asserted_value: "1200 m", milestone: "M-04" },
  ],
  relationships: [
    {
      id: "rel-1", earlier: "ver-aaaaaaaa", later: "ver-bbbbbbbb", status: "proposed", confidence: "exact",
      applicability: { line_item: "LI-042", milestone: "M-04" },
    },
  ],
  decisions: [
    { id: "decision-1", status: "stale", selected: "ver-aaaaaaaa", scope: "LI-042 permitted quantity" },
    { id: "decision-2", status: "ambiguous", selected: "", scope: "M-05 quantity" },
    { id: "decision-3", status: "confirmed", selected: "ver-invoice", scope: "Invoiced quantity" },
  ],
};
const otherTimeline = {
  contract: { id: contracts[1].id, identifier: contracts[1].identifier },
  documents: [{ id: "doc-c", source_version_id: "ver-cccccccc", role: "original", asserted_effective_date: "2024-01-01" }],
  clauses: [],
  relationships: [],
  decisions: [],
};

function jsonResponse<T>(body: T, status = 200): Response {
  return { ok: status < 400, status, text: () => Promise.resolve(JSON.stringify(body)) } as Response;
}

function mockTimelines(secondResponse = () => Promise.resolve(jsonResponse(otherTimeline))) {
  const fetchMock = vi.fn(async (rawUrl: string, _init?: RequestInit) => {
    void _init; // Retain the typed request argument for method assertions below.
    const url = String(rawUrl);
    if (url === `/api/v1/cases/${caseContext.caseId}/contracts?workspace_id=${caseContext.workspaceId}`) {
      return jsonResponse({ items: contracts });
    }
    if (url === `/api/v1/contracts/${contracts[0].id}/timeline?workspace_id=${caseContext.workspaceId}`) {
      return jsonResponse(timeline);
    }
    if (url === `/api/v1/contracts/${contracts[1].id}/timeline?workspace_id=${caseContext.workspaceId}`) {
      return secondResponse();
    }
    return jsonResponse({ code: "not_found", detail: url }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

beforeEach(() => {
  caseContext.workspaceId = workspaceId;
  caseContext.caseId = caseId;
});

afterEach(() => { vi.unstubAllGlobals(); });

describe("TimelinePage", () => {
  test("auto-loads an actual case contract, preserves API assertion order and unknown dates, and keeps proposals distinct from decisions", async () => {
    const fetchMock = mockTimelines();
    render(<TimelinePage />);
    await screen.findByTestId("timeline-document-doc-b");
    expect((screen.getByRole("combobox", { name: "Contract" }) as HTMLSelectElement).value).toBe(contracts[0].id);
    expect(screen.getByRole("option", { name: "CTR-9 — Drainage works (active)" })).toBeDefined();
    expect(screen.getByTestId("timeline-message").textContent).toBe(
      `case ${caseId}: 2 version(s), 1 relationship(s)`,
    );

    const records = screen.getAllByTestId(/timeline-document-/);
    expect(records.map((record) => record.getAttribute("data-testid"))).toEqual([
      "timeline-document-doc-b", "timeline-document-doc-a",
    ]);
    expect(within(records[0]).getByText(/\[amendment\] ver-bbbb — effective 2025-02-01/)).toBeDefined();
    expect(within(records[1]).getByText(/\[original\] ver-aaaa — effective unknown/)).toBeDefined();
    expect(within(records[1]).getByText("unknown date")).toBeDefined();
    expect(screen.getByText("Contract CTR-9")).toBeDefined();

    const relationships = within(screen.getByTestId("timeline-relationships"));
    expect(relationships.getByText("proposed")).toBeDefined();
    expect(relationships.getByText("confidence: exact")).toBeDefined();
    expect(relationships.getByText(JSON.stringify(timeline.relationships[0].applicability))).toBeDefined();
    expect(relationships.getByText(/Proposed relationship — requires human review/)).toBeDefined();
    expect(relationships.queryByText("confirmed")).toBeNull();
    expect(within(screen.getByTestId("timeline-clauses")).getByText("Asserted value: 1200 m")).toBeDefined();
    const decisions = within(screen.getByTestId("timeline-decisions"));
    expect(decisions.getByText("stale")).toBeDefined();
    expect(decisions.getByText("ambiguous")).toBeDefined();
    expect(decisions.getByText("confirmed")).toBeDefined();
    expect(decisions.getByText("Selected source version: No source selected")).toBeDefined();
    expect(decisions.getByText("Scope: LI-042 permitted quantity")).toBeDefined();

    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      `/api/v1/cases/${caseId}/contracts?workspace_id=${workspaceId}`,
      `/api/v1/contracts/${contracts[0].id}/timeline?workspace_id=${workspaceId}`,
    ]);
    expect(fetchMock.mock.calls.every(([, init]) => init?.method === "GET")).toBe(true);
    expect(screen.queryByRole("button", { name: /confirm/i })).toBeNull();
  });

  test("selects and reloads only real returned contract IDs with the current workspace context", async () => {
    caseContext.workspaceId = "0193b002-0000-7000-8000-000000000001";
    caseContext.caseId = "0193b002-0000-7000-8000-000000000002";
    const fetchMock = mockTimelines();
    render(<TimelinePage />);
    await screen.findByTestId("timeline-document-doc-b");
    fireEvent.change(screen.getByRole("combobox", { name: "Contract" }), { target: { value: contracts[1].id } });
    await screen.findByTestId("timeline-document-doc-c");
    expect(screen.queryByTestId("timeline-document-doc-b")).toBeNull();
    expect(screen.getByText("Contract CTR-10")).toBeDefined();
    expect(screen.getByText("draft")).toBeDefined();
    expect(fetchMock.mock.calls[2][0]).toBe(`/api/v1/contracts/${contracts[1].id}/timeline?workspace_id=${caseContext.workspaceId}`);
    fireEvent.click(screen.getByRole("button", { name: "Load timeline" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
    await screen.findByTestId("timeline-document-doc-c");
    expect(fetchMock.mock.calls[3][0]).toBe(fetchMock.mock.calls[2][0]);

    fireEvent.change(screen.getByRole("combobox", { name: "Contract" }), { target: { value: "unreturned-contract" } });
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect((screen.getByRole("combobox", { name: "Contract" }) as HTMLSelectElement).value).toBe(contracts[1].id);
  });

  test("an empty contract list shows the no-contract state without a timeline request", async () => {
    const fetchMock = vi.fn(async () => jsonResponse({ items: [] }));
    vi.stubGlobal("fetch", fetchMock);
    render(<TimelinePage />);
    await screen.findByTestId("timeline-no-contracts");
    const button = screen.getByRole("button", { name: "Load timeline" }) as HTMLButtonElement;
    expect(button.disabled).toBe(true);
    fireEvent.click(button);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(screen.queryByTestId(/timeline-document-/)).toBeNull();
    expect(screen.queryByText("No version records returned for this contract.")).toBeNull();
    expect(screen.queryByTestId("api-error")).toBeNull();
  });

  test.each([503, 403])("a contract-list HTTP %s shows the API failure without fake empty success", async (status) => {
    const fetchMock = vi.fn(async () => jsonResponse({ code: "contracts_unavailable", detail: "Contracts cannot be read." }, status));
    vi.stubGlobal("fetch", fetchMock);
    render(<TimelinePage />);
    await screen.findByTestId(status === 403 ? "access-denied" : "api-error");
    expect(screen.getByText(/Contracts cannot be read\./)).toBeDefined();
    expect(screen.getByTestId("timeline-message").textContent).toBe(`load failed: ${status}`);
    expect(screen.queryByTestId("timeline-no-contracts")).toBeNull();
    expect(screen.queryByText("No version records returned for this contract.")).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  test("a contract-list network failure shows ApiErrorView instead of an empty case", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("Connection refused"); }));
    render(<TimelinePage />);
    await screen.findByTestId("network-error");
    expect(screen.getByText("Network request failed.")).toBeDefined();
    expect(screen.queryByText(/Connection refused/)).toBeNull();
    expect(screen.queryByTestId("timeline-no-contracts")).toBeNull();
  });

  test("timeline failure after switching contracts removes stale records and preserves the failure message", async () => {
    const fetchMock = mockTimelines(() => Promise.resolve(jsonResponse({ code: "not_found", detail: "No timeline available." }, 404)));
    render(<TimelinePage />);
    await screen.findByTestId("timeline-document-doc-b");
    fireEvent.change(screen.getByRole("combobox", { name: "Contract" }), { target: { value: contracts[1].id } });
    await screen.findByTestId("api-error");
    expect(screen.getByTestId("timeline-message").textContent).toBe("load failed: 404");
    expect(screen.getByText(/No timeline available\./)).toBeDefined();
    expect(screen.queryByTestId(/timeline-document-/)).toBeNull();
    expect(screen.queryByTestId("timeline-relationships")).toBeNull();
    expect(screen.queryByTestId("timeline-decisions")).toBeNull();
    expect(screen.queryByText("No version records returned for this contract.")).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  test("a late timeline response cannot overwrite the currently selected contract", async () => {
    let resolveOther!: (response: Response) => void;
    const fetchMock = mockTimelines(() => new Promise<Response>((resolve) => { resolveOther = resolve; }));
    render(<TimelinePage />);
    await screen.findByTestId("timeline-document-doc-b");
    const select = screen.getByRole("combobox", { name: "Contract" });
    fireEvent.change(select, { target: { value: contracts[1].id } });
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(3));
    expect((screen.getByRole("button", { name: "Load timeline" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(select, { target: { value: contracts[0].id } });
    await screen.findByTestId("timeline-document-doc-b");
    await act(async () => { resolveOther(jsonResponse(otherTimeline)); });
    expect(screen.getByText("Contract CTR-9")).toBeDefined();
    expect(screen.queryByTestId("timeline-document-doc-c")).toBeNull();
  });

  test("switching case clears the previous contracts and reloads the current scope", async () => {
    const fetchMock = mockTimelines();
    const view = render(<TimelinePage />);
    await screen.findByTestId("timeline-document-doc-b");
    fetchMock.mockImplementation(async () => jsonResponse({ items: [] }));
    caseContext.caseId = "0193c002-0000-7000-8000-000000000002";
    view.rerender(<TimelinePage />);
    expect(screen.queryByTestId("timeline-document-doc-b")).toBeNull();
    await screen.findByTestId("timeline-no-contracts");
    expect(fetchMock.mock.calls[2][0]).toBe(`/api/v1/cases/${caseContext.caseId}/contracts?workspace_id=${workspaceId}`);
  });
});
