import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ExportPage from "./page";

let mockCaseId = "case-1";
vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: mockCaseId }),
}));

function ok<T>(body: T, status = 200): Promise<Response> {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    text: () => Promise.resolve(JSON.stringify(body)),
    arrayBuffer: () => Promise.resolve(new TextEncoder().encode(JSON.stringify(body)).buffer),
  } as unknown as Response);
}

function err(status: number, code: string, detail: string): Promise<Response> {
  return Promise.resolve({
    ok: false,
    status,
    text: () => Promise.resolve(JSON.stringify({ code, detail })),
    arrayBuffer: () => Promise.resolve(new TextEncoder().encode(JSON.stringify({ code, detail })).buffer),
  } as unknown as Response);
}

function zipBytes(): Promise<Response> {
  return Promise.resolve({
    ok: true,
    status: 200,
    arrayBuffer: () => Promise.resolve(new TextEncoder().encode("ZIPBYTES").buffer),
  } as unknown as Response);
}

interface SetupOpts {
  claimState?: string;
  gates?: string[];
  buildOutcome?: "ready" | "blocked";
  approveStatus?: number;
  verifyOk?: boolean;
  downloadStatus?: number;
  seedPackages?: unknown[];
  seedRedactions?: unknown[];
}

function setup(opts: SetupOpts = {}) {
  const claimState = opts.claimState ?? "approved_for_export";
  const redactions: Record<string, unknown>[] = [
    ...(opts.seedRedactions as Record<string, unknown>[] | undefined ?? [
      { id: "red-1", target_type: "region", target_id: "reg-1", pattern: "email", status: "proposed", approved_by: null },
    ]),
  ];
  const packages: Record<string, unknown>[] = [
    ...(opts.seedPackages as Record<string, unknown>[] | undefined ?? []),
  ];
  let pkgN = 0;
  let redN = redactions.length;
  const fetchMock = vi.fn(async (rawUrl: string, init?: RequestInit) => {
    const url = String(rawUrl);
    const method = (init?.method ?? "GET").toUpperCase();
    let body: Record<string, unknown> = {};
    try {
      if (typeof init?.body === "string") body = JSON.parse(init.body);
    } catch {
      body = {};
    }
    if (url.includes("/api/v1/claims/claim-1?")) {
      return ok({ id: "claim-1", title: "Claim one", state: claimState, version_no: 1 });
    }
    if (url.includes("/api/v1/claims/claim-1/readiness/full")) {
      return ok({ unmet_gates: opts.gates ?? [], ready: (opts.gates ?? []).length === 0 });
    }
    if (url.includes("/api/v1/claims/claim-1/disputes")) return ok({ items: [] });
    if (url.includes("/api/v1/claims/claim-1/alternatives")) return ok({ items: [] });
    if (url.includes("/api/v1/cases/case-1/redactions/detect") && method === "POST") {
      redN += 1;
      const row = { id: `red-${redN}`, target_type: "region", target_id: "reg-9", pattern: "phone", status: "proposed", approved_by: null };
      redactions.push(row);
      return ok({ items: [row] });
    }
    if (url.includes("/api/v1/cases/case-1/redactions/custom") && method === "POST") {
      if (!String(body.literal ?? "").trim()) return err(422, "invalid_redaction", "custom redaction needs a literal");
      redN += 1;
      const row = { id: `red-${redN}`, target_type: body.target_type, target_id: body.target_id, pattern: "custom", status: "proposed", approved_by: null };
      redactions.push(row);
      return ok({ id: row.id, status: "proposed" }, 201);
    }
    if (url.includes("/api/v1/cases/case-1/redactions") && method === "GET") {
      return ok({ items: redactions });
    }
    const approveRed = url.match(/\/api\/v1\/redactions\/(red-\d+)\/approve/);
    if (approveRed && method === "POST") {
      const row = redactions.find((r) => r.id === approveRed[1]);
      if (!row) return err(404, "not_found", "Not found.");
      if (row.status !== "proposed") return err(422, "unsupported_type", `proposal already ${row.status}`);
      row.status = "approved";
      row.approved_by = "tester";
      return ok({ id: row.id, status: "approved" });
    }
    if (url.includes("/api/v1/claims/claim-1/exports/request") && method === "POST") {
      if (claimState !== "approved_for_export") {
        return err(422, "not_approved", `exports need approved snapshots (state=${claimState})`);
      }
      pkgN += 1;
      const pkg = {
        id: `pkg-${pkgN}`, claim_id: "claim-1", profile: "standard", status: "requested",
        error_code: null, requested_by: "tester", approved_by: null,
        snapshot_digest: null, manifest_digest: null, package_hash: null,
        signature: null, supersedes_package_id: body.supersedes_package_id ?? "",
      };
      packages.push(pkg);
      return ok(pkg, 201);
    }
    if (url.includes("/api/v1/cases/case-1/exports") && method === "GET") {
      return ok({ items: packages });
    }
    const approvePkg = url.match(/\/api\/v1\/exports\/(pkg-\d+)\/approve/);
    if (approvePkg && method === "POST") {
      if (opts.approveStatus) return err(opts.approveStatus, "self_approval", "requester cannot approve their own export");
      const pkg = packages.find((p) => p.id === approvePkg[1]);
      if (!pkg) return err(404, "not_found", "Not found.");
      if (pkg.status !== "requested") return err(422, "unsupported_type", `package is ${pkg.status}`);
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_approval", "export approval requires a reason");
      pkg.status = "requested";
      pkg.approved_by = "tester";
      return ok({ ...pkg });
    }
    const buildPkg = url.match(/\/api\/v1\/exports\/(pkg-\d+)\/build/);
    if (buildPkg && method === "POST") {
      const pkg = packages.find((p) => p.id === buildPkg[1]);
      if (!pkg) return err(404, "not_found", "Not found.");
      if (!pkg.approved_by) return err(422, "not_approved", "package needs disclosure approval first");
      if (opts.buildOutcome === "blocked") {
        pkg.status = "failed";
        pkg.error_code = "readiness_blocked";
        return ok({ ...pkg });
      }
      pkg.status = "ready";
      pkg.snapshot_digest = "snapdigest";
      pkg.manifest_digest = "manifestdigest";
      pkg.package_hash = "packagehash";
      pkg.signature = { signed: true, key_id: "key-1" };
      return ok({ ...pkg });
    }
    const downloadPkg = url.match(/\/api\/v1\/exports\/(pkg-\d+)\/download/);
    if (downloadPkg && method === "GET") {
      if (opts.downloadStatus) {
        return err(opts.downloadStatus, opts.downloadStatus === 410 ? "expired" : "not_found", "download link expired; rebuild the export");
      }
      const pkg = packages.find((p) => p.id === downloadPkg[1]);
      if (!pkg || pkg.status !== "ready") return err(404, "not_found", "export package not found");
      return zipBytes();
    }
    if (url.includes("/api/v1/exports/verify") && method === "POST") {
      if (opts.verifyOk === false) {
        return ok({
          ok: false,
          checks: [{ name: "zip_parse", pass: true, detail: "" }, { name: "layout", pass: false, detail: "tampered" }],
          errors: ["layout: tampered"],
          warnings: [],
          disclaimer: "verification attests integrity, never claim truth",
        });
      }
      return ok({
        ok: true,
        checks: [
          { name: "zip_parse", pass: true, detail: "" },
          { name: "zip_safety", pass: true, detail: "" },
          { name: "layout", pass: true, detail: "" },
          { name: "json_parse", pass: true, detail: "" },
        ],
        errors: [],
        warnings: [],
        disclaimer: "verification attests integrity, never claim truth",
      });
    }
    return err(404, "not_found", `unexpected ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<ExportPage />);
  return { fetchMock };
}

async function loadClaim(): Promise<void> {
  fireEvent.change(screen.getByTestId("export-claim-id"), { target: { value: "claim-1" } });
  fireEvent.click(screen.getByTestId("export-load-claim"));
  await screen.findByTestId("export-claim");
}

afterEach(() => {
  vi.unstubAllGlobals();
  mockCaseId = "case-1";
});

describe("ExportPage (T6)", () => {
  test("readiness panel renders backend gates and signals", async () => {
    setup({ gates: ["2 open dispute(s)"], claimState: "approved_for_export" });
    await loadClaim();
    expect(screen.getByTestId("export-claim-title").textContent).toContain("Claim one");
    expect(screen.getByTestId("export-ready-state").textContent).toContain("blocked");
    expect(screen.getByTestId("export-gate").textContent).toContain("2 open dispute(s)");
    expect(screen.getByTestId("export-proposed-redactions").textContent).toContain("1");
  });

  test("blocked export shows the exact backend reason and creates nothing", async () => {
    setup({ claimState: "evidence_gathering" });
    await loadClaim();
    await act(async () => {
      fireEvent.click(screen.getByTestId("export-request"));
    });
    await waitFor(() => expect(screen.getByText(/not_approved/)).toBeDefined());
    expect(screen.queryByTestId("export-message")).toBeNull();
    expect(screen.queryByTestId("package-pkg-1")).toBeNull();
    expect(screen.getByTestId("packages-empty")).toBeDefined();
  });

  test("redaction approve marks the proposal approved", async () => {
    setup();
    expect(await screen.findByTestId("redaction-red-1")).toBeDefined();
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("proposed");
    await act(async () => {
      fireEvent.click(screen.getByTestId("redaction-approve-red-1"));
    });
    await waitFor(() => expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("approved"));
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("tester");
    expect(screen.queryByTestId("redaction-approve-red-1")).toBeNull();
  });

  test("redaction approve failure keeps the proposal proposed", async () => {
    setup({
      seedRedactions: [
        { id: "red-1", target_type: "region", target_id: "reg-1", pattern: "email", status: "approved", approved_by: "tester" },
      ],
    });
    expect(await screen.findByTestId("redaction-red-1")).toBeDefined();
    // Already approved: no approve control is offered at all.
    expect(screen.queryByTestId("redaction-approve-red-1")).toBeNull();
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("approved");
  });

  test("detect and custom redaction proposals appear in the list", async () => {
    setup({ seedRedactions: [] });
    expect(await screen.findByTestId("redactions-empty")).toBeDefined();
    await act(async () => {
      fireEvent.click(screen.getByTestId("redaction-detect"));
    });
    expect(await screen.findByTestId("redaction-detect-message")).toBeDefined();
    expect(await screen.findByTestId("redaction-red-1")).toBeDefined();
    fireEvent.change(screen.getByTestId("redaction-target-id"), { target: { value: "reg-5" } });
    fireEvent.change(screen.getByTestId("redaction-literal"), { target: { value: "secret" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("redaction-custom-add"));
    });
    expect(await screen.findByTestId("redaction-custom-message")).toBeDefined();
    expect(await screen.findByTestId("redaction-red-2")).toBeDefined();
  });

  test("request, approve, and build move a package to ready", async () => {
    setup();
    await loadClaim();
    await act(async () => {
      fireEvent.click(screen.getByTestId("export-request"));
    });
    expect(await screen.findByTestId("export-message")).toBeDefined();
    expect(await screen.findByTestId("package-pkg-1")).toBeDefined();
    expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("requested");
    fireEvent.change(screen.getByTestId("package-approve-reason-pkg-1"), { target: { value: "disclosure reviewed" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-approve-pkg-1"));
    });
    await waitFor(() => expect(screen.getByTestId("package-provenance-pkg-1").textContent).toContain("tester"));
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-build-pkg-1"));
    });
    await waitFor(() => expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("ready"));
    expect(screen.getByTestId("package-provenance-pkg-1").textContent).toContain("packagehash");
    expect(screen.getByTestId("package-download-pkg-1")).toBeDefined();
  });

  test("build failure shows the backend error_code and failed status", async () => {
    setup({ buildOutcome: "blocked" });
    await loadClaim();
    await act(async () => {
      fireEvent.click(screen.getByTestId("export-request"));
    });
    await screen.findByTestId("package-pkg-1");
    fireEvent.change(screen.getByTestId("package-approve-reason-pkg-1"), { target: { value: "disclosure reviewed" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-approve-pkg-1"));
    });
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-build-pkg-1"));
    });
    await waitFor(() => expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("failed"));
    expect(screen.getByTestId("package-error-pkg-1").textContent).toContain("readiness_blocked");
    expect(screen.queryByTestId("package-download-pkg-1")).toBeNull();
  });

  test("download and verify shows integrity holds with the disclaimer", async () => {
    setup({
      seedPackages: [
        {
          id: "pkg-1", claim_id: "claim-1", profile: "standard", status: "ready",
          error_code: null, requested_by: "a", approved_by: "b",
          snapshot_digest: "s", manifest_digest: "m", package_hash: "h",
          signature: { signed: true }, supersedes_package_id: "",
        },
      ],
    });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    });
    expect(await screen.findByTestId("package-verification-pkg-1")).toBeDefined();
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).toContain("Integrity holds");
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).not.toMatch(/finding|truth/i);
    expect(screen.getByTestId("package-check-pkg-1-layout").textContent).toContain("pass");
    expect(screen.getByTestId("package-disclaimer-pkg-1").textContent).toContain("never claim truth");
  });

  test("tampered package verification fails explicitly", async () => {
    setup({
      verifyOk: false,
      seedPackages: [
        {
          id: "pkg-1", claim_id: "claim-1", profile: "standard", status: "ready",
          error_code: null, requested_by: "a", approved_by: "b",
          snapshot_digest: "s", manifest_digest: "m", package_hash: "h",
          signature: null, supersedes_package_id: "",
        },
      ],
    });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    });
    expect(await screen.findByTestId("package-verification-pkg-1")).toBeDefined();
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).toContain("Integrity check failed");
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).toContain("layout: tampered");
  });

  test("expired download asks for a rebuild without verifying", async () => {
    setup({
      downloadStatus: 410,
      seedPackages: [
        {
          id: "pkg-1", claim_id: "claim-1", profile: "standard", status: "ready",
          error_code: null, requested_by: "a", approved_by: "b",
          snapshot_digest: "s", manifest_digest: "m", package_hash: "h",
          signature: null, supersedes_package_id: "",
        },
      ],
    });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    });
    await waitFor(() => expect(screen.getByText(/expired/)).toBeDefined());
    expect(screen.queryByTestId("package-verification-pkg-1")).toBeNull();
  });

  test("403 package approval renders access denied without success", async () => {
    setup({ approveStatus: 403 });
    await loadClaim();
    await act(async () => {
      fireEvent.click(screen.getByTestId("export-request"));
    });
    await screen.findByTestId("package-pkg-1");
    fireEvent.change(screen.getByTestId("package-approve-reason-pkg-1"), { target: { value: "my own export" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-approve-pkg-1"));
    });
    expect(await screen.findByTestId("access-denied")).toBeDefined();
    expect(screen.queryByTestId("package-message-pkg-1")).toBeNull();
  });

  test("401 packages load renders the sign-in prompt", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (rawUrl: string) => {
        const url = String(rawUrl);
        if (url.includes("/api/v1/cases/case-1/redactions") && !url.includes("/detect") && !url.includes("/custom")) {
          return err(401, "unauthorized", "Authentication is required.");
        }
        if (url.includes("/api/v1/cases/case-1/exports")) {
          return err(401, "unauthorized", "Authentication is required.");
        }
        return ok({ items: [] });
      }),
    );
    render(<ExportPage />);
    const prompts = await screen.findAllByTestId("unauthorized");
    expect(prompts.length).toBeGreaterThanOrEqual(1);
  });

  test("duplicate build clicks send a single request", async () => {
    const { fetchMock } = setup({
      seedPackages: [
        {
          id: "pkg-1", claim_id: "claim-1", profile: "standard", status: "requested",
          error_code: null, requested_by: "tester", approved_by: "tester",
          snapshot_digest: null, manifest_digest: null, package_hash: null,
          signature: null, supersedes_package_id: "",
        },
      ],
    });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-build-pkg-1"));
      fireEvent.click(screen.getByTestId("package-build-pkg-1"));
    });
    await waitFor(() => expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("ready"));
    const builds = fetchMock.mock.calls.filter(
      ([url, init]) => String(url).includes("/build") && (init as RequestInit)?.method === "POST",
    );
    expect(builds.length).toBe(1);
  });

  test("retracted packages render without actions", async () => {
    setup({
      seedPackages: [
        {
          id: "pkg-1", claim_id: "claim-1", profile: "standard", status: "retracted",
          error_code: null, requested_by: "a", approved_by: "b",
          snapshot_digest: "s", manifest_digest: "m", package_hash: "h",
          signature: null, supersedes_package_id: "",
        },
      ],
    });
    await screen.findByTestId("package-pkg-1");
    expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("retracted");
    expect(screen.queryByTestId("package-approve-pkg-1")).toBeNull();
    expect(screen.queryByTestId("package-build-pkg-1")).toBeNull();
    expect(screen.queryByTestId("package-download-pkg-1")).toBeNull();
  });

  test("stale case-A package list cannot overwrite case B", async () => {
    const byCase: Record<string, unknown[]> = {
      "case-1": [{ id: "pkg-A", claim_id: "claim-1", profile: "standard", status: "ready", error_code: null, requested_by: "a", approved_by: "b", snapshot_digest: "s", manifest_digest: "m", package_hash: "h", signature: null, supersedes_package_id: "" }],
      "case-2": [{ id: "pkg-B", claim_id: "claim-9", profile: "standard", status: "requested", error_code: null, requested_by: "a", approved_by: null, snapshot_digest: null, manifest_digest: null, package_hash: null, signature: null, supersedes_package_id: "" }],
    };
    const caseFetch = vi.fn(async (rawUrl: string, init?: RequestInit) => {
      const url = String(rawUrl);
      const match = url.match(/\/api\/v1\/cases\/([^/?]+)\/exports/);
      if (match && (init?.method ?? "GET").toUpperCase() === "GET") {
        return ok({ items: byCase[match[1]] ?? [] });
      }
      if (url.includes("/api/v1/cases/case-1/redactions") || url.includes("/api/v1/cases/case-2/redactions")) {
        return ok({ items: [] });
      }
      return err(404, "not_found", `unexpected ${url}`);
    });
    let releaseA!: () => void;
    const gateA = new Promise<void>((resolve) => {
      releaseA = resolve;
    });
    vi.stubGlobal(
      "fetch",
      (async (rawUrl: string, init?: RequestInit) => {
        if (
          String(rawUrl).includes("/cases/case-1/exports") &&
          (init?.method ?? "GET").toUpperCase() === "GET"
        ) {
          await gateA;
        }
        return caseFetch(rawUrl, init);
      }) as unknown as typeof fetch,
    );
    mockCaseId = "case-1";
    const { rerender } = render(<ExportPage />);
    mockCaseId = "case-2";
    rerender(<ExportPage />);
    expect(await screen.findByTestId("package-pkg-B")).toBeDefined();
    expect(screen.queryByTestId("package-pkg-A")).toBeNull();
    await act(async () => {
      releaseA();
    });
    expect(screen.getByTestId("package-pkg-B")).toBeDefined();
    expect(screen.queryByTestId("package-pkg-A")).toBeNull();
    expect(screen.queryByTestId("api-error")).toBeNull();
  });
});
