import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ReconcilePage from "./page";

const scope = vi.hoisted(() => ({ workspaceId: "ws-1", caseId: "case-1" }));
vi.mock("../../../../lib/workspace-context", () => ({ useCase: () => scope }));
vi.mock("../../../../components/viewer/DocumentViewer", () => ({
  DocumentViewer: ({ versionId }: { versionId: string }) => <div data-testid="reconcile-viewer">{versionId}</div>,
}));

function jsonResponse<T>(body: T, status = 200): Response {
  return { ok: status < 400, status, text: () => Promise.resolve(JSON.stringify(body)) } as Response;
}

const citations = {
  permitted: {
    raw: "1200 m", source_version_id: "sv-permit", target_type: "region",
    target_id: "region-permit", verification: "extracted_unverified",
  },
  invoiced: {
    raw: "1260 m", source_version_id: "sv-invoice", target_type: "table_cell",
    target_id: "cell-invoice", verification: "extracted_unverified",
  },
};
const savedResult = {
  id: "computation-1", claim_id: "claim-1", claim_version_id: "cv-1",
  recipe_id: "quantity-recipe", state: "provisional", inputs: citations,
  outputs: { delta: "60", delta_unit: "m", exceeds_tolerance: true },
  tolerance: { absolute: "10", precedence: "absolute_first", rounding: "ROUND_HALF_UP" },
  assumptions: ["Saved source-backed assumption"],
  warnings: ["Cited source has a successor version."],
  provisional_reasons: ["permitted: unverified input", "No confirmed controlling source."],
  result_digest: "saved-result-digest", code_version: "decimal-v1", supersedes_id: null,
};

// These are the real router DTO field names, including nested table cells/page_id.
const routes: Record<string, unknown> = {
  "/cases/case-1/claims": { items: [
    { id: "claim-1", title: "Quantity variance", version_no: 1 },
    { id: "claim-2", title: "Second quantity claim", version_no: 2 },
  ] },
  "/claims/claim-1": { id: "claim-1", versions: [{ id: "cv-1", version_no: 1 }] },
  "/claims/claim-2": { id: "claim-2", versions: [{ id: "cv-2", version_no: 2 }] },
  "/cases/case-1/sources": { items: [
    { id: "source-permit", original_filename: "Permit.pdf", source_type: "uploaded", access_basis: "public" },
    { id: "source-invoice", original_filename: "Invoice.pdf", source_type: "uploaded", access_basis: "public" },
  ] },
  "/sources/source-permit": { id: "source-permit", versions: [
    { id: "sv-permit", version_no: 1, status: "active", processing_status: "complete" },
  ] },
  "/sources/source-invoice": { id: "source-invoice", versions: [
    { id: "sv-invoice", version_no: 3, status: "active", processing_status: "partial" },
  ] },
  "/sources/versions/sv-permit/pages": { items: [{ id: "page-permit", page_index: 0 }] },
  "/sources/versions/sv-invoice/pages": { items: [
    { id: "page-invoice", page_index: 2 }, { id: "other-page", page_index: 3 },
  ] },
  "/pages/page-permit/regions": { items: [
    { id: "region-permit", raw_text: "1,200 m", normalized_text: "1200 m", bbox: [0, 0, 100, 10], reading_order: 0 },
  ] },
  "/pages/page-invoice/regions": { items: [] },
  "/sources/versions/sv-permit/tables": { items: [] },
  "/sources/versions/sv-invoice/tables": { items: [
    { id: "table-invoice", page_id: "page-invoice", cells: [
      { id: "cell-invoice", row: 0, col: 1, raw_value: "1,260 m", normalized_value: "1260 m", bbox: [0, 0, 100, 10] },
    ] },
    { id: "other-table", page_id: "other-page", cells: [
      { id: "other-cell", row: 0, col: 0, raw_value: "999 m", normalized_value: "999 m" },
    ] },
  ] },
  "/cases/case-1/computations": { items: [] },
  "/cases/case-1/evidence-verifications": { items: [] },
  "/cases/case-1/controlling-decisions": { items: [] },
};

type Handler = (init?: RequestInit) => Response | Promise<Response>;
function mockApi(overrides: Record<string, Handler> = {}) {
  const fetchMock = vi.fn(async (rawUrl: string, init?: RequestInit) => {
    const path = String(rawUrl).replace(/^\/api\/v1/, "").split("?")[0];
    const method = init?.method ?? "GET";
    const override = overrides[`${method} ${path}`];
    if (override) return override(init);
    if (method === "POST" && path === "/cases/case-1/computations") {
      const body = JSON.parse(String(init?.body));
      return jsonResponse({ ...savedResult, ...body }, 201);
    }
    if (!(path in routes)) throw new Error(`Unexpected request: ${method} ${path}`);
    return jsonResponse(routes[path]);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function posts(fetchMock: ReturnType<typeof mockApi>) {
  return fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
}

async function chooseClaim() {
  await within(screen.getByLabelText("claim id")).findByRole("option", { name: "Quantity variance · current version 1" });
  fireEvent.change(screen.getByLabelText("claim id"), { target: { value: "claim-1" } });
  await within(screen.getByLabelText("claim version id")).findByRole("option", { name: "Version 1 · cv-1" });
  fireEvent.change(screen.getByLabelText("claim version id"), { target: { value: "cv-1" } });
}

async function chooseSourceVersion(role: "permitted" | "invoiced") {
  const suffix = role === "permitted" ? "permit" : "invoice";
  fireEvent.change(screen.getByLabelText(`${role} source`), { target: { value: `source-${suffix}` } });
  await within(screen.getByLabelText(`${role} source version`)).findByRole("option", { name: new RegExp(`sv-${suffix}`) });
  fireEvent.change(screen.getByLabelText(`${role} source version`), { target: { value: `sv-${suffix}` } });
}

async function chooseCitation(role: "permitted" | "invoiced") {
  await chooseSourceVersion(role);
  const suffix = role === "permitted" ? "permit" : "invoice";
  await within(screen.getByLabelText(`${role} page`)).findByRole("option", { name: role === "permitted" ? "Page 1" : "Page 3" });
  fireEvent.change(screen.getByLabelText(`${role} page`), { target: { value: `page-${suffix}` } });
  const target = screen.getByLabelText(`${role} citation target`);
  const option = await within(target).findByRole("option", { name: role === "permitted" ? /1200 m/ : /1260 m/ });
  expect(option.textContent).toContain(role === "permitted" ? "Permit.pdf · version 1" : "Invoice.pdf · version 3");
  expect(option.textContent).toContain(role === "permitted" ? "page 1 · region" : "page 3 · table cell");
  fireEvent.change(target, { target: { value: role === "permitted" ? "region:region-permit" : "table_cell:cell-invoice" } });
}

async function fillDraft() {
  await chooseClaim();
  await chooseCitation("permitted");
  await chooseCitation("invoiced");
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  scope.workspaceId = "ws-1";
  scope.caseId = "case-1";
});

describe("ReconcilePage", () => {
  test("explicitly selects actual verifications and an exact scoped current-version control, forwarding proof IDs only", async () => {
    const record = { source_version_id: "sv-permit", target_type: "region", target_id: "region-permit", id: "verified-permit",
      confirmed_value: "1200 m", current: true, visually_verified: true, reviewer_id: "server-reviewer", created_at: "2026-10-29T12:00:00Z" };
    let stored = false;
    const fetchMock = mockApi({
      "GET /claims/claim-1": () => jsonResponse({ versions: [{ id: "cv-1", version_no: 1, assertion: { line_item_ref: "LI-42", milestone_ref: "M-4" } }] }),
      "GET /cases/case-1/evidence-verifications": () => jsonResponse({ items: stored ? [record] : [] }),
      "POST /cases/case-1/evidence-verifications": () => { stored = true; return jsonResponse(record, 201); },
      "POST /controlling-decisions": () => jsonResponse({ id: "control-1", status: "ambiguous", selected: "sv-permit" }, 201),
    });
    render(<ReconcilePage />);
    await fillDraft();
    expect(posts(fetchMock)).toHaveLength(0);
    const form = within(screen.getByLabelText("permitted value verification"));
    fireEvent.change(form.getByLabelText("permitted verification reason"), { target: { value: "Read schedule quantity" } });
    fireEvent.click(form.getByLabelText("permitted visually inspected"));
    fireEvent.click(form.getByRole("button", { name: "Create value verification" }));
    await form.findByRole("option", { name: /verified-permit · current/ });
    expect((form.getByLabelText("permitted verification") as HTMLSelectElement).value).toBe("");
    fireEvent.change(form.getByLabelText("permitted verification"), { target: { value: "verified-permit" } });
    expect(screen.getByTestId("reconcile-provenance").textContent).toContain("Selected durable record verified-permit");
    fireEvent.change(screen.getByLabelText("permitted exact controlling target"), { target: { value: "region:region-permit" } });
    fireEvent.change(screen.getByLabelText("permitted control line_item"), { target: { value: "LI-42" } });
    fireEvent.change(screen.getByLabelText("permitted control milestone"), { target: { value: "M-4" } });
    fireEvent.change(screen.getByLabelText("permitted control scope label"), { target: { value: "Schedule row" } });
    fireEvent.change(screen.getByLabelText("permitted control reason"), { target: { value: "Exact amendment scope inspected" } });
    fireEvent.click(screen.getByRole("button", { name: "permitted record controlling selection" }));
    await screen.findByText(/Server control decision control-1: ambiguous/);
    const controlPost = posts(fetchMock).find(([url]) => url.includes("/controlling-decisions?"));
    expect(controlPost?.[0]).toBe("/api/v1/controlling-decisions?workspace_id=ws-1&case_id=case-1");
    expect(JSON.parse(String(controlPost?.[1]?.body))).toEqual({ claim_id: "claim-1", claim_version_id: "cv-1", input_role: "permitted",
      scope_label: "Schedule row", dimensions: { line_item: "LI-42", milestone: "M-4" }, candidate_version_ids: ["sv-permit"],
      selected_version_id: "sv-permit", selected_target: { source_version_id: "sv-permit", target_type: "region", target_id: "region-permit", verification_id: "verified-permit" },
      reason: "Exact amendment scope inspected" });
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    await screen.findByTestId("reconcile-output");
    const runPost = posts(fetchMock).find(([url]) => url.includes("/computations?"));
    expect(JSON.parse(String(runPost?.[1]?.body)).inputs.permitted).toEqual({ ...citations.permitted, verification_id: "verified-permit" });
    expect(screen.getByTestId("reconcile-message").textContent).toContain("provisional");
    fireEvent.change(screen.getByLabelText("permitted"), { target: { value: "1201 m" } });
    expect((form.getByLabelText("permitted verification") as HTMLSelectElement).value).toBe("");
    expect(screen.getByTestId("reconcile-provenance").textContent).not.toContain("Selected durable record");
  });

  test("the invoiced control sends its own exact cell, role, scope and selected durable proof", async () => {
    const record = { source_version_id: "sv-invoice", target_type: "table_cell", target_id: "cell-invoice", id: "verified-invoice",
      confirmed_value: "1260 m", current: true, visually_verified: true, reviewer_id: "server-reviewer", created_at: "2026-10-29T12:00:00Z" };
    const fetchMock = mockApi({
      "GET /cases/case-1/evidence-verifications": () => jsonResponse({ items: [record] }),
      "GET /cases/case-1/controlling-decisions": () => jsonResponse({ items: [
        { id: "permit-history", claim_id: "claim-1", input_role: "permitted", status: "stale", selected: "sv-permit", scope: "Schedule row" },
        { id: "invoice-history", claim_id: "claim-1", input_role: "invoiced", status: "ambiguous", selected: "sv-invoice", scope: "Invoice row" },
      ] }),
      "POST /controlling-decisions": () => jsonResponse({ id: "invoice-control", status: "confirmed", selected: "sv-invoice" }, 201),
    });
    render(<ReconcilePage />);
    await fillDraft();
    const permitted = within(screen.getByLabelText("permitted exact controlling source selection"));
    const invoiced = within(screen.getByLabelText("invoiced exact controlling source selection"));
    expect(posts(fetchMock)).toHaveLength(0);
    await invoiced.findByText(/invoice-history/);
    expect(invoiced.queryByText(/permit-history/)).toBeNull();
    expect(permitted.queryByText(/invoice-history/)).toBeNull();
    const ids = ["permitted", "invoiced"].flatMap((role) => Array.from(screen.getByLabelText(`${role} exact controlling source selection`).querySelectorAll("[id]")).map((element) => {
      expect(element.id.startsWith(`${role}-`)).toBe(true);
      return element.id;
    }));
    expect(new Set(ids).size).toBe(ids.length);
    await screen.findByRole("option", { name: /verified-invoice · current/ });
    fireEvent.change(screen.getByLabelText("invoiced verification"), { target: { value: "verified-invoice" } });
    fireEvent.change(invoiced.getByLabelText("invoiced exact controlling target"), { target: { value: "table_cell:cell-invoice" } });
    fireEvent.change(invoiced.getByLabelText("invoiced control line_item"), { target: { value: "LI-42" } });
    fireEvent.change(invoiced.getByLabelText("invoiced control milestone"), { target: { value: "M-4" } });
    fireEvent.change(invoiced.getByLabelText("invoiced control scope label"), { target: { value: "Invoice row" } });
    fireEvent.change(invoiced.getByLabelText("invoiced control reason"), { target: { value: "Exact invoice scope inspected" } });
    expect((permitted.getByLabelText("permitted exact controlling target") as HTMLSelectElement).value).toBe("");
    expect((permitted.getByLabelText("permitted control line_item") as HTMLInputElement).value).toBe("");
    fireEvent.click(invoiced.getByRole("button", { name: "invoiced record controlling selection" }));
    await invoiced.findByText(/Server control decision invoice-control: confirmed/);
    expect(posts(fetchMock)).toHaveLength(1);
    const [url, init] = posts(fetchMock)[0];
    expect(url).toBe("/api/v1/controlling-decisions?workspace_id=ws-1&case_id=case-1");
    expect(JSON.parse(String(init?.body))).toEqual({ claim_id: "claim-1", claim_version_id: "cv-1", input_role: "invoiced",
      scope_label: "Invoice row", dimensions: { line_item: "LI-42", milestone: "M-4" }, candidate_version_ids: ["sv-invoice"],
      selected_version_id: "sv-invoice", selected_target: { source_version_id: "sv-invoice", target_type: "table_cell", target_id: "cell-invoice", verification_id: "verified-invoice" },
      reason: "Exact invoice scope inspected" });
  });

  test("missing P1 schema preserves citation browsing and provisional runs while blocking verification and control", async () => {
    const fetchMock = mockApi({ "GET /cases/case-1/evidence-verifications": () => jsonResponse({ code: "integrity_schema_required", detail: "P1 schema required." }, 503) });
    render(<ReconcilePage />);
    await fillDraft();
    await screen.findAllByText("integrity_schema_required: P1 schema required.");
    expect(screen.getByLabelText("permitted citation target")).toBeDefined();
    fireEvent.click(screen.getByRole("button", { name: "Inspect permitted source version" }));
    expect(screen.getByTestId("reconcile-viewer").textContent).toBe("sv-permit");
    expect(screen.getAllByText("Control blocked until P1 value-verification availability is established.")).toHaveLength(2);
    for (const role of ["permitted", "invoiced"]) {
      expect((screen.getByRole("button", { name: `${role} record controlling selection` }) as HTMLButtonElement).closest("fieldset")?.disabled).toBe(true);
    }
    expect(posts(fetchMock)).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    await screen.findByTestId("reconcile-output");
    expect(posts(fetchMock)).toHaveLength(1);
    expect(JSON.parse(String(posts(fetchMock)[0][1]?.body)).inputs).toEqual(citations);
  });

  test.each(["invalid_scope", "scope_mismatch", "claim_version_mismatch"])("control error %s never becomes a confirmed decision", async (code) => {
    const fetchMock = mockApi({ "POST /controlling-decisions": () => jsonResponse({ code, detail: "Current scope could not be established." }, 422) });
    render(<ReconcilePage />);
    await fillDraft();
    fireEvent.change(screen.getByLabelText("permitted exact controlling target"), { target: { value: "region:region-permit" } });
    fireEvent.change(screen.getByLabelText("permitted control line_item"), { target: { value: "LI-wrong" } });
    fireEvent.change(screen.getByLabelText("permitted control reason"), { target: { value: "Request scoped selection" } });
    fireEvent.click(screen.getByRole("button", { name: "permitted record controlling selection" }));
    await screen.findByText(`${code}: Current scope could not be established.`);
    expect(screen.queryByText(/Server control decision/)).toBeNull();
    expect(posts(fetchMock)).toHaveLength(1);
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
  });

  test("historical claim versions remain browsable but cannot establish new control", async () => {
    const fetchMock = mockApi({ "GET /claims/claim-1": () => jsonResponse({ versions: [{ id: "cv-0", version_no: 0 }, { id: "cv-1", version_no: 1 }] }) });
    render(<ReconcilePage />);
    await chooseClaim();
    fireEvent.change(screen.getByLabelText("claim version id"), { target: { value: "cv-0" } });
    await chooseCitation("permitted");
    expect(screen.getByText("Control blocked: select the current claim version.")).toBeDefined();
    expect((screen.getByRole("button", { name: "permitted record controlling selection" }) as HTMLButtonElement).closest("fieldset")?.disabled).toBe(true);
    expect(posts(fetchMock)).toHaveLength(0);
  });

  test("historical complete labels are displayed with the server's current provisional integrity state", async () => {
    mockApi({ "GET /cases/case-1/computations": () => jsonResponse({ items: [{ ...savedResult, recorded_state: "complete", integrity_problems: ["legacy computation has no binding"] }] }) });
    render(<ReconcilePage />);
    await screen.findByTestId("reconcile-output");
    expect(screen.getByText(/Historical recorded state: complete. Current server state: provisional/)).toBeDefined();
    expect(screen.getByText(/Legacy \/ unverified inputs/)).toBeDefined();
  });

  test("posts actual region/table-cell citations as unverified extraction and inspects the persisted response", async () => {
    const fetchMock = mockApi();
    render(<ReconcilePage />);
    await fillDraft();

    expect((screen.getByLabelText("permitted") as HTMLInputElement).value).toBe("1200 m");
    expect((screen.getByLabelText("invoiced") as HTMLInputElement).value).toBe("1260 m");
    expect(within(screen.getByLabelText("invoiced citation target")).queryByRole("option", { name: /999 m/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));

    await waitFor(() => expect(screen.getByTestId("reconcile-message").textContent).toBe("provisional: delta 60 m, exceeds=true"));
    expect(screen.getByTestId("reconcile-delta").textContent).toBe("60 m");
    expect(within(screen.getByTestId("reconcile-output")).getByText("provisional")).toBeDefined();
    expect(screen.getByText("No confirmed controlling source.")).toBeDefined();
    expect(screen.getByText("Cited source has a successor version.")).toBeDefined();
    expect((screen.getByLabelText("saved computation") as HTMLSelectElement).value).toBe("computation-1");
    expect(screen.getByTestId("reconcile-provenance").textContent).toContain("extracted_unverified");

    expect(posts(fetchMock)).toHaveLength(1);
    const [url, init] = posts(fetchMock)[0];
    expect(url).toBe("/api/v1/cases/case-1/computations?workspace_id=ws-1");
    expect(JSON.parse(String(init?.body))).toEqual({
      recipe_key: "quantity_permitted_vs_invoiced", claim_id: "claim-1", claim_version_id: "cv-1",
      tolerance: { absolute: "10", precedence: "absolute_first", rounding: "ROUND_HALF_UP" },
      assumptions: ["Absolute tolerance 10 in the permitted quantity unit."], inputs: citations,
    });
    expect(fetchMock.mock.calls.every(([path]) => new URL(String(path), "http://test").searchParams.get("workspace_id") === "ws-1")).toBe(true);
  });

  test.each(["claims", "sources"])("empty %s cannot fabricate a computation", async (endpoint) => {
    const fetchMock = mockApi({ [`GET /cases/case-1/${endpoint}`]: () => jsonResponse({ items: [] }) });
    render(<ReconcilePage />);
    await screen.findByText(`No ${endpoint} returned for this case.`);
    expect((screen.getByRole("button", { name: "Run quantity variance" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    expect(posts(fetchMock)).toHaveLength(0);
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
  });

  test.each([
    ["/claims/claim-1", "claim"],
    ["/sources/source-permit", "source"],
    ["/sources/versions/sv-permit/pages", "version"],
    ["/sources/versions/sv-permit/tables", "version"],
    ["/pages/page-permit/regions", "page"],
  ])("failed selection %s shows the API error and cannot fabricate citations", async (path, stage) => {
    const fetchMock = mockApi({ [`GET ${path}`]: () => jsonResponse({ code: "not_ready", detail: "Extraction is unavailable." }, 503) });
    render(<ReconcilePage />);
    if (stage === "claim") {
      await within(screen.getByLabelText("claim id")).findByRole("option", { name: /Quantity variance/ });
      fireEvent.change(screen.getByLabelText("claim id"), { target: { value: "claim-1" } });
    } else {
      await chooseClaim();
      if (stage === "source") {
        fireEvent.change(screen.getByLabelText("permitted source"), { target: { value: "source-permit" } });
      } else {
        await chooseSourceVersion("permitted");
        if (stage === "page") {
          await within(screen.getByLabelText("permitted page")).findByRole("option", { name: "Page 1" });
          fireEvent.change(screen.getByLabelText("permitted page"), { target: { value: "page-permit" } });
        }
      }
    }
    await screen.findByTestId("api-error");
    expect(screen.getByText("not_ready: Extraction is unavailable.")).toBeDefined();
    expect((screen.getByLabelText("permitted") as HTMLInputElement).value).toBe("");
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    expect(posts(fetchMock)).toHaveLength(0);
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
  });

  test("requires nonempty source-backed raw values and clears a deselected target", async () => {
    const fetchMock = mockApi();
    render(<ReconcilePage />);
    await fillDraft();
    fireEvent.change(screen.getByLabelText("permitted"), { target: { value: "  " } });
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    expect(posts(fetchMock)).toHaveLength(0);
    fireEvent.change(screen.getByLabelText("permitted"), { target: { value: "1200 m" } });
    fireEvent.change(screen.getByLabelText("invoiced citation target"), { target: { value: "" } });
    expect((screen.getByLabelText("invoiced") as HTMLInputElement).value).toBe("");
    expect((screen.getByRole("button", { name: "Run quantity variance" }) as HTMLButtonElement).disabled).toBe(true);
    expect(posts(fetchMock)).toHaveLength(0);
  });

  test("loads saved provisional computations on refresh and allows inspection of different saved results", async () => {
    const latest = { ...savedResult, id: "computation-2", outputs: { ...savedResult.outputs, delta: "70" }, tolerance: { ...savedResult.tolerance, absolute: "5" } };
    const fetchMock = mockApi({ "GET /cases/case-1/computations": () => jsonResponse({ items: [savedResult, latest] }) });
    const first = render(<ReconcilePage />);
    await waitFor(() => expect(screen.getByTestId("reconcile-delta").textContent).toBe("70 m"));
    fireEvent.change(screen.getByLabelText("saved computation"), { target: { value: "computation-1" } });
    expect(screen.getByTestId("reconcile-delta").textContent).toBe("60 m");
    expect(JSON.parse(screen.getByTestId("reconcile-saved-details").textContent ?? "")).toEqual(savedResult);
    first.unmount();

    render(<ReconcilePage />);
    await waitFor(() => expect(screen.getByTestId("reconcile-delta").textContent).toBe("70 m"));
    expect(screen.getByTestId("reconcile-provisional-reasons").textContent).toContain("permitted: unverified input");
    expect(screen.getByTestId("reconcile-warnings").textContent).toContain("Cited source has a successor version.");
    expect(JSON.parse(screen.getByTestId("reconcile-saved-details").textContent ?? "").tolerance.absolute).toBe("5");
    expect((screen.getByLabelText("claim id") as HTMLSelectElement).value).toBe("");
    expect(posts(fetchMock)).toHaveLength(0);
  });

  test("unavailable saved-computations endpoint renders ApiErrorView without fake success", async () => {
    const fetchMock = mockApi({ "GET /cases/case-1/computations": () => jsonResponse({ code: "not_found", detail: "Computations endpoint is unavailable." }, 404) });
    render(<ReconcilePage />);
    await screen.findByTestId("api-error");
    expect(screen.getByText("not_found: Computations endpoint is unavailable.")).toBeDefined();
    expect(screen.queryByText("No saved computations for this case.")).toBeNull();
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    expect((screen.getByRole("button", { name: "Run quantity variance" }) as HTMLButtonElement).disabled).toBe(true);
    expect(posts(fetchMock)).toHaveLength(0);
  });

  test("history fetch failure permits valid writes, stays truthful, and explicitly retries only the read", async () => {
    let historyReads = 0;
    const stored = { ...savedResult, id: "stored-computation", result_digest: "stored-digest", outputs: { ...savedResult.outputs, delta: "40" } };
    const fetchMock = mockApi({
      "GET /cases/case-1/computations": () => {
        historyReads += 1;
        if (historyReads === 1) throw new TypeError("Failed to fetch");
        return jsonResponse({ items: [stored, savedResult] });
      },
    });
    render(<ReconcilePage />);
    await screen.findByTestId("network-error");
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    expect(screen.queryByText("No saved computations for this case.")).toBeNull();

    await fillDraft();
    const runButton = screen.getByRole("button", { name: "Run quantity variance" }) as HTMLButtonElement;
    expect(runButton.disabled).toBe(false);
    expect(historyReads).toBe(1);
    fireEvent.click(runButton);
    await waitFor(() => expect(screen.getByTestId("reconcile-message").textContent).toBe("provisional: delta 60 m, exceeds=true"));
    expect(posts(fetchMock)).toHaveLength(1);
    expect(JSON.parse(String(posts(fetchMock)[0][1]?.body))).toMatchObject({
      claim_id: "claim-1", claim_version_id: "cv-1", inputs: citations,
    });
    expect(screen.getByText("Network request failed.")).toBeDefined();
    expect(screen.queryByText("Network request failed: Failed to fetch")).toBeNull();
    expect((screen.getByLabelText("saved computation") as HTMLSelectElement).value).toBe("computation-1");
    expect(screen.queryByRole("option", { name: /stored-computation/ })).toBeNull();
    expect(historyReads).toBe(1);

    fireEvent.click(within(screen.getByTestId("network-error")).getByRole("button", { name: "Retry" }));
    await within(screen.getByLabelText("saved computation")).findByRole("option", { name: /stored-computation/ });
    expect(screen.queryByTestId("network-error")).toBeNull();
    expect(historyReads).toBe(2);
    expect(posts(fetchMock)).toHaveLength(1);
    expect(within(screen.getByLabelText("saved computation")).getAllByRole("option")).toHaveLength(3);
    fireEvent.change(screen.getByLabelText("saved computation"), { target: { value: "stored-computation" } });
    expect(screen.getByTestId("reconcile-delta").textContent).toBe("40 m");
    expect(JSON.parse(screen.getByTestId("reconcile-saved-details").textContent ?? "")).toEqual(stored);
  });

  test("scope changes abort an explicit history retry and ignore its late results", async () => {
    let historyReads = 0;
    let retrySignal: AbortSignal | null | undefined;
    let resolveRetry!: (response: Response) => void;
    const fetchMock = mockApi({
      "GET /cases/case-1/computations": (init) => {
        historyReads += 1;
        if (historyReads === 1) throw new TypeError("Failed to fetch");
        retrySignal = init?.signal;
        return new Promise<Response>((resolve) => { resolveRetry = resolve; });
      },
      "GET /cases/case-2/claims": () => jsonResponse({ items: [] }),
      "GET /cases/case-2/sources": () => jsonResponse({ items: [] }),
      "GET /cases/case-2/computations": () => jsonResponse({ items: [] }),
    });
    const view = render(<ReconcilePage />);
    await screen.findByTestId("network-error");
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await screen.findByText("Loading saved computations…");
    expect(historyReads).toBe(2);
    scope.caseId = "case-2";
    scope.workspaceId = "ws-2";
    view.rerender(<ReconcilePage />);
    expect(retrySignal?.aborted).toBe(true);
    await act(async () => { resolveRetry(jsonResponse({ items: [savedResult] })); });
    await screen.findByText("No saved computations for this case.");
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    expect(screen.queryByTestId("network-error")).toBeNull();
    expect(posts(fetchMock)).toHaveLength(0);
  });

  test("resets claim version, citation selections, raw values, and result selection on claim change", async () => {
    const fetchMock = mockApi({ "GET /cases/case-1/computations": () => jsonResponse({ items: [savedResult] }) });
    render(<ReconcilePage />);
    await fillDraft();
    // Inspect an existing result while a separate draft is populated.
    fireEvent.change(screen.getByLabelText("saved computation"), { target: { value: "computation-1" } });
    expect(screen.getByTestId("reconcile-output")).toBeDefined();
    fireEvent.change(screen.getByLabelText("claim id"), { target: { value: "claim-2" } });
    expect((screen.getByLabelText("claim version id") as HTMLSelectElement).value).toBe("");
    expect(within(screen.getByLabelText("claim version id")).queryByRole("option", { name: /cv-1/ })).toBeNull();
    expect((screen.getByLabelText("permitted source") as HTMLSelectElement).value).toBe("");
    expect((screen.getByLabelText("invoiced source") as HTMLSelectElement).value).toBe("");
    expect((screen.getByLabelText("permitted") as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText("invoiced") as HTMLInputElement).value).toBe("");
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    await within(screen.getByLabelText("claim version id")).findByRole("option", { name: "Version 2 · cv-2" });
    fireEvent.change(screen.getByLabelText("claim version id"), { target: { value: "cv-2" } });
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    expect(posts(fetchMock)).toHaveLength(0);
  });

  test("backend rejection clears the selected output and preserves its real error", async () => {
    const fetchMock = mockApi({
      "GET /cases/case-1/computations": () => jsonResponse({ items: [savedResult] }),
      "POST /cases/case-1/computations": () => jsonResponse({ code: "invalid_input", detail: "Permitted quantity could not be parsed." }, 422),
    });
    render(<ReconcilePage />);
    await fillDraft();
    fireEvent.change(screen.getByLabelText("permitted"), { target: { value: "source text requiring review" } });
    fireEvent.click(screen.getByRole("button", { name: "Run quantity variance" }));
    await screen.findByTestId("api-error");
    expect(screen.getByTestId("reconcile-message").textContent).toBe("rejected: invalid_input Permitted quantity could not be parsed.");
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    expect(screen.getByText("No computation output was returned.")).toBeDefined();
    expect(posts(fetchMock)).toHaveLength(1);
  });

  test("case/workspace changes abort old reads and ignore their late results", async () => {
    let resolveOld!: (response: Response) => void;
    let oldSignal: AbortSignal | null | undefined;
    mockApi({
      "GET /cases/case-1/computations": (init) => {
        oldSignal = init?.signal;
        return new Promise<Response>((resolve) => { resolveOld = resolve; });
      },
      "GET /cases/case-2/claims": () => jsonResponse({ items: [] }),
      "GET /cases/case-2/sources": () => jsonResponse({ items: [] }),
      "GET /cases/case-2/computations": () => jsonResponse({ items: [] }),
    });
    const view = render(<ReconcilePage />);
    await chooseClaim();
    await chooseCitation("permitted");
    scope.caseId = "case-2";
    scope.workspaceId = "ws-2";
    view.rerender(<ReconcilePage />);
    expect(oldSignal?.aborted).toBe(true);
    expect((screen.getByLabelText("claim id") as HTMLSelectElement).value).toBe("");
    expect((screen.getByLabelText("permitted") as HTMLInputElement).value).toBe("");
    await act(async () => { resolveOld(jsonResponse({ items: [savedResult] })); });
    await screen.findByText("No saved computations for this case.");
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
    expect(screen.queryByRole("option", { name: /Permit.pdf/ })).toBeNull();
  });

  test("a stalled endpoint times out into ApiErrorView instead of remaining pending forever", async () => {
    vi.useFakeTimers();
    mockApi({ "GET /cases/case-1/computations": () => new Promise<Response>(() => {}) });
    render(<ReconcilePage />);
    expect(screen.getByText("Loading saved computations…")).toBeDefined();
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000); });
    expect(screen.getByTestId("network-error")).toBeDefined();
    expect(screen.getByText("The reconciliation API request timed out. Try reloading the page.")).toBeDefined();
    expect(screen.queryByTestId("reconcile-output")).toBeNull();
  });
});
