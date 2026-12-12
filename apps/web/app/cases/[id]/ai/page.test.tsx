import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import AIPage from "./page";

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: mockCaseId }),
}));

// Active case for the useCase mock; tests switch it to simulate navigation.
let mockCaseId = "case-1";

function ok<T>(body: T, status = 200): Promise<Response> {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response);
}

function err(status: number, code: string, detail: string): Promise<Response> {
  return Promise.resolve({
    ok: false,
    status,
    text: () => Promise.resolve(JSON.stringify({ code, detail })),
  } as Response);
}

const OPERATIONS = {
  items: [
    {
      operation: "candidate_evidence_link",
      modalities: ["text"],
      max_evidence: 10,
      egress_class: "local",
      timeout_ms: 60000,
      retries: 1,
      fallback: "manual_search",
      eval_task: "evidence_linking",
      acceptance: "precision_recall",
      model_allowlist: ["fake-assistant-v1"],
    },
    {
      operation: "contradiction_suggestion",
      modalities: ["text"],
      max_evidence: 20,
      egress_class: "local",
      timeout_ms: 60000,
      retries: 1,
      fallback: "manual_review",
      eval_task: "contradiction",
      acceptance: "precision_recall",
      model_allowlist: ["fake-assistant-v1"],
    },
  ],
};

const PROPOSAL = {
  id: "prop-1",
  operation: "candidate_evidence_link",
  model: "fake-assistant-v1",
  model_revision: "fake-asst-rev-001",
  runtime: "fake-runtime-v1",
  schema_version: "ai-op-v1",
  prompt_version: "prompts-v1",
  candidate_ids: ["reg-1"],
  routes: [],
  output: { links: [] },
  uncertainty: "medium",
  abstention_reason: "",
  tokens: 42,
  cost_estimate: null,
  latency_ms: 12,
  status: "proposed",
  failure_reasons: [],
  reviewer: null,
  contract: {},
};

interface SetupOpts {
  opsStatus?: number;
  proposals?: unknown[];
  proposeStatus?: number;
  proposeCode?: string;
  acceptStatus?: number;
  acceptCode?: string;
  dismissStatus?: number;
  authStatus?: number;
}

function setup(opts: SetupOpts = {}) {
  const proposals: unknown[] = opts.proposals ?? [{ ...PROPOSAL }];
  const fetchMock = vi.fn(async (rawUrl: string, init?: RequestInit) => {
    const url = String(rawUrl);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    if (url.includes("/api/v1/ai/operations")) {
      if (opts.opsStatus && opts.opsStatus >= 400) {
        return err(opts.opsStatus, "forbidden", "Access denied: the current principal lacks access.");
      }
      return ok(OPERATIONS);
    }
    if (url.includes("/api/v1/cases/case-1/ai/proposals")) return ok({ items: proposals });
    if (url.includes("/api/v1/cases/case-1/ai/propose") && method === "POST") {
      if (opts.authStatus) return err(opts.authStatus, "forbidden", "Access denied: the current principal lacks access.");
      if (opts.proposeStatus) return err(opts.proposeStatus, opts.proposeCode ?? "unknown_operation", "no operation nope");
      if (!body.operation) return err(422, "unknown_operation", "no operation ");
      const row = { ...PROPOSAL, id: `prop-${proposals.length + 1}`, status: "proposed", operation: body.operation };
      proposals.push(row);
      return ok(row);
    }
    const accept = url.match(/\/api\/v1\/ai\/proposals\/(prop-\d+)\/accept/);
    if (accept && method === "POST") {
      if (opts.authStatus) return err(opts.authStatus, "forbidden", "Access denied: the current principal lacks access.");
      const row = proposals.find((p) => (p as { id: string }).id === accept[1]) as Record<string, unknown> | undefined;
      if (!row) return err(404, "not_found", "Not found.");
      if (opts.acceptStatus) return err(opts.acceptStatus, "invalid_accept", "acceptance requires a reviewer reason");
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_accept", "acceptance requires a reviewer reason");
      row["status"] = "accepted";
      row["reviewer"] = "tester";
      return ok({ proposal_id: row["id"], status: "accepted", created: {} });
    }
    const dismiss = url.match(/\/api\/v1\/ai\/proposals\/(prop-\d+)\/dismiss/);
    if (dismiss && method === "POST") {
      const row = proposals.find((p) => (p as { id: string }).id === dismiss[1]) as Record<string, unknown> | undefined;
      if (!row) return err(404, "not_found", "Not found.");
      if (opts.dismissStatus) return err(opts.dismissStatus, "unsupported_type", "proposal is accepted");
      row["status"] = "rejected";
      row["reviewer"] = "tester";
      return ok({ id: row["id"], status: "rejected" });
    }
    return err(404, "not_found", `unexpected ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<AIPage />);
  return { fetchMock };
}

afterEach(() => {
  vi.unstubAllGlobals();
  mockCaseId = "case-1";
});

describe("AIPage (T5)", () => {
  test("operations render with backend-supplied metadata", async () => {
    setup();
    expect(await screen.findByTestId("ai-operation-candidate_evidence_link")).toBeDefined();
    const item = screen.getByTestId("ai-operation-candidate_evidence_link").textContent ?? "";
    expect(item).toContain("modalities: text");
    expect(item).toContain("egress: local");
    expect(item).toContain("fallback: manual_search");
    expect(item).toContain("fake-assistant-v1");
    expect(screen.getByTestId("ai-operation-contradiction_suggestion")).toBeDefined();
  });

  test("operations failure surfaces honestly without inventing state", async () => {
    setup({ opsStatus: 403 });
    expect(await screen.findByTestId("access-denied")).toBeDefined();
    expect(screen.queryByTestId("ai-operation-candidate_evidence_link")).toBeNull();
  });

  test("proposal renders full provenance and uncertainty", async () => {
    setup();
    expect(await screen.findByTestId("ai-proposal-prop-1")).toBeDefined();
    expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("proposed");
    const prov = screen.getByTestId("ai-proposal-provenance-prop-1").textContent ?? "";
    expect(prov).toContain("fake-assistant-v1");
    expect(prov).toContain("fake-asst-rev-001");
    expect(prov).toContain("fake-runtime-v1");
    expect(prov).toContain("prompts-v1");
    expect(screen.getByTestId("ai-proposal-uncertainty-prop-1").textContent).toContain("medium");
  });

  test("failed proposals show backend failure reasons", async () => {
    setup({
      proposals: [{ ...PROPOSAL, id: "prop-9", status: "failed", failure_reasons: ["model_unavailable"] }],
    });
    expect(await screen.findByTestId("ai-proposal-prop-9")).toBeDefined();
    expect(screen.getByTestId("ai-proposal-failures-prop-9").textContent).toContain("model_unavailable");
    expect(screen.queryByTestId("ai-accept-prop-9")).toBeNull();
    expect(screen.queryByTestId("ai-dismiss-prop-9")).toBeNull();
  });

  test("scan-only proposals direct the reviewer to case sources", async () => {
    setup({
      proposals: [{ ...PROPOSAL, id: "prop-scan", status: "failed", failure_reasons: ["scan_assisted_only"] }],
    });
    expect(await screen.findByText(/This selection needs scan review/)).toBeDefined();
    const link = screen.getByRole("link", { name: "Open case sources" });
    expect(link.getAttribute("href")).toMatch(/^\/cases\/[^/]+\/sources$/);
    expect(screen.queryByTestId("ai-accept-prop-scan")).toBeNull();
  });

  test("propose success refreshes the authoritative list", async () => {
    setup({ proposals: [] });
    await screen.findByTestId("ai-operation-select");
    fireEvent.change(screen.getByTestId("ai-operation-select"), { target: { value: "contradiction_suggestion" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-propose"));
    });
    expect(await screen.findByTestId("ai-propose-message")).toBeDefined();
    expect(await screen.findByTestId("ai-proposal-prop-1")).toBeDefined();
    expect(screen.getByTestId("ai-proposal-operation-prop-1").textContent).toBe("contradiction_suggestion");
  });

  test("propose failure shows the backend error and adds nothing", async () => {
    setup({ proposals: [], proposeStatus: 422, proposeCode: "unknown_operation" });
    await screen.findByTestId("ai-operation-select");
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-propose"));
    });
    await waitFor(() => expect(screen.getByText(/unknown_operation/)).toBeDefined());
    expect(screen.queryByTestId("ai-propose-message")).toBeNull();
    expect(screen.getByTestId("ai-proposals-empty")).toBeDefined();
  });

  test("accept success marks the proposal accepted", async () => {
    setup();
    await screen.findByTestId("ai-proposal-prop-1");
    fireEvent.change(screen.getByTestId("ai-reason-prop-1"), { target: { value: "looks correct" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
    });
    await waitFor(() => expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("accepted"));
    expect(screen.getByTestId("ai-message-prop-1").textContent).toContain("accepted");
  });

  test("failed accept never looks successful", async () => {
    setup({ acceptStatus: 422 });
    await screen.findByTestId("ai-proposal-prop-1");
    fireEvent.change(screen.getByTestId("ai-reason-prop-1"), { target: { value: "looks correct" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
    });
    await waitFor(() => expect(screen.getByText(/invalid_accept/)).toBeDefined());
    expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("proposed");
    expect(screen.queryByTestId("ai-message-prop-1")).toBeNull();
  });

  test("dismiss success marks the proposal rejected", async () => {
    setup();
    await screen.findByTestId("ai-proposal-prop-1");
    fireEvent.change(screen.getByTestId("ai-reason-prop-1"), { target: { value: "not useful" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-dismiss-prop-1"));
    });
    await waitFor(() => expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("rejected"));
    expect(screen.getByTestId("ai-message-prop-1").textContent).toContain("dismissed");
  });

  test("failed dismiss never looks successful", async () => {
    setup({ dismissStatus: 422 });
    await screen.findByTestId("ai-proposal-prop-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-dismiss-prop-1"));
    });
    await waitFor(() => expect(screen.getByText(/unsupported_type/)).toBeDefined());
    expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("proposed");
    expect(screen.queryByTestId("ai-message-prop-1")).toBeNull();
  });

  test("duplicate accept clicks send a single request", async () => {
    const { fetchMock } = setup();
    await screen.findByTestId("ai-proposal-prop-1");
    fireEvent.change(screen.getByTestId("ai-reason-prop-1"), { target: { value: "looks correct" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
    });
    await waitFor(() => expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("accepted"));
    const accepts = fetchMock.mock.calls.filter(([url, init]) =>
      String(url).includes("/accept") && (init as RequestInit)?.method === "POST",
    );
    expect(accepts.length).toBe(1);
  });

  test("401 on proposals renders the sign-in prompt", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (rawUrl: string) => {
        const url = String(rawUrl);
        if (url.includes("/api/v1/ai/operations")) return ok(OPERATIONS);
        return err(401, "unauthorized", "Authentication is required.");
      }),
    );
    render(<AIPage />);
    expect(await screen.findByTestId("unauthorized")).toBeDefined();
  });

  test("403 accept renders access denied without success", async () => {
    setup({ authStatus: 403 });
    await screen.findByTestId("ai-proposal-prop-1");
    fireEvent.change(screen.getByTestId("ai-reason-prop-1"), { target: { value: "looks correct" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
    });
    expect(await screen.findByTestId("access-denied")).toBeDefined();
    expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("proposed");
    expect(screen.queryByTestId("ai-message-prop-1")).toBeNull();
  });

  test("MED-1: invalid payload JSON does not brick the propose form", async () => {
    const { fetchMock } = setup({ proposals: [] });
    await screen.findByTestId("ai-operation-select");
    fireEvent.change(screen.getByTestId("ai-payload"), { target: { value: "{not json" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-propose"));
    });
    await waitFor(() => expect(screen.getByText(/invalid_payload/)).toBeDefined());
    const proposePosts = () =>
      fetchMock.mock.calls.filter(
        ([url, init]) =>
          String(url).includes("/ai/propose") && (init as RequestInit)?.method === "POST",
      );
    expect(proposePosts().length).toBe(0);
    // Fix the JSON and retry: the guard was never claimed, so this succeeds.
    fireEvent.change(screen.getByTestId("ai-payload"), { target: { value: "{}" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-propose"));
    });
    expect(await screen.findByTestId("ai-propose-message")).toBeDefined();
    expect(proposePosts().length).toBe(1);
  });

  test("MED-2: invalid extra JSON does not brick the proposal row", async () => {
    const { fetchMock } = setup();
    await screen.findByTestId("ai-proposal-prop-1");
    fireEvent.change(screen.getByTestId("ai-reason-prop-1"), { target: { value: "looks correct" } });
    fireEvent.change(screen.getByTestId("ai-extra-prop-1"), { target: { value: "{bad" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
    });
    await waitFor(() => expect(screen.getByText(/invalid_extra/)).toBeDefined());
    const acceptPosts = () =>
      fetchMock.mock.calls.filter(
        ([url, init]) =>
          String(url).includes("/accept") && (init as RequestInit)?.method === "POST",
      );
    expect(acceptPosts().length).toBe(0);
    // Fix the JSON and retry: exactly one accept POST, success shown.
    fireEvent.change(screen.getByTestId("ai-extra-prop-1"), { target: { value: "{}" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("ai-accept-prop-1"));
    });
    await waitFor(() => expect(screen.getByTestId("ai-proposal-status-prop-1").textContent).toBe("accepted"));
    expect(acceptPosts().length).toBe(1);
    expect(screen.getByTestId("ai-message-prop-1").textContent).toContain("accepted");
  });

  test("MED-3: stale case-A proposals cannot overwrite case B", async () => {
    const byCase: Record<string, unknown[]> = {
      "case-1": [{ ...PROPOSAL, id: "prop-A", operation: "candidate_evidence_link" }],
      "case-2": [{ ...PROPOSAL, id: "prop-B", operation: "contradiction_suggestion" }],
    };
    const caseFetch = vi.fn(async (rawUrl: string, init?: RequestInit) => {
      const url = String(rawUrl);
      const match = url.match(/\/api\/v1\/cases\/([^/?]+)\/ai\/proposals/);
      if (match && (init?.method ?? "GET").toUpperCase() === "GET") {
        return ok({ items: byCase[match[1]] ?? [] });
      }
      if (url.includes("/api/v1/ai/operations")) return ok(OPERATIONS);
      return err(404, "not_found", `unexpected ${url}`);
    });
    // Hold case A's proposals request behind a genuine deferred gate.
    let releaseA!: () => void;
    const gateA = new Promise<void>((resolve) => {
      releaseA = resolve;
    });
    vi.stubGlobal(
      "fetch",
      (async (rawUrl: string, init?: RequestInit) => {
        if (
          String(rawUrl).includes("/cases/case-1/ai/proposals") &&
          (init?.method ?? "GET").toUpperCase() === "GET"
        ) {
          await gateA;
        }
        return caseFetch(rawUrl, init);
      }) as unknown as typeof fetch,
    );
    mockCaseId = "case-1";
    const { rerender } = render(<AIPage />);
    // Switch to case B while A's request is still held: B loads immediately.
    mockCaseId = "case-2";
    rerender(<AIPage />);
    // B resolves first and renders while A is still pending.
    expect(await screen.findByTestId("ai-proposal-prop-B")).toBeDefined();
    expect(screen.queryByTestId("ai-proposal-prop-A")).toBeNull();
    // Resolve A late: its response must be dropped, not merely lose a race —
    // A ran strictly last here, so ordering alone cannot explain the result.
    await act(async () => {
      releaseA();
    });
    expect(screen.getByTestId("ai-proposal-prop-B")).toBeDefined();
    expect(screen.queryByTestId("ai-proposal-prop-A")).toBeNull();
    expect(screen.queryByTestId("api-error")).toBeNull();
  });
});
