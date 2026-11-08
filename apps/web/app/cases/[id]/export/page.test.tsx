import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ExportPage from "./page";

let mockCaseId = "case-1";
let mockWorkspaceId = "ws-1";
vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: mockWorkspaceId, caseId: mockCaseId }),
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
    // Use the browser realm's buffer, as a real fetch response would. Node's
    // TextEncoder buffer has a different realm under jsdom.
    arrayBuffer: () => Promise.resolve(Uint8Array.from("ZIPBYTES", (char) => char.charCodeAt(0)).buffer),
  } as unknown as Response);
}

const signer = { signer_id: "workspace-signer", key_id: "key-1", fingerprint: "ab".repeat(32) };
const signature = {
  schema: "civictrace-disclosure-signature-v2", alg: "Ed25519",
  signer: { ...signer, public_key_hex: "cd".repeat(32) },
  manifest_digest: "manifestdigest", value: "ef".repeat(64),
};
const inventory = {
  schema: "disclosure-inventory-v2", policy: "whole-field-redaction-v2",
  fields: [
    { field_id: "field-title", path: "/claim/title", value: "Protected claim text", redactable: true, content_digest: "title-digest" },
    { field_id: "field-file", path: "/sources/0/original_filename", value: "private-file.pdf", redactable: true, content_digest: "file-digest" },
    { field_id: "field-reason", path: "/reviews/0/reason", value: "Private reviewer explanation", redactable: true, content_digest: "reason-digest" },
    { field_id: "field-hash", path: "/sources/0/sha256", value: "originalhash", redactable: false, content_digest: "hash-digest" },
  ],
  excluded: ["original documents", "images", "attachments", "private keys"],
};

function readyPackage(overrides: Record<string, unknown> = {}) {
  return {
    id: "pkg-1", claim_id: "claim-1", profile: "standard", status: "ready",
    error_code: null, requested_by: "a", approved_by: "b", snapshot_digest: "s",
    manifest_digest: "manifestdigest", package_hash: "h", signature,
    supersedes_package_id: "", disclosure_current: true, disclosure_problems: [], ...overrides,
  };
}

function postCalls(fetchMock: ReturnType<typeof setup>["fetchMock"], path: string) {
  return fetchMock.mock.calls.filter(([url, init]) => String(url).includes(path) && init?.method === "POST");
}

const recipientBytes = new Uint8Array([80, 75, 3, 4, 0, 255, 128, 42]);

function recipientFile(bytes: Uint8Array<ArrayBuffer> = recipientBytes, name = "received.zip", type = "application/zip"): File {
  const file = new File([bytes], name, { type, lastModified: 1 });
  // jsdom may omit Blob.arrayBuffer. Read this actual File's contents using
  // FileReader, keeping the polyfill instance-local and in the browser realm.
  Object.defineProperty(file, "arrayBuffer", { configurable: true, value: () => new Promise<ArrayBuffer>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => reader.result instanceof ArrayBuffer ? resolve(reader.result) : reject(new Error("Unexpected FileReader result"));
    reader.onerror = () => reject(new Error("FileReader failed"));
    reader.readAsArrayBuffer(file);
  }) });
  return file;
}

function chooseRecipient(file?: File): void {
  fireEvent.change(screen.getByTestId("recipient-file"), { target: { files: file ? [file] : [] } });
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

interface SetupOpts {
  claimState?: string;
  gates?: string[];
  buildOutcome?: "ready" | "blocked";
  buildErrorCode?: string;
  approveStatus?: number;
  verifyOk?: boolean;
  downloadStatus?: number;
  seedPackages?: unknown[];
  seedRedactions?: unknown[];
  inventory?: unknown;
  inventoryStatus?: number;
  redactionApproveStatus?: number;
  verifyResult?: Record<string, unknown>;
  verifyStatus?: number;
  verifyNetworkError?: boolean;
}

function setup(opts: SetupOpts = {}) {
  const claimState = opts.claimState ?? "approved_for_export";
  const redactions: Record<string, unknown>[] = [
    ...(opts.seedRedactions as Record<string, unknown>[] | undefined ?? [
      { id: "red-1", target_type: "region", target_id: "reg-1", pattern: "email", status: "proposed", approved_by: null, current: false },
    ]),
  ];
  const packages: Record<string, unknown>[] = [
    ...(opts.seedPackages as Record<string, unknown>[] | undefined ?? []),
  ];
  let pkgN = 0;
  let redN = redactions.length;
  function invalidateDisclosure() {
    for (const pkg of packages) {
      pkg.disclosure_current = false;
      pkg.disclosure_problems = ["disclosure_changed"];
    }
  }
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
    if (url.includes("/api/v1/claims/claim-1/disclosure-inventory")) {
      if (opts.inventoryStatus) return err(opts.inventoryStatus, "disclosure_schema_missing", "Secure disclosure schema is not installed.");
      return ok(opts.inventory ?? inventory);
    }
    if (url.includes("/api/v1/cases/case-1/redactions/detect") && method === "POST") {
      redN += 1;
      const row = { id: `red-${redN}`, target_type: "region", target_id: "reg-9", pattern: "phone", status: "proposed", approved_by: null };
      redactions.push(row);
      invalidateDisclosure();
      return ok({ items: [row] });
    }
    if (url.includes("/api/v1/cases/case-1/redactions/custom") && method === "POST") {
      if (!String(body.literal ?? "").trim()) return err(422, "invalid_redaction", "custom redaction needs a literal");
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_redaction", "custom redaction needs a reason");
      redN += 1;
      const row = { id: `red-${redN}`, target_type: body.target_type, target_id: body.target_id, pattern: "custom", status: "proposed", approved_by: null };
      redactions.push(row);
      invalidateDisclosure();
      return ok({ id: row.id, status: "proposed" }, 201);
    }
    if (url.includes("/api/v1/cases/case-1/redactions") && method === "GET") {
      return ok({ items: redactions });
    }
    const approveRed = url.match(/\/api\/v1\/redactions\/(red-\d+)\/approve/);
    if (approveRed && method === "POST") {
      if (opts.redactionApproveStatus) return err(opts.redactionApproveStatus, "redaction_review_denied", "Reviewer cannot approve this redaction.");
      const row = redactions.find((r) => r.id === approveRed[1]);
      if (!row) return err(404, "not_found", "Not found.");
      if (row.status !== "proposed") return err(422, "unsupported_type", `proposal already ${row.status}`);
      if (!String(body.reason ?? "").trim()) return err(422, "invalid_approval", "redaction approval requires a reviewer reason");
      row.status = "approved";
      row.approved_by = "tester";
      row.current = true;
      invalidateDisclosure();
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
        disclosure_current: false, disclosure_problems: ["disclosure_not_approved"],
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
      pkg.disclosure_current = true;
      pkg.disclosure_problems = [];
      return ok({ ...pkg });
    }
    const buildPkg = url.match(/\/api\/v1\/exports\/(pkg-\d+)\/build/);
    if (buildPkg && method === "POST") {
      const pkg = packages.find((p) => p.id === buildPkg[1]);
      if (!pkg) return err(404, "not_found", "Not found.");
      if (!pkg.approved_by) return err(422, "not_approved", "package needs disclosure approval first");
      if (opts.buildOutcome === "blocked") {
        pkg.status = "failed";
        pkg.error_code = opts.buildErrorCode ?? "readiness_blocked";
        return ok({ ...pkg });
      }
      pkg.status = "ready";
      pkg.snapshot_digest = "snapdigest";
      pkg.manifest_digest = "manifestdigest";
      pkg.package_hash = "packagehash";
      pkg.signature = signature;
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
      if (opts.verifyStatus) return err(opts.verifyStatus, "verification_unavailable", "Package verification request was rejected.");
      if (opts.verifyNetworkError) throw new TypeError("Failed to fetch");
      if (opts.verifyResult) return ok(opts.verifyResult);
      if (opts.verifyOk === false) {
        return ok({
          ok: false,
          status: "invalid", trusted: false, signer,
          checks: [{ name: "zip_parse", pass: true, detail: "" }, { name: "layout", pass: false, detail: "tampered" }],
          errors: ["layout: tampered"],
          warnings: [],
          disclaimer: "verification attests integrity, never claim truth",
        });
      }
      return ok({
        ok: true,
        status: "cryptographically_consistent", trusted: false, signer,
        checks: [
          { name: "zip_parse", pass: true, detail: "" },
          { name: "zip_safety", pass: true, detail: "" },
          { name: "layout", pass: true, detail: "" },
          { name: "json_parse", pass: true, detail: "" },
        ],
        errors: [],
        warnings: ["signer_not_in_operator_trust_policy"],
        disclaimer: "verification attests integrity, never claim truth",
      });
    }
    return err(404, "not_found", `unexpected ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  const view = render(<ExportPage />);
  return { fetchMock, ...view };
}

async function loadClaim(): Promise<void> {
  fireEvent.change(screen.getByTestId("export-claim-id"), { target: { value: "claim-1" } });
  fireEvent.click(screen.getByTestId("export-load-claim"));
  await screen.findByTestId("export-claim");
}

afterEach(() => {
  vi.unstubAllGlobals();
  mockCaseId = "case-1";
  mockWorkspaceId = "ws-1";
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
    const { fetchMock } = setup();
    expect(await screen.findByTestId("redaction-red-1")).toBeDefined();
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("proposed");
    expect((screen.getByTestId("redaction-approve-red-1") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId("redaction-approve-reason-red-1"), { target: { value: "   " } });
    fireEvent.click(screen.getByTestId("redaction-approve-red-1"));
    expect(postCalls(fetchMock, "/redactions/red-1/approve")).toHaveLength(0);
    fireEvent.change(screen.getByTestId("redaction-approve-reason-red-1"), { target: { value: "  sensitive contact reviewed  " } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("redaction-approve-red-1"));
    });
    await waitFor(() => expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("approved"));
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("tester");
    expect(screen.getByTestId("redaction-current-red-1").textContent).toContain("Current redaction approval");
    const calls = postCalls(fetchMock, "/redactions/red-1/approve");
    expect(calls).toHaveLength(1);
    expect(calls[0][0]).toBe("/api/v1/redactions/red-1/approve?workspace_id=ws-1&case_id=case-1");
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({ reason: "sensitive contact reviewed" });
    expect(screen.queryByTestId("redaction-approve-red-1")).toBeNull();
  });

  test("already approved redactions do not offer another approval", async () => {
    setup({
      seedRedactions: [
        { id: "red-1", target_type: "region", target_id: "reg-1", pattern: "email", status: "approved", approved_by: "tester", current: true },
      ],
    });
    expect(await screen.findByTestId("redaction-red-1")).toBeDefined();
    // Already approved: no approve control is offered at all.
    expect(screen.queryByTestId("redaction-approve-red-1")).toBeNull();
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("approved");
  });

  test("denied redaction approval keeps the proposal pending without a success message", async () => {
    setup({ redactionApproveStatus: 403 });
    await screen.findByTestId("redaction-red-1");
    fireEvent.change(screen.getByTestId("redaction-approve-reason-red-1"), { target: { value: "contact reviewed" } });
    fireEvent.click(screen.getByTestId("redaction-approve-red-1"));
    await screen.findByTestId("access-denied");
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("pending review");
    expect(screen.queryByTestId("redaction-message-red-1")).toBeNull();
  });

  test.each(["missing_binding", "stale", "revoked", undefined])("approved redaction with %s binding stays visibly blocked", async (unmetReason) => {
    setup({ seedRedactions: [{ id: "red-1", target_type: "field", target_id: "field-title", pattern: "custom",
      status: "approved", approved_by: "reviewer", current: unmetReason ? false : undefined, unmet_reason: unmetReason }] });
    await screen.findByTestId("redaction-red-1");
    expect(screen.getByTestId("redaction-status-red-1").textContent).toContain("approved — stale / not current");
    expect(screen.getByTestId("redaction-current-red-1").textContent).toContain(unmetReason ?? "current binding not supplied");
    expect(screen.queryByTestId("redaction-approve-red-1")).toBeNull();
    await loadClaim();
    expect(screen.getByTestId("export-proposed-redactions").textContent).toContain(": 0");
    expect(screen.getByTestId("export-stale-redactions").textContent).toContain(": 1");
  });

  test.each(inventory.fields.filter((field) => field.redactable))("exact field selection redacts $path only on an explicit proposal", async (field) => {
    const { fetchMock } = setup({ seedRedactions: [] });
    await loadClaim();
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: "field" } });
    const selector = await screen.findByTestId("redaction-inventory-field");
    fireEvent.change(selector, { target: { value: field.field_id } });
    expect(screen.getByTestId("redaction-selected-field").textContent).toContain(field.path);
    expect(screen.getByTestId("redaction-selected-field").textContent).toContain(field.value);
    expect(screen.getByTestId("redaction-selected-field").textContent).toContain(field.content_digest);
    expect((screen.getByTestId("redaction-target-id") as HTMLInputElement).value).toBe(field.field_id);
    expect((screen.getByTestId("redaction-target-id") as HTMLInputElement).readOnly).toBe(true);
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
    fireEvent.change(screen.getByTestId("redaction-literal"), { target: { value: field.value } });
    fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "   " } });
    fireEvent.click(screen.getByTestId("redaction-custom-add"));
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
    fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "  protect sensitive field  " } });
    // Filling the form still has no durable effect.
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
    fireEvent.click(screen.getByTestId("redaction-custom-add"));
    await screen.findByTestId("redaction-red-1");
    const calls = postCalls(fetchMock, "/redactions/custom");
    expect(calls).toHaveLength(1);
    expect(calls[0][0]).toBe("/api/v1/cases/case-1/redactions/custom?workspace_id=ws-1");
    expect(JSON.parse(String(calls[0][1]?.body))).toEqual({ target_type: "field", target_id: field.field_id,
      literal: field.value, reason: "protect sensitive field" });
    expect(fetchMock.mock.calls.some(([url]) => String(url) === "/api/v1/claims/claim-1/disclosure-inventory?workspace_id=ws-1&case_id=case-1")).toBe(true);
    expect(screen.getByTestId("export-inventory-excluded").textContent).toContain("original documents, images");
    expect((screen.getByTestId("redaction-custom-add") as HTMLButtonElement).disabled).toBe(true);
  });

  test("operational and fabricated field handles cannot be proposed", async () => {
    const { fetchMock } = setup();
    await loadClaim();
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: "field" } });
    const selector = await screen.findByTestId("redaction-inventory-field");
    expect((within(selector).getByRole("option", { name: /sha256/ }) as HTMLOptionElement).disabled).toBe(true);
    for (const fieldId of ["field-hash", "fabricated-field"]) {
      // A forced change must still fail the proposal guard.
      fireEvent.change(screen.getByTestId("redaction-target-id"), { target: { value: fieldId } });
      fireEvent.change(screen.getByTestId("redaction-literal"), { target: { value: "originalhash" } });
      fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "protect" } });
      expect((screen.getByTestId("redaction-custom-add") as HTMLButtonElement).disabled).toBe(true);
      fireEvent.click(screen.getByTestId("redaction-custom-add"));
    }
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
  });

  test.each(["region", "table_cell"])("existing %s custom target sends its exact handle, literal and reason", async (targetType) => {
    const { fetchMock } = setup({ seedRedactions: [] });
    await screen.findByTestId("redactions-empty");
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: targetType } });
    fireEvent.change(screen.getByTestId("redaction-target-id"), { target: { value: "exact-source-target" } });
    fireEvent.change(screen.getByTestId("redaction-literal"), { target: { value: "protected value" } });
    fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "protect identity" } });
    fireEvent.click(screen.getByTestId("redaction-custom-add"));
    await screen.findByTestId("redaction-custom-message");
    expect(JSON.parse(String(postCalls(fetchMock, "/redactions/custom")[0][1]?.body))).toEqual({
      target_type: targetType, target_id: "exact-source-target", literal: "protected value", reason: "protect identity",
    });
  });

  test("image and unsupported targets are not offered and cannot issue a proposal", async () => {
    const { fetchMock } = setup();
    await screen.findByTestId("redaction-red-1");
    const selector = screen.getByTestId("redaction-target-type");
    expect(within(selector).getAllByRole("option").map((option) => (option as HTMLOptionElement).value)).toEqual(["region", "table_cell", "field"]);
    fireEvent.change(selector, { target: { value: "image" } });
    fireEvent.change(screen.getByTestId("redaction-target-id"), { target: { value: "image-1" } });
    fireEvent.change(screen.getByTestId("redaction-literal"), { target: { value: "protected" } });
    fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "protect" } });
    fireEvent.click(screen.getByTestId("redaction-custom-add"));
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
  });

  test("missing disclosure schema explains the block while retaining claim context and source browsing", async () => {
    const { fetchMock } = setup({ inventoryStatus: 503 });
    await loadClaim();
    expect((await screen.findByTestId("export-inventory-unavailable")).textContent).toContain("disclosure_schema_missing");
    expect(screen.getByTestId("export-inventory-unavailable").textContent).toContain("source and manual browsing remain available");
    expect(screen.getByRole("link", { name: "Browse sources" }).getAttribute("href")).toBe("/cases/case-1/sources");
    expect(screen.getByTestId("export-claim-title").textContent).toContain("Claim one");
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: "field" } });
    expect(screen.queryByTestId("redaction-inventory-field")).toBeNull();
    expect((screen.getByTestId("redaction-custom-add") as HTMLButtonElement).disabled).toBe(true);
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
  });

  test.each([
    { ...inventory, schema: "disclosure-inventory-v1" },
    { ...inventory, policy: "unknown-policy" },
    { ...inventory, fields: [{ ...inventory.fields[0], content_digest: "" }] },
    { ...inventory, fields: [inventory.fields[0], inventory.fields[0]] },
  ])("unsupported or unbound inventory fails closed (%#)", async (body) => {
    setup({ inventory: body });
    await loadClaim();
    expect((await screen.findByTestId("export-inventory-unavailable")).textContent).toContain("unsupported_disclosure_inventory");
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: "field" } });
    expect(screen.queryByTestId("redaction-inventory-field")).toBeNull();
    expect(screen.getByTestId("export-claim")).toBeDefined();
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
    fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "protect contact details" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("redaction-custom-add"));
    });
    expect(await screen.findByTestId("redaction-custom-message")).toBeDefined();
    expect(await screen.findByTestId("redaction-red-2")).toBeDefined();
  });

  test("request, approve, and build move a package to ready", async () => {
    const { fetchMock } = setup();
    await loadClaim();
    await act(async () => {
      fireEvent.click(screen.getByTestId("export-request"));
    });
    expect(await screen.findByTestId("export-message")).toBeDefined();
    expect(await screen.findByTestId("package-pkg-1")).toBeDefined();
    expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("requested");
    expect((screen.getByTestId("package-approve-pkg-1") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(screen.getByTestId("package-approve-reason-pkg-1"), { target: { value: "   " } });
    fireEvent.click(screen.getByTestId("package-approve-pkg-1"));
    expect(postCalls(fetchMock, "/exports/pkg-1/approve")).toHaveLength(0);
    fireEvent.change(screen.getByTestId("package-approve-reason-pkg-1"), { target: { value: "disclosure reviewed" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-approve-pkg-1"));
    });
    await waitFor(() => expect(screen.getByTestId("package-provenance-pkg-1").textContent).toContain("tester"));
    expect(JSON.parse(String(postCalls(fetchMock, "/exports/pkg-1/approve")[0][1]?.body))).toEqual({ reason: "disclosure reviewed" });
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-build-pkg-1"));
    });
    await waitFor(() => expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("ready"));
    expect(screen.getByTestId("package-provenance-pkg-1").textContent).toContain("packagehash");
    expect(screen.getByTestId("package-download-pkg-1")).toBeDefined();
    expect((screen.getByTestId("package-download-pkg-1") as HTMLButtonElement).disabled).toBe(false);
    expect(screen.getByTestId("package-disclosure-pkg-1").textContent).toContain("Disclosure current");
  });

  test.each(["readiness_blocked", "disclosure_blocked", "current_review_stale"])("build failure shows %s and failed status", async (code) => {
    setup({ buildOutcome: "blocked", buildErrorCode: code });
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
    expect(screen.getByTestId("package-error-pkg-1").textContent).toContain(code);
    expect(screen.queryByTestId("package-download-pkg-1")).toBeNull();
  });

  test("consistent package remains explicitly untrusted and verifies only authorized raw bytes", async () => {
    const { fetchMock } = setup({ seedPackages: [readyPackage()] });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    });
    expect(await screen.findByTestId("package-verification-pkg-1")).toBeDefined();
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).toContain("Package integrity valid — signer not externally trusted");
    expect(screen.getByTestId("package-verdict-pkg-1").getAttribute("data-status")).toBe("cryptographically_consistent");
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).not.toMatch(/finding|truth/i);
    expect(screen.getByTestId("package-check-pkg-1-layout").textContent).toContain("pass");
    expect(screen.getByTestId("package-disclaimer-pkg-1").textContent).toContain("never claim truth");
    expect(screen.getByTestId("package-verifier-signer-pkg-1").textContent).toContain(signer.fingerprint);
    expect(screen.getByTestId("package-provenance-pkg-1").textContent).toContain(signature.schema);
    expect(screen.getByText(/signer_not_in_operator_trust_policy/)).toBeDefined();
    const verifyCalls = postCalls(fetchMock, "/exports/verify");
    expect(verifyCalls).toHaveLength(1);
    expect(verifyCalls[0][0]).toBe("/api/v1/exports/verify?workspace_id=ws-1");
    expect(new TextDecoder().decode(verifyCalls[0][1]?.body as ArrayBuffer)).toBe("ZIPBYTES");
    expect(verifyCalls[0][1]?.headers).toEqual({ "Content-Type": "application/zip" });
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/export/keys"))).toBe(false);
  });

  test("tampered package verification fails explicitly", async () => {
    setup({
      verifyOk: false,
      seedPackages: [readyPackage()],
    });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    });
    expect(await screen.findByTestId("package-verification-pkg-1")).toBeDefined();
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).toContain("Invalid package — integrity check failed");
    expect(screen.getByTestId("package-verdict-pkg-1").getAttribute("data-status")).toBe("invalid");
    expect(screen.getByTestId("package-verdict-pkg-1").textContent).toContain("layout: tampered");
  });

  test("only the operator-backed trusted_signer response shows externally trusted signer", async () => {
    setup({ seedPackages: [readyPackage()], verifyResult: {
      ok: true, status: "trusted_signer", trusted: true, signer,
      checks: [{ name: "manifest_signature", pass: true }], errors: [], warnings: [],
      disclaimer: "verification attests integrity, never claim truth",
    } });
    await screen.findByTestId("package-pkg-1");
    fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    const verdict = await screen.findByTestId("package-verdict-pkg-1");
    expect(verdict.getAttribute("data-status")).toBe("trusted_signer");
    expect(verdict.textContent).toBe("Package integrity valid — externally trusted signer.");
    expect(verdict.textContent).not.toMatch(/truth|finding|investigation verified/i);
    expect(screen.getByTestId("package-verifier-signer-pkg-1").textContent).toContain(signer.signer_id);
    expect(screen.getByTestId("package-disclaimer-pkg-1").textContent).toContain("says nothing about whether any claim is true");
    expect(screen.queryByRole("checkbox")).toBeNull();
  });

  test.each([
    { ok: true }, // Legacy ok-only results never establish v2 integrity/trust.
    { ok: true, status: "cryptographically_consistent", trusted: true, signer },
    { ok: true, status: "trusted_signer", trusted: false, signer },
    { ok: true, status: "trusted_signer", trusted: true, signer: null },
    { ok: true, status: "invalid", trusted: true, signer },
    { ok: false, status: "trusted_signer", trusted: true, signer },
    { ok: true, status: "trusted_signer", trusted: true, signer, errors: ["revoked_key"] },
    { ok: true, status: "trusted_signer", trusted: true, signer, checks: [{ name: "signature", pass: false }] },
  ])("inconsistent or legacy verifier authority is invalid (%#)", async (response) => {
    setup({ seedPackages: [readyPackage()], verifyResult: {
      checks: [], errors: [], warnings: [], disclaimer: "verification attests integrity, never claim truth", ...response,
    } });
    await screen.findByTestId("package-pkg-1");
    fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    const verdict = await screen.findByTestId("package-verdict-pkg-1");
    expect(verdict.getAttribute("data-status")).toBe("invalid");
    expect(verdict.textContent).toContain("Invalid package");
    expect(verdict.textContent).not.toContain("Package integrity valid");
  });

  test("ready status cannot authorize download when current review is stale", async () => {
    const { fetchMock } = setup({ seedPackages: [readyPackage({ disclosure_current: false,
      disclosure_problems: ["disclosure_blocked", "current_review_stale"] })] });
    await screen.findByTestId("package-pkg-1");
    expect(screen.getByTestId("package-status-pkg-1").textContent).toBe("ready");
    expect(screen.getByTestId("package-disclosure-pkg-1").textContent).toContain("Disclosure blocked");
    expect(screen.getByTestId("package-disclosure-pkg-1").textContent).toContain("Current review stale — current_review_stale");
    expect(screen.getAllByTestId("package-disclosure-problem-pkg-1").map((node) => node.textContent)).toEqual(["disclosure_blocked", "Current review stale — current_review_stale"]);
    expect((screen.getByTestId("package-download-pkg-1") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/download"))).toBe(false);
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
  });

  test.each([
    { label: "historical metadata absent", disclosure_current: undefined, disclosure_problems: undefined },
    { label: "current problems absent", disclosure_problems: undefined },
    { label: "not current", disclosure_current: false },
    { label: "contradictory current metadata", disclosure_current: true, disclosure_problems: ["redaction_stale"] },
    { label: "unsigned", signature: null },
    { label: "legacy signature", signature: { signed: true, key_id: "key-1" } },
    { label: "missing signature value", signature: { ...signature, value: "" } },
    { label: "missing signer identity", signature: { ...signature, signer: null } },
  ])("ready package with $label fails closed", async (overrides) => {
    const { fetchMock } = setup({ seedPackages: [readyPackage(overrides)] });
    await screen.findByTestId("package-pkg-1");
    expect(screen.getByTestId("package-disclosure-pkg-1").textContent).toContain("Disclosure blocked");
    expect((screen.getByTestId("package-download-pkg-1") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes("/download"))).toBe(false);
  });

  test("a redaction mutation refreshes package disclosure instead of retaining the ready-label authority", async () => {
    setup({ seedPackages: [readyPackage()] });
    await screen.findByTestId("package-pkg-1");
    expect((screen.getByTestId("package-download-pkg-1") as HTMLButtonElement).disabled).toBe(false);
    fireEvent.click(screen.getByTestId("redaction-detect"));
    await screen.findByTestId("redaction-detect-message");
    await waitFor(() => expect((screen.getByTestId("package-download-pkg-1") as HTMLButtonElement).disabled).toBe(true));
    expect(screen.getByTestId("package-disclosure-problem-pkg-1").textContent).toBe("disclosure_changed");
  });

  test("duplicate download clicks cannot overlap verification requests", async () => {
    const { fetchMock } = setup({ seedPackages: [readyPackage()] });
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.includes("/exports/verify")) await gate;
      return fetchMock(url, init);
    });
    await screen.findByTestId("package-pkg-1");
    fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    await screen.findByTestId("package-verifying-pkg-1");
    fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    await act(async () => { release(); });
    await screen.findByTestId("package-verdict-pkg-1");
    expect(fetchMock.mock.calls.filter(([url]) => String(url).includes("/download"))).toHaveLength(1);
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1);
  });

  test("expired download asks for a rebuild without verifying", async () => {
    const { fetchMock } = setup({
      downloadStatus: 410,
      seedPackages: [readyPackage()],
    });
    await screen.findByTestId("package-pkg-1");
    await act(async () => {
      fireEvent.click(screen.getByTestId("package-download-pkg-1"));
    });
    await waitFor(() => expect(screen.getByText(/expired/)).toBeDefined());
    expect(screen.queryByTestId("package-verification-pkg-1")).toBeNull();
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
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

  test("late inventory from the previous claim cannot replace the selected claim's fields", async () => {
    const { fetchMock } = setup();
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    const secondField = { ...inventory.fields[0], field_id: "second-field", path: "/claim/second-title", value: "Second protected text" };
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.includes("/claims/claim-1/disclosure-inventory")) await gate;
      if (url.includes("/claims/claim-2/disclosure-inventory")) return ok({ ...inventory, fields: [secondField] });
      if (url.includes("/claims/claim-2/readiness/full")) return ok({ unmet_gates: [], ready: true });
      if (url.includes("/claims/claim-2/disputes") || url.includes("/claims/claim-2/alternatives")) return ok({ items: [] });
      if (url.includes("/claims/claim-2?")) return ok({ id: "claim-2", title: "Claim two", state: "approved_for_export", version_no: 1 });
      return fetchMock(url, init);
    });
    await loadClaim();
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: "field" } });
    expect(screen.queryByTestId("redaction-inventory-field")).toBeNull();
    fireEvent.change(screen.getByTestId("export-claim-id"), { target: { value: "claim-2" } });
    fireEvent.click(screen.getByTestId("export-load-claim"));
    const selector = await screen.findByTestId("redaction-inventory-field");
    fireEvent.change(selector, { target: { value: secondField.field_id } });
    await act(async () => { release(); });
    expect(screen.getByTestId("redaction-selected-field").textContent).toContain(secondField.value);
    expect(within(screen.getByTestId("redaction-inventory-field")).queryByRole("option", { name: "/claim/title" })).toBeNull();
    expect(screen.getByTestId("export-claim-title").textContent).toBe("Claim two");
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
  });

  test("case change clears field selections and ignores late claim and inventory responses", async () => {
    const { fetchMock, rerender } = setup();
    await loadClaim();
    fireEvent.change(screen.getByTestId("redaction-target-type"), { target: { value: "field" } });
    fireEvent.change(await screen.findByTestId("redaction-inventory-field"), { target: { value: "field-title" } });
    fireEvent.change(screen.getByTestId("redaction-literal"), { target: { value: "Protected claim text" } });
    fireEvent.change(screen.getByTestId("redaction-custom-reason"), { target: { value: "protect identity" } });
    expect((screen.getByTestId("redaction-custom-add") as HTMLButtonElement).disabled).toBe(false);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.includes("/claims/claim-1")) await gate;
      if (url.includes("/cases/case-2")) return ok({ items: [] });
      return fetchMock(url, init);
    });
    fireEvent.click(screen.getByTestId("export-load-claim"));
    expect(screen.queryByTestId("redaction-selected-field")).toBeNull();
    expect((screen.getByTestId("redaction-custom-add") as HTMLButtonElement).disabled).toBe(true);
    mockCaseId = "case-2";
    rerender(<ExportPage />);
    await screen.findByTestId("packages-empty");
    await act(async () => { release(); });
    expect(screen.queryByTestId("export-claim")).toBeNull();
    expect(screen.queryByTestId("redaction-inventory-field")).toBeNull();
    expect((screen.getByTestId("redaction-target-id") as HTMLInputElement).value).toBe("");
    expect((screen.getByTestId("redaction-literal") as HTMLInputElement).value).toBe("");
    expect((screen.getByTestId("redaction-custom-reason") as HTMLInputElement).value).toBe("");
    expect(screen.getByRole("link", { name: "Browse sources" }).getAttribute("href")).toBe("/cases/case-2/sources");
    expect(postCalls(fetchMock, "/redactions/custom")).toHaveLength(0);
  });
});

describe("Recipient ZIP verification", () => {
  test.each([
    { status: "cryptographically_consistent", trusted: false, ok: true, text: "Package integrity valid — signer not externally trusted.", bytes: recipientBytes },
    { status: "trusted_signer", trusted: true, ok: true, text: "Package integrity valid — externally trusted signer.", bytes: recipientBytes },
    { status: "invalid", trusted: false, ok: false, text: "Invalid package — integrity check failed: zip_safety", bytes: Uint8Array.from("not a zip", (char) => char.charCodeAt(0)) },
  ])("explicit upload sends exact binary bytes and renders $status despite stale case disclosure", async (outcome) => {
    const { fetchMock } = setup({ seedPackages: [readyPackage({ disclosure_current: false, disclosure_problems: ["current_review_stale"] })],
      verifyResult: { ok: outcome.ok, status: outcome.status, trusted: outcome.trusted, signer: outcome.ok ? signer : null,
        checks: [{ name: "zip_safety", pass: outcome.ok }], errors: outcome.ok ? [] : ["zip_safety"],
        warnings: outcome.trusted ? [] : ["signer_not_externally_trusted"], disclaimer: "verification attests integrity, never claim truth" } });
    await screen.findByTestId("package-pkg-1");
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(true);
    const file = recipientFile(outcome.bytes);
    const read = vi.spyOn(file, "arrayBuffer");
    chooseRecipient(file);
    expect(read).not.toHaveBeenCalled();
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
    expect(screen.queryByTestId("recipient-verification")).toBeNull();
    expect(screen.getAllByTestId("recipient-file")).toHaveLength(1);
    expect(screen.getByTestId("recipient-file").getAttribute("accept")).toContain(".zip");
    fireEvent.click(screen.getByRole("button", { name: "Verify uploaded package" }));
    const verdict = await screen.findByTestId("recipient-verdict");
    expect(verdict.getAttribute("data-status")).toBe(outcome.status);
    expect(verdict.textContent).toBe(outcome.text);
    expect(verdict.textContent).not.toMatch(/truth|finding|investigation verified/i);
    expect(screen.getByTestId("recipient-disclaimer").textContent).toContain("whether any claim is true");
    expect(screen.getByTestId("recipient-check-zip_safety").textContent).toContain(outcome.ok ? "pass" : "FAIL");
    const calls = postCalls(fetchMock, "/exports/verify");
    expect(calls).toHaveLength(1);
    expect(calls[0][0]).toBe("/api/v1/exports/verify?workspace_id=ws-1");
    expect(calls[0][1]?.body).toBeInstanceOf(ArrayBuffer);
    expect(calls[0][1]?.body).toBe(await read.mock.results[0].value);
    expect(new Uint8Array(calls[0][1]?.body as ArrayBuffer)).toEqual(outcome.bytes);
    expect(calls[0][1]?.headers).toEqual({ "Content-Type": "application/zip" });
    expect(fetchMock.mock.calls.filter(([, init]) => init?.method === "POST")).toHaveLength(1);
    expect(screen.queryByRole("checkbox")).toBeNull();
    expect(screen.getByTestId("package-disclosure-pkg-1").textContent).toContain("Current review stale");
    expect((screen.getByTestId("package-download-pkg-1") as HTMLButtonElement).disabled).toBe(true);
  });

  test.each([401, 403, 413, 422, 503])("HTTP %s verification failure never leaves an integrity success", async (status) => {
    const { fetchMock } = setup({ verifyStatus: status });
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    const error = await screen.findByTestId("recipient-error");
    expect(error.textContent).toContain("Package verification request was rejected");
    expect(screen.queryByTestId("recipient-verdict")).toBeNull();
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(false);
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1);
  });

  test("network failure is recoverable without silently retrying", async () => {
    const { fetchMock } = setup({ verifyNetworkError: true });
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await screen.findByTestId("recipient-error");
    expect(within(screen.getByTestId("recipient-error")).getByTestId("network-error")).toBeDefined();
    expect(screen.queryByTestId("recipient-verdict")).toBeNull();
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1);
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(false);
  });

  test.each([
    { name: "document.pdf", type: "application/pdf", bytes: recipientBytes, code: "recipient_file_unsupported" },
    { name: "document.zip", type: "text/html", bytes: recipientBytes, code: "recipient_file_unsupported" },
    { name: "empty.zip", type: "application/zip", bytes: new Uint8Array(), code: "recipient_file_empty" },
  ])("$name ($type) fails cleanly before a read or request", async ({ name, type, bytes, code }) => {
    const { fetchMock } = setup();
    await screen.findByTestId("packages-empty");
    const file = recipientFile(bytes, name, type);
    const read = vi.spyOn(file, "arrayBuffer");
    chooseRecipient(file);
    fireEvent.click(screen.getByTestId("recipient-verify"));
    expect(screen.getByTestId("recipient-error").textContent).toContain(code);
    expect(read).not.toHaveBeenCalled();
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(true);
    chooseRecipient(recipientFile());
    expect(screen.queryByTestId("recipient-error")).toBeNull();
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(false);
  });

  test("16 MiB is accepted but one byte over is rejected before reading", async () => {
    const { fetchMock } = setup();
    const file = recipientFile(new Uint8Array(16 * 1024 * 1024 + 1));
    const read = vi.spyOn(file, "arrayBuffer");
    chooseRecipient(file);
    expect(screen.getByTestId("recipient-error").textContent).toContain("16 MiB client limit");
    fireEvent.click(screen.getByTestId("recipient-verify"));
    expect(read).not.toHaveBeenCalled();
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
    chooseRecipient(recipientFile(new Uint8Array(16 * 1024 * 1024), "at-limit.ZIP", "application/x-zip-compressed"));
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await screen.findByTestId("recipient-verdict");
    expect((postCalls(fetchMock, "/exports/verify")[0][1]?.body as ArrayBuffer).byteLength).toBe(16 * 1024 * 1024);
  });

  test.each(["rejected read", "incomplete read"])("%s clears prior results and sends no bytes", async (failure) => {
    const { fetchMock } = setup();
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await screen.findByTestId("recipient-verdict");
    const file = recipientFile();
    const read = vi.spyOn(file, "arrayBuffer");
    if (failure === "rejected read") read.mockRejectedValue(new Error("private file path must not appear"));
    else read.mockResolvedValue(new ArrayBuffer(1));
    chooseRecipient(file);
    expect(screen.queryByTestId("recipient-verification")).toBeNull();
    fireEvent.click(screen.getByTestId("recipient-verify"));
    const error = await screen.findByTestId("recipient-error");
    expect(error.textContent).toContain("recipient_file_read_failed");
    expect(error.textContent).not.toContain("private file path");
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1); // Only the initial successful verification.
    expect(screen.queryByTestId("recipient-verdict")).toBeNull();
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(false);
  });

  test.each([
    { ok: true },
    { ok: true, status: "trusted_signer", trusted: true, signer, errors: [], warnings: [], disclaimer: "integrity only", checks: [{ name: "signature", pass: "yes" }] },
  ])("malformed verifier response fails cleanly (%#)", async (result) => {
    setup({ verifyResult: result });
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    expect((await screen.findByTestId("recipient-error")).textContent).toContain("invalid_verifier_response");
    expect(screen.queryByTestId("recipient-verdict")).toBeNull();
  });

  test("clearing or replacing the selected file clears old verification without sending another request", async () => {
    const { fetchMock } = setup();
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await screen.findByTestId("recipient-verdict");
    chooseRecipient(recipientFile()); // Same name, size and lastModified; different File identity.
    expect(screen.queryByTestId("recipient-verification")).toBeNull();
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1);
    chooseRecipient();
    expect(screen.queryByTestId("recipient-file-info")).toBeNull();
    expect(screen.queryByTestId("recipient-error")).toBeNull();
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(true);
  });

  test("duplicate commands are blocked during both the file read and the request", async () => {
    const { fetchMock } = setup();
    const readGate = deferred<void>();
    const responseGate = deferred<Response>();
    const originalFetch = fetchMock.getMockImplementation()!;
    fetchMock.mockImplementation((url, init) => url.includes("/exports/verify") ? responseGate.promise : originalFetch(url, init));
    const file = recipientFile();
    const originalRead = file.arrayBuffer.bind(file);
    const read = vi.spyOn(file, "arrayBuffer").mockImplementation(async () => { await readGate.promise; return originalRead(); });
    chooseRecipient(file);
    fireEvent.click(screen.getByTestId("recipient-verify"));
    fireEvent.click(screen.getByTestId("recipient-verify"));
    expect(read).toHaveBeenCalledTimes(1);
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
    await act(async () => { readGate.resolve(); });
    await waitFor(() => expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1));
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await act(async () => { responseGate.resolve(await originalFetch("/api/v1/exports/verify", { method: "POST" })); });
    await screen.findByTestId("recipient-verdict");
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1);
  });

  test.each(["success", "error"])("late old-file %s cannot replace a newer result with identical file metadata", async (outcome) => {
    const { fetchMock } = setup();
    const gate = deferred<Response>();
    const originalFetch = fetchMock.getMockImplementation()!;
    let verifies = 0;
    fetchMock.mockImplementation((url, init) => url.includes("/exports/verify") && ++verifies === 1 ? gate.promise : originalFetch(url, init));
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await waitFor(() => expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1));
    const oldSignal = postCalls(fetchMock, "/exports/verify")[0][1]?.signal;
    const newBytes = new Uint8Array(recipientBytes);
    newBytes[7] = 99;
    chooseRecipient(recipientFile(newBytes));
    expect(oldSignal?.aborted).toBe(true);
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await screen.findByTestId("recipient-verdict");
    expect(new Uint8Array(postCalls(fetchMock, "/exports/verify")[1][1]?.body as ArrayBuffer)).toEqual(newBytes);
    await act(async () => {
      if (outcome === "error") gate.reject(new Error("old upload failed"));
      else gate.resolve(await ok({ ok: true, status: "trusted_signer", trusted: true, signer, checks: [], errors: [], warnings: [], disclaimer: "old result" }));
    });
    expect(screen.getByTestId("recipient-verdict").getAttribute("data-status")).toBe("cryptographically_consistent");
    expect(screen.queryByTestId("recipient-error")).toBeNull();
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(false);
  });

  test.each(["file", "case", "workspace"])("%s change while reading prevents an old file from being sent", async (change) => {
    const { fetchMock, rerender } = setup();
    const gate = deferred<ArrayBuffer>();
    const file = recipientFile();
    vi.spyOn(file, "arrayBuffer").mockReturnValue(gate.promise);
    chooseRecipient(file);
    fireEvent.click(screen.getByTestId("recipient-verify"));
    if (change === "file") chooseRecipient(recipientFile());
    else {
      if (change === "case") mockCaseId = "case-2";
      else mockWorkspaceId = "ws-2";
      rerender(<ExportPage />);
    }
    await act(async () => { gate.resolve(recipientBytes.slice().buffer); });
    expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(0);
    expect(screen.queryByTestId("recipient-verdict")).toBeNull();
    expect(screen.queryByTestId("recipient-error")).toBeNull();
    expect(screen.queryByTestId("recipient-verifying")).toBeNull();
  });

  test.each(["case", "workspace"])("%s change clears recipient state and ignores an old-scope response", async (change) => {
    const { fetchMock, rerender } = setup();
    const gate = deferred<Response>();
    const originalFetch = fetchMock.getMockImplementation()!;
    let verifies = 0;
    fetchMock.mockImplementation((url, init) => url.includes("/exports/verify") && ++verifies === 1 ? gate.promise : originalFetch(url, init));
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await waitFor(() => expect(postCalls(fetchMock, "/exports/verify")).toHaveLength(1));
    const oldSignal = postCalls(fetchMock, "/exports/verify")[0][1]?.signal;
    if (change === "case") mockCaseId = "case-2";
    else mockWorkspaceId = "ws-2";
    rerender(<ExportPage />);
    expect(oldSignal?.aborted).toBe(true);
    expect(screen.queryByTestId("recipient-file-info")).toBeNull();
    expect((screen.getByTestId("recipient-verify") as HTMLButtonElement).disabled).toBe(true);
    chooseRecipient(recipientFile());
    fireEvent.click(screen.getByTestId("recipient-verify"));
    await screen.findByTestId("recipient-verdict");
    expect(postCalls(fetchMock, "/exports/verify")[1][0]).toBe(`/api/v1/exports/verify?workspace_id=${change === "workspace" ? "ws-2" : "ws-1"}`);
    await act(async () => { gate.resolve(await ok({ ok: false, status: "invalid", trusted: false, signer: null,
      checks: [], errors: ["old_scope_error"], warnings: [], disclaimer: "old result" })); });
    expect(screen.getByTestId("recipient-verdict").getAttribute("data-status")).toBe("cryptographically_consistent");
    expect(screen.getByTestId("recipient-verification").textContent).not.toContain("old_scope_error");
    expect(screen.queryByTestId("recipient-error")).toBeNull();
  });
});
