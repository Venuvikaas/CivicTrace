import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ChallengePage from "./page";

vi.mock("../../../../components/viewer/DocumentViewer", () => ({
  DocumentViewer: ({ versionId }: { versionId: string }) => (
    <div data-testid="challenge-viewer" data-version-id={versionId} />
  ),
}));

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: "case-1" }),
}));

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

interface SetupOpts {
  gates?: string[];
  ready?: boolean;
  staleFreshness?: boolean;
  decideStatus?: number;
  decideCode?: string;
  missingSchema?: boolean;
  readinessError?: boolean;
  eligible?: number;
  freshnessError?: boolean;
  flatMetadata?: boolean;
}

function setup(opts: SetupOpts = {}) {
  const state = {
    claimState: "ready_for_challenge",
    decisions: [] as { id: string; review_type: string; decision: string; reviewer: string }[],
    alternatives: [] as { id: string; text: string; category: string; status: string; decided_by: string | null }[],
    disputes: [] as { id: string; statement: string; status: string; raised_by: string; resolution: string | null }[],
    snapshot: null as { id: string; status: string; version_no: number } | null,
    staleReasons: [] as string[],
    altN: 0,
    dspN: 0,
  };
  function reviewMetadata() {
    return { material_digest: opts.missingSchema ? null : "material-v1",
      snapshot_id: !opts.staleFreshness && state.snapshot && ["active", "decided"].includes(state.snapshot.status) ? state.snapshot.id : null,
      snapshot_status: state.snapshot?.status,
      quorum: { required: 2, eligible: opts.eligible ?? state.decisions.length, reviewers: opts.eligible === 0 ? [] : state.decisions.map((item) => item.reviewer) },
    };
  }
  const fetchMock = vi.fn(async (rawUrl: string, init?: RequestInit) => {
    const url = String(rawUrl);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    if (url.includes("/api/v1/cases/case-1/review-queue")) {
      return ok({
        claims: [{ id: "claim-1", title: "Claim one", state: state.claimState, version_no: 1 }],
        disputes: state.disputes.filter((d) => d.status === "open").map((d) => ({ id: d.id, claim_id: "claim-1", statement: d.statement })),
        alternatives: state.alternatives.filter((a) => ["proposed", "under_review"].includes(a.status)).map((a) => ({ id: a.id, claim_id: "claim-1", status: a.status })),
        snapshots: state.snapshot && state.snapshot.status === "active" ? [{ id: state.snapshot.id, claim_id: "claim-1", version_no: 1 }] : [],
      });
    }
    if (url.includes("/api/v1/claims/claim-1?")) {
      return ok({
        id: "claim-1",
        title: "Claim one",
        state: state.claimState,
        version_no: 1,
        versions: [{ id: "cv-1", version_no: 1, wording: "Neutral wording.", reason: "initial" }],
      });
    }
    // Second claim used only by the claim-switch race test.
    if (url.includes("/api/v1/claims/claim-2?")) {
      return ok({
        id: "claim-2",
        title: "Claim two",
        state: "evidence_gathering",
        version_no: 1,
        versions: [{ id: "cv-2", version_no: 1, wording: "Second wording.", reason: "seed" }],
      });
    }
    if (url.includes("/api/v1/claims/claim-2/readiness/full")) {
      return ok({ unmet_gates: [], ready: true });
    }
    if (url.includes("/api/v1/claims/claim-2/requirements")) {
      return ok({ items: [] });
    }
    if (url.includes("/api/v1/claims/claim-2/decisions")) return ok({ items: [] });
    if (url.includes("/api/v1/claims/claim-2/alternatives")) return ok({ items: [] });
    if (url.includes("/api/v1/claims/claim-2/disputes")) return ok({ items: [] });
    if (url.includes("/api/v1/claim-versions/cv-2/links")) return ok({ items: [] });
    if (url.includes("/api/v1/claims/claim-1/readiness/full")) {
      if (opts.readinessError) return err(503, "integrity_schema_required", "P1 schema required.");
      return ok({ unmet_gates: opts.gates ?? [], ready: opts.ready ?? true,
        ...(opts.flatMetadata ? reviewMetadata() : { review_status: reviewMetadata() }),
      });
    }
    if (url.includes("/api/v1/claims/claim-1/requirements")) {
      return ok({
        items: [{ id: "req-1", requirement_key: "invoice", expected_class: "invoice", required: true, coverage: { state: "present" } }],
      });
    }
    if (url.includes("/api/v1/claims/claim-1/decisions")) return ok({ items: state.decisions });
    if (url.includes("/api/v1/claims/claim-1/alternatives") && method === "GET") {
      return ok({ items: state.alternatives });
    }
    if (url.includes("/api/v1/claims/claim-1/alternatives") && method === "POST") {
      if (!String(body.text ?? "").trim()) return err(422, "invalid_alternative", "alternative needs text");
      state.altN += 1;
      state.alternatives.push({ id: `alt-${state.altN}`, text: body.text, category: body.category ?? "", status: "proposed", decided_by: null });
      return ok({ id: `alt-${state.altN}`, status: "proposed" }, 201);
    }
    const altDecide = url.match(/\/api\/v1\/alternatives\/(alt-\d+)\/decide/);
    if (altDecide && method === "POST") {
      const alt = state.alternatives.find((a) => a.id === altDecide[1]);
      if (!alt) return err(404, "not_found", "Not found.");
      if (!["rejected", "plausible", "unresolved"].includes(body.status)) {
        return err(422, "unsupported_type", `unknown alternative status ${body.status}`);
      }
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_decision", "alternative decisions require reasons");
      alt.status = body.status;
      alt.decided_by = "tester";
      return ok({ id: alt.id, status: alt.status });
    }
    if (url.includes("/api/v1/claims/claim-1/disputes") && method === "GET") {
      return ok({ items: state.disputes });
    }
    if (url.includes("/api/v1/claims/claim-1/disputes") && method === "POST") {
      if (!String(body.statement ?? "").trim()) return err(422, "invalid_dispute", "dispute needs a statement");
      state.dspN += 1;
      state.disputes.push({ id: `dsp-${state.dspN}`, statement: body.statement, status: "open", raised_by: "tester", resolution: null });
      return ok({ id: `dsp-${state.dspN}`, status: "open" }, 201);
    }
    const dspResolve = url.match(/\/api\/v1\/disputes\/(dsp-\d+)\/resolve/);
    if (dspResolve && method === "POST") {
      const dsp = state.disputes.find((d) => d.id === dspResolve[1]);
      if (!dsp) return err(404, "not_found", "Not found.");
      if (dsp.status !== "open") return err(422, "unsupported_type", `dispute already ${dsp.status}`);
      dsp.status = body.withdraw ? "withdrawn" : "resolved";
      dsp.resolution = body.resolution ?? "";
      return ok({ id: dsp.id, status: dsp.status });
    }
    if (url.includes("/api/v1/claim-versions/cv-1/links")) {
      return ok({
        items: [
          { id: "lnk-1", source_version_id: "sv-1", target_type: "region", target_id: "reg-1", role: "supports", status: "confirmed", visual_verified: true, reviewer: "r1" },
          { id: "lnk-2", source_version_id: "sv-1", target_type: "region", target_id: "reg-2", role: "contradicts", status: "proposed" },
        ],
      });
    }
    if (url.includes("/api/v1/regions/reg-1")) {
      return ok({ id: "reg-1", page_id: "page-1", confidence: 0.9, needs_visual_verification: false, normalized_text: "Invoiced 1260 m" });
    }
    if (url.includes("/api/v1/regions/reg-2")) {
      return ok({ id: "reg-2", page_id: "page-1", confidence: 0.4, needs_visual_verification: true, normalized_text: "faint stamp" });
    }
    if (url.includes("/api/v1/claims/claim-1/challenge/prepare") && method === "POST") {
      state.snapshot = { id: "snap-1", status: "active", version_no: 1 };
      return ok(state.snapshot);
    }
    if (url.includes("/api/v1/challenge/snap-1/freshness")) {
      if (opts.freshnessError) return err(503, "not_ready", "Freshness unavailable.");
      if (opts.staleFreshness) {
        return ok({ fresh: false, reasons: ["evidence set changed since freeze"], status: "superseded", review_status: reviewMetadata() });
      }
      const snapStatus = state.snapshot?.status ?? "active";
      const fresh = snapStatus === "active";
      return ok({
        fresh,
        reasons: fresh ? [] : state.staleReasons.length > 0 ? state.staleReasons : ["snapshot is no longer active"],
        status: snapStatus,
        ...(opts.flatMetadata ? reviewMetadata() : { review_status: reviewMetadata() }),
      });
    }
    if (url.includes("/api/v1/challenge/snap-1/decide") && method === "POST") {
      if (opts.decideStatus) {
        // Mirror the backend: a stale decision supersedes the snapshot.
        if (state.snapshot) state.snapshot.status = "superseded";
        state.staleReasons = ["evidence set changed since freeze"];
        return err(opts.decideStatus, opts.decideCode ?? "stale_snapshot", "material change invalidated review");
      }
      if (!["challenge_approved", "request_evidence"].includes(body.decision)) {
        return err(422, "unsupported_type", `unknown challenge decision ${body.decision}`);
      }
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_decision", "challenge decisions require reasons");
      if (state.snapshot) state.snapshot.status = body.decision === "challenge_approved" ? "decided" : "superseded";
      state.claimState = body.decision === "challenge_approved" ? "reviewed" : "evidence_gathering";
      state.decisions.push({ id: "dec-1", review_type: "challenge", decision: body.decision, reviewer: "tester" });
      return ok({ id: "dec-1", decision: body.decision });
    }
    if (url.includes("/api/v1/claims/claim-1/unresolved") && method === "POST") {
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_decision", "unresolved requires a reason");
      state.claimState = "unresolved";
      return ok({ id: "claim-1", state: "unresolved" });
    }
    if (url.includes("/api/v1/claim-versions/cv-1/wording-approval") && method === "POST") {
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_decision", "wording approval requires a reason");
      return ok({ id: "w-1", decision: "wording_approved" });
    }
    return err(404, "not_found", `unexpected ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<ChallengePage />);
  return { state, fetchMock };
}

async function loadClaimFromQueue(): Promise<void> {
  await screen.findByTestId("queue-claim-claim-1");
  fireEvent.click(screen.getByTestId("queue-open-claim-1"));
  await screen.findByTestId("challenge-claim");
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ChallengePage (T4)", () => {
  test("review queue renders and opens the claim context", async () => {
    setup();
    await loadClaimFromQueue();
    expect(screen.getByTestId("challenge-claim-title").textContent).toContain("Claim one");
    expect(screen.getByTestId("challenge-claim-meta").textContent).toContain("ready_for_challenge");
    expect(screen.getByTestId("readiness-state").textContent).toBe("ready for challenge");
    expect(screen.getByTestId("gates-clear")).toBeDefined();
    expect(screen.getByTestId("challenge-requirement-invoice")).toBeDefined();
  });

  test("unmet gates render explicitly", async () => {
    setup({ gates: ["no confirmed evidence links on the current version", "2 open dispute(s)"], ready: false });
    await loadClaimFromQueue();
    expect(screen.getByTestId("readiness-state").textContent).toBe("blocked");
    expect(screen.getByText("no confirmed evidence links on the current version")).toBeDefined();
    expect(screen.getByText("2 open dispute(s)")).toBeDefined();
  });

  test("flattened review metadata from the current checkout remains readable", async () => {
    setup({ flatMetadata: true });
    await loadClaimFromQueue();
    expect(screen.getByTestId("review-material-status").textContent).toContain("material-v1");
    await act(async () => { fireEvent.click(screen.getByTestId("snapshot-prepare")); });
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");
    expect(screen.getByTestId("snapshot-fresh").textContent).toBe("fresh");
  });

  test("preparation readiness is separate from server-owned material quorum and historical decisions", async () => {
    const { state } = setup({ eligible: 0 });
    state.decisions.push({ id: "legacy-decision", review_type: "challenge", decision: "challenge_approved", reviewer: "old-reviewer" });
    await loadClaimFromQueue();
    expect(screen.getByTestId("readiness-state").textContent).toBe("ready for challenge");
    expect(screen.getByTestId("review-quorum").textContent).toBe("Eligible distinct reviewers: 0 / 2 required");
    expect(screen.getByTestId("review-material-status").textContent).toContain("material-v1");
    expect(screen.getByTestId("review-material-status").textContent).toContain("none — stale or not prepared");
    expect(screen.getByTestId("decision-legacy-decision").textContent).toContain("old-reviewer");
    expect((screen.getByTestId("challenge-decide") as HTMLButtonElement).disabled).toBe(true);
  });

  test.each([{ missingSchema: true }, { readinessError: true }])("unavailable P1 review integrity preserves evidence browsing and blocks authority actions: %j", async (opts) => {
    setup(opts);
    await loadClaimFromQueue();
    expect(await screen.findByTestId("challenge-link-lnk-1")).toBeDefined();
    expect(screen.getByTestId("review-material-status").textContent).toContain("P1 material integrity unavailable / legacy");
    expect((screen.getByTestId("snapshot-prepare") as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId("wording-approve") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId("challenge-inspect-lnk-1"));
    expect(screen.getByTestId("challenge-viewer")).toBeDefined();
  });

  test("failed freshness check shows an error and cannot authorize a decision", async () => {
    setup({ freshnessError: true });
    await loadClaimFromQueue();
    await act(async () => { fireEvent.click(screen.getByTestId("snapshot-prepare")); });
    expect(screen.getByTestId("snapshot-fresh").textContent).toBe("unknown");
    expect(screen.getByText("not_ready: Freshness unavailable.")).toBeDefined();
    expect((screen.getByTestId("challenge-decide") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByTestId("decision-message")).toBeNull();
  });

  test("opening an existing current snapshot displays its server quorum without creating or deciding anything", async () => {
    const { state, fetchMock } = setup();
    state.snapshot = { id: "snap-1", status: "active", version_no: 1 };
    state.decisions.push({ id: "current-review", review_type: "challenge", decision: "challenge_approved", reviewer: "reviewer-two" });
    await loadClaimFromQueue();
    await waitFor(() => expect(screen.getByTestId("snapshot-fresh").textContent).toBe("fresh"));
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");
    expect(screen.getByTestId("review-quorum").textContent).toBe("Eligible distinct reviewers: 1 / 2 required");
    expect(screen.getByTestId("review-material-status").textContent).toContain("reviewer-two");
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(0);
  });

  test("a late challenge decision cannot display success against a different claim", async () => {
    const { fetchMock } = setup();
    await loadClaimFromQueue();
    await act(async () => { fireEvent.click(screen.getByTestId("snapshot-prepare")); });
    let release!: () => void;
    const pending = new Promise<void>((resolve) => { release = resolve; });
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.includes("/challenge/snap-1/decide")) await pending;
      return fetchMock(url, init);
    });
    fireEvent.change(screen.getByTestId("challenge-reason"), { target: { value: "Reviewed exact material" } });
    fireEvent.click(screen.getByTestId("challenge-decide"));
    fireEvent.change(screen.getByTestId("challenge-claim-id"), { target: { value: "claim-2" } });
    fireEvent.click(screen.getByTestId("challenge-load"));
    await screen.findByText("Claim two");
    await act(async () => { release(); });
    expect(screen.getByTestId("challenge-claim-title").textContent).toBe("Claim two");
    expect(screen.queryByTestId("decision-message")).toBeNull();
    expect(screen.queryByTestId("snapshot-identity")).toBeNull();
  });

  test("prepare freezes a snapshot with identity and freshness", async () => {
    setup();
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    expect(await screen.findByTestId("snapshot-identity")).toBeDefined();
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");
    expect(screen.getByTestId("snapshot-version").textContent).toBe("v1");
    expect(screen.getByTestId("snapshot-fresh").textContent).toBe("fresh");
    expect(screen.getByTestId("snapshot-message").textContent).toContain("frozen snapshot");
  });

  test("stale snapshot freshness is shown with reasons", async () => {
    setup({ staleFreshness: true });
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    await waitFor(() => expect(screen.getByTestId("snapshot-fresh").textContent).toBe("stale"));
    expect(screen.getByTestId("snapshot-stale-reason").textContent).toContain("evidence set changed since freeze");
  });

  test("challenge decision success refreshes authoritative state", async () => {
    setup();
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    await screen.findByTestId("snapshot-identity");
    fireEvent.change(screen.getByTestId("challenge-reason"), { target: { value: "evidence is sufficient" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("challenge-decide"));
    });
    expect(await screen.findByTestId("decision-message")).toBeDefined();
    expect(screen.getByTestId("decision-message").textContent).toContain("challenge_approved");
    await waitFor(() => expect(screen.getByTestId("challenge-claim-meta").textContent).toContain("reviewed"));
    expect(screen.getByTestId("decision-dec-1").textContent).toContain("challenge");
  });

  test("failed decision never looks successful", async () => {
    setup({ decideStatus: 422, decideCode: "stale_snapshot" });
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    await screen.findByTestId("snapshot-identity");
    fireEvent.change(screen.getByTestId("challenge-reason"), { target: { value: "evidence is sufficient" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("challenge-decide"));
    });
    await waitFor(() => expect(screen.getByText(/stale_snapshot/)).toBeDefined());
    expect(screen.queryByTestId("decision-message")).toBeNull();
  });

  test("403 decision renders access denied without success", async () => {
    setup({ decideStatus: 403, decideCode: "self_review" });
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    await screen.findByTestId("snapshot-identity");
    fireEvent.change(screen.getByTestId("challenge-reason"), { target: { value: "my own claim" } });
    fireEvent.change(screen.getByTestId("challenge-decision"), { target: { value: "request_evidence" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("challenge-decide"));
    });
    expect(await screen.findByTestId("access-denied")).toBeDefined();
    expect(screen.queryByTestId("decision-message")).toBeNull();
  });

  test("alternative creation and decision", async () => {
    setup();
    await loadClaimFromQueue();
    expect(screen.getByTestId("alternatives-empty")).toBeDefined();
    fireEvent.change(screen.getByTestId("alternative-text"), { target: { value: "Meter misread." } });
    fireEvent.change(screen.getByTestId("alternative-category"), { target: { value: "measurement" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("alternative-add"));
    });
    expect(await screen.findByTestId("alternative-alt-1")).toBeDefined();
    expect(screen.getByTestId("alternative-status-alt-1").textContent).toContain("proposed");
    fireEvent.change(screen.getByTestId("alternative-decide-alt-1"), { target: { value: "plausible" } });
    fireEvent.change(screen.getByTestId("alternative-reason-alt-1"), { target: { value: "consistent with logs" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("alternative-confirm-alt-1"));
    });
    await waitFor(() => expect(screen.getByTestId("alternative-status-alt-1").textContent).toContain("plausible"));
  });

  test("alternative decision failure keeps it undecided", async () => {
    setup();
    await loadClaimFromQueue();
    fireEvent.change(screen.getByTestId("alternative-text"), { target: { value: "Meter misread." } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("alternative-add"));
    });
    await screen.findByTestId("alternative-alt-1");
    // Empty reason: backend rejects with invalid_decision.
    await act(async () => {
      fireEvent.click(screen.getByTestId("alternative-confirm-alt-1"));
    });
    await waitFor(() => expect(screen.getByText(/invalid_decision/)).toBeDefined());
    expect(screen.getByTestId("alternative-status-alt-1").textContent).toContain("proposed");
    expect(screen.queryByTestId("alternative-message-alt-1")).toBeNull();
  });

  test("dispute creation and resolution", async () => {
    setup();
    await loadClaimFromQueue();
    expect(screen.getByTestId("disputes-empty")).toBeDefined();
    fireEvent.change(screen.getByTestId("dispute-statement"), { target: { value: "Scope is ambiguous." } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("dispute-open"));
    });
    expect(await screen.findByTestId("dispute-dsp-1")).toBeDefined();
    expect(screen.getByTestId("dispute-status-dsp-1").textContent).toContain("open");
    fireEvent.change(screen.getByTestId("dispute-resolution-dsp-1"), { target: { value: "scope clarified" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("dispute-resolve-dsp-1"));
    });
    await waitFor(() => expect(screen.getByTestId("dispute-status-dsp-1").textContent).toContain("resolved"));
  });

  test("side-by-side evidence shows provenance and contradictions", async () => {
    setup();
    await loadClaimFromQueue();
    expect(await screen.findByTestId("challenge-link-lnk-1")).toBeDefined();
    const supports = screen.getByTestId("challenge-link-lnk-1").textContent ?? "";
    expect(supports).toContain("supports");
    expect(supports).toContain("sv-1");
    expect(supports).toContain("0.9");
    const contra = screen.getByTestId("challenge-link-lnk-2").textContent ?? "";
    expect(contra).toContain("contradicts");
    expect(contra).toContain("contradictory evidence");
    expect(contra).toContain("low-confidence extraction");
    fireEvent.click(screen.getByTestId("challenge-inspect-lnk-1"));
    expect(await screen.findByTestId("challenge-viewer")).toBeDefined();
    expect(screen.getByTestId("challenge-viewer").getAttribute("data-version-id")).toBe("sv-1");
  });

  test("mark unresolved moves the claim", async () => {
    setup();
    await loadClaimFromQueue();
    fireEvent.change(screen.getByTestId("unresolved-reason"), { target: { value: "needs re-review" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("unresolved-mark"));
    });
    expect(await screen.findByTestId("unresolved-message")).toBeDefined();
    await waitFor(() => expect(screen.getByTestId("challenge-claim-meta").textContent).toContain("unresolved"));
  });

  test("wording approval records a decision", async () => {
    setup();
    await loadClaimFromQueue();
    fireEvent.change(screen.getByTestId("wording-reason"), { target: { value: "neutral wording" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("wording-approve"));
    });
    expect(await screen.findByTestId("wording-message")).toBeDefined();
    expect(screen.getByTestId("wording-message").textContent).toContain("wording_approved");
  });

  test("M1: snapshot survives a mutation and its authoritative refresh", async () => {
    const { fetchMock } = setup();
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    await screen.findByTestId("snapshot-identity");
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");

    // Defer the alternatives POST with a genuine gate: the frozen snapshot
    // must stay visible while the mutation is in flight and after the
    // authoritative context reload completes.
    let releasePost!: () => void;
    const postGate = new Promise<void>((resolve) => {
      releasePost = resolve;
    });
    const innerFetch = fetchMock;
    vi.stubGlobal(
      "fetch",
      (async (rawUrl: string, init?: RequestInit) => {
        if (
          String(rawUrl).includes("/claims/claim-1/alternatives") &&
          (init?.method ?? "GET").toUpperCase() === "POST"
        ) {
          await postGate;
        }
        return innerFetch(rawUrl, init);
      }) as unknown as typeof fetch,
    );
    fireEvent.change(screen.getByTestId("alternative-text"), { target: { value: "Meter misread." } });
    act(() => {
      fireEvent.click(screen.getByTestId("alternative-add"));
    });
    expect(screen.getByTestId("snapshot-identity")).toBeDefined();
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");
    await act(async () => {
      releasePost();
    });
    expect(await screen.findByTestId("alternative-message")).toBeDefined();
    await waitFor(() => expect(screen.getByTestId("alternative-alt-1")).toBeDefined());
    expect(screen.getByTestId("snapshot-identity")).toBeDefined();
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");
    expect(screen.getByTestId("snapshot-version").textContent).toBe("v1");
    expect(screen.getByTestId("snapshot-fresh").textContent).toBe("fresh");
  });

  test("M1: failed decision keeps the snapshot visible with authoritative stale state", async () => {
    setup({ decideStatus: 422, decideCode: "stale_snapshot" });
    await loadClaimFromQueue();
    await act(async () => {
      fireEvent.click(screen.getByTestId("snapshot-prepare"));
    });
    await screen.findByTestId("snapshot-identity");
    fireEvent.change(screen.getByTestId("challenge-reason"), { target: { value: "evidence is sufficient" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("challenge-decide"));
    });
    await waitFor(() => expect(screen.getByText(/stale_snapshot/)).toBeDefined());
    // The snapshot is NOT dropped: identity stays, and the authoritative
    // superseded state plus stale reason are shown instead.
    expect(screen.getByTestId("snapshot-identity")).toBeDefined();
    expect(screen.getByTestId("snapshot-id").textContent).toBe("snap-1");
    expect(screen.getByTestId("snapshot-status").textContent).toBe("superseded");
    expect(screen.getByTestId("snapshot-fresh").textContent).toBe("stale");
    expect(screen.getByTestId("snapshot-stale-reason").textContent).toContain(
      "evidence set changed since freeze",
    );
    expect(screen.queryByTestId("decision-message")).toBeNull();
  });

  test("M2: queue reloads authoritatively after a dispute mutation", async () => {
    setup();
    await loadClaimFromQueue();
    expect(screen.queryByTestId("queue-dispute-dsp-1")).toBeNull();
    fireEvent.change(screen.getByTestId("dispute-statement"), { target: { value: "Scope is ambiguous." } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("dispute-open"));
    });
    expect(await screen.findByTestId("dispute-message")).toBeDefined();
    // Queue reloaded without a page reload: the new open dispute appears.
    expect(await screen.findByTestId("queue-dispute-dsp-1")).toBeDefined();
    fireEvent.change(screen.getByTestId("dispute-resolution-dsp-1"), { target: { value: "scope clarified" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("dispute-resolve-dsp-1"));
    });
    await waitFor(() => expect(screen.getByTestId("dispute-status-dsp-1").textContent).toContain("resolved"));
    // Queue reloaded again: the resolved dispute is gone from Attention.
    await waitFor(() => expect(screen.queryByTestId("queue-dispute-dsp-1")).toBeNull());
  });

  test("M2: a stale queue response cannot overwrite a newer queue", async () => {
    const { fetchMock } = setup();
    await loadClaimFromQueue();
    // Gate every queue GET from here on: capture each response at call time
    // but deliver them out of order (newest first, stale last).
    const pending: Array<() => void> = [];
    let delivered = 0;
    vi.stubGlobal(
      "fetch",
      (async (rawUrl: string, init?: RequestInit) => {
        const isQueueGet =
          String(rawUrl).includes("/cases/case-1/review-queue") &&
          (init?.method ?? "GET").toUpperCase() === "GET";
        const response = await fetchMock(rawUrl, init);
        if (isQueueGet) {
          await new Promise<void>((resolve) => {
            pending.push(resolve);
          });
          delivered += 1;
        }
        return response;
      }) as unknown as typeof fetch,
    );
    // Mutation 1: open a dispute (queue reload #2 stays gated).
    fireEvent.change(screen.getByTestId("dispute-statement"), { target: { value: "Scope is ambiguous." } });
    act(() => {
      fireEvent.click(screen.getByTestId("dispute-open"));
    });
    await screen.findByTestId("dispute-dsp-1");
    // Mutation 2: resolve it (queue reload #3 stays gated).
    fireEvent.change(screen.getByTestId("dispute-resolution-dsp-1"), { target: { value: "scope clarified" } });
    act(() => {
      fireEvent.click(screen.getByTestId("dispute-resolve-dsp-1"));
    });
    await waitFor(() => expect(pending.length).toBe(2));
    // Deliver newest first, then the stale open-dispute payload. Both
    // responses must flow through (delivery proof) yet the stale one must
    // be dropped: the queue never shows the dispute as open.
    // (The per-row "resolved" confirmation renders inside the open-only
    // block, so queue state — not the row message — is the assertion here.)
    await act(async () => {
      pending[1]();
      pending[0]();
    });
    expect(delivered).toBe(2);
    expect(screen.queryByTestId("queue-dispute-dsp-1")).toBeNull();
  });

  test("BLOCKER: stale mutation refresh for claim A cannot overwrite claim B", async () => {
    const { fetchMock } = setup();
    await loadClaimFromQueue();
    expect(screen.getByTestId("challenge-claim-title").textContent).toBe("Claim one");

    // Start a claim-1 mutation and keep its POST unresolved behind a
    // genuine deferred gate.
    let releasePost!: () => void;
    const postGate = new Promise<void>((resolve) => {
      releasePost = resolve;
    });
    const innerFetch = fetchMock;
    vi.stubGlobal(
      "fetch",
      (async (rawUrl: string, init?: RequestInit) => {
        if (
          String(rawUrl).includes("/claims/claim-1/alternatives") &&
          (init?.method ?? "GET").toUpperCase() === "POST"
        ) {
          await postGate;
        }
        return innerFetch(rawUrl, init);
      }) as unknown as typeof fetch,
    );
    fireEvent.change(screen.getByTestId("alternative-text"), { target: { value: "Meter misread." } });
    act(() => {
      fireEvent.click(screen.getByTestId("alternative-add"));
    });

    // Switch to claim B while A's mutation is still in flight, and let B's
    // context resolve and render first.
    fireEvent.change(screen.getByTestId("challenge-claim-id"), { target: { value: "claim-2" } });
    fireEvent.click(screen.getByTestId("challenge-load"));
    expect(await screen.findByText("Claim two")).toBeDefined();
    expect(screen.getByTestId("challenge-claim-title").textContent).toBe("Claim two");

    // Resolve A's mutation: its POST succeeds, then its refreshAll("claim-1")
    // must be dropped because the active claim is claim-2.
    await act(async () => {
      releasePost();
    });
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringContaining("/claims/claim-1/alternatives"),
      expect.objectContaining({ method: "POST" }),
    );
    // B remains rendered: A's stale refresh did not overwrite it. This
    // proves the drop, not request ordering — A's refresh ran strictly last.
    expect(screen.getByTestId("challenge-claim-title").textContent).toBe("Claim two");
    expect(screen.getByTestId("challenge-wording").textContent).toContain("Second wording.");
    expect(screen.queryByTestId("alternative-alt-1")).toBeNull();
  });
});
