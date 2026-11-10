import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";
// Current P1 controls return no selected proof/control in this provisional fixture.

/* Evidence-tools slice: explicitly stubbed UI regression across the five
 * Case Ledger evidence routes, not live-backend evidence. Screenshots are written to
 * the ignored `test-results/evidence-shots` directory for manual review.
 */

const reconciliationInputs = {
  permitted: {
    raw: "1200 m", source_version_id: "ver-1", target_type: "region",
    target_id: "reg-1", verification: "extracted_unverified",
  },
  invoiced: {
    raw: "1260 m", source_version_id: "ver-invoice", target_type: "region",
    target_id: "reg-invoice", verification: "extracted_unverified",
  },
};
const provisionalComputation = {
  id: "computation-1", claim_id: "claim-1", claim_version_id: "cv-1",
  recipe_id: "recipe-quantity", state: "provisional", inputs: reconciliationInputs,
  outputs: { delta: "60", delta_unit: "m", exceeds_tolerance: true },
  tolerance: { absolute: "10", precedence: "absolute_first", rounding: "ROUND_HALF_UP" },
  assumptions: ["Absolute tolerance 10 in the permitted quantity unit."],
  warnings: [],
  provisional_reasons: [
    "permitted: required input is unverified extraction",
    "invoiced: required input is unverified extraction",
    "permitted: no confirmed controlling source (missing)",
  ],
  result_digest: "d".repeat(64), code_version: "reconcile-v1", supersedes_id: null,
};

function buildOnePagePdf(): Uint8Array {
  const enc = new TextEncoder();
  const chunks: Uint8Array[] = [];
  const offsets: number[] = [];
  let length = 0;
  const push = (s: string | Uint8Array): void => {
    const bytes = typeof s === "string" ? enc.encode(s) : s;
    chunks.push(bytes);
    length += bytes.length;
  };
  const obj = (n: number, body: string): void => {
    offsets[n] = length;
    push(`${n} 0 obj\n${body}\nendobj\n`);
  };
  const stream = "BT /F1 24 Tf 72 720 Td (Permitted quantity 1200 m) Tj ET";
  push("%PDF-1.4\n");
  obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
  obj(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>");
  obj(
    3,
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
      "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
  );
  obj(4, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  obj(5, `<< /Length ${enc.encode(stream).length} >>\nstream\n${stream}\nendstream`);
  const xrefAt = length;
  push("xref\n0 6\n0000000000 65535 f \n");
  for (let n = 1; n <= 5; n += 1) {
    push(`${String(offsets[n]).padStart(10, "0")} 00000 n \n`);
  }
  push(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF`);
  const out = new Uint8Array(length);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

async function stubEvidenceApi(page: Page): Promise<string[]> {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
  const computations: Array<typeof provisionalComputation> = [];
  const unexpectedRequests: string[] = [];
  // Registered first so specific stubs take precedence. Never fall through to live API data.
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/"),
    async (route) => {
      const request = `${route.request().method()} ${route.request().url()}`;
      unexpectedRequests.push(request);
      await route.fulfill(json({ code: "missing_ui_stub", detail: request }, 501));
    },
  );
  for (const endpoint of ["evidence-verifications", "controlling-decisions"]) {
    await page.route((url) => url.pathname === `/api/v1/cases/case-e2e/${endpoint}`,
      (route) => route.fulfill(json({ items: [] })));
  }
  await page.route(
    (url) => url.pathname === "/api/v1/ai/operations",
    async (route) => route.fulfill(json({ items: [{ operation: "candidate_evidence_link" }] })),
  );

  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/sources" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) =>
      route.fulfill(
        json({
          items: [
            {
              id: "src-1",
              source_type: "uploaded",
              access_basis: "lawfully obtained upload",
              original_filename: "contract-scan.pdf",
              duplicate_of_artifact: false,
            },
            {
              id: "src-2",
              source_type: "uploaded",
              access_basis: "public record",
              original_filename: "insurance-schedule.pdf",
              duplicate_of_artifact: true,
            },
            {
              id: "src-invoice",
              source_type: "uploaded",
              access_basis: "public record",
              original_filename: "invoice.pdf",
              duplicate_of_artifact: false,
            },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/src-1" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) =>
      route.fulfill(
        json({
          versions: [
            {
              id: "ver-1",
              version_no: 1,
              status: "ready",
              processing_status: "complete",
              asserted_effective_date: "2024-06-01",
            },
            {
              id: "ver-2",
              version_no: 2,
              status: "ready",
              processing_status: "complete",
              asserted_effective_date: "2025-01-15",
            },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-1/original",
    async (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/pdf",
        body: Buffer.from(buildOnePagePdf()),
      }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-1/pages" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) =>
      route.fulfill(
        json({
          items: [
            {
              id: "page-1",
              page_index: 0,
              label: "1",
              width_pt: 612,
              height_pt: 792,
              rotation_deg: 0,
              readability: "ok",
              run_id: "run-1",
            },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/pages/page-1/regions" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) =>
      route.fulfill(
        json({
          items: [
            {
              id: "reg-1",
              kind: "text",
              bbox: [72, 72, 360, 120],
              effective_text: "Permitted quantity 1200 m",
              raw_text: "Permitted quantity 1200 m",
              normalized_text: "Permitted quantity 1200 m",
              confidence: 0.96,
              needs_visual_verification: false,
            },
          ],
        }),
      ),
  );

  await page.route(
    (url) => url.pathname === "/api/v1/sources/src-invoice" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({
      id: "src-invoice",
      versions: [{ id: "ver-invoice", version_no: 1, status: "accepted", processing_status: "succeeded" }],
    })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-invoice/pages" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({ items: [{
      id: "page-invoice", page_index: 0, label: "1", width_pt: 612, height_pt: 792,
      rotation_deg: 0, readability: "ok", run_id: "run-invoice",
    }] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/pages/page-invoice/regions" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({ items: [{
      id: "reg-invoice", kind: "text", bbox: [72, 72, 360, 120],
      raw_text: "1260 m", normalized_text: "1260 m", effective_text: "1260 m",
      confidence: 0.96, needs_visual_verification: false,
    }] })),
  );
  await page.route(
    (url) => ["/api/v1/sources/versions/ver-1/tables", "/api/v1/sources/versions/ver-invoice/tables"].includes(url.pathname)
      && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-1/diagnostics",
    async (route) =>
      route.fulfill(
        json({
          items: [
            {
              id: "diag-1",
              run_id: "run-1",
              page_index: 0,
              code: "bbox_ok",
              detail: "Region remains inside the page frame.",
              acknowledged_by: "",
            },
            {
              id: "diag-2",
              run_id: "run-1",
              page_index: 0,
              code: "low_confidence",
              detail: "OCR confidence is below the advisory threshold.",
              acknowledged_by: "reviewer-a",
            },
          ],
        }),
      ),
  );

  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/retrieval-runs",
    async (route) =>
      route.fulfill(
        json({
          candidates: [
            {
              id: "cand-1",
              route: "lexical",
              source_version_id: "ver-1",
              target_type: "table_cell",
              target_id: "cell-1200",
              route_rank: 1,
              fused_rank: 1,
              fused_score: 0.91,
              matched_text: "Permitted quantity: 1200 m",
              superseded_warning: false,
              reason: { route_ranks: { lexical: 1, semantic: 3 } },
            },
            {
              id: "cand-2",
              route: "semantic",
              source_version_id: "ver-2",
              target_type: "clause",
              target_id: "clause-7-2",
              route_rank: 1,
              fused_rank: 2,
              fused_score: 0.74,
              matched_text: "Invoiced quantity shall not exceed the permitted quantity.",
              superseded_warning: true,
              reason: { route_ranks: { semantic: 1 } },
            },
          ],
          routes: ["lexical", "semantic"],
          errors: [{ route: "visual", detail: "visual index is not configured" }],
        }),
      ),
  );

  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/contracts" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({ items: [
      { id: "contract-1", identifier: "CTR-001", title: "Drainage works", status: "active" },
    ] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/contracts/contract-1/timeline" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) =>
      route.fulfill(
        json({
          contract: { id: "contract-1", identifier: "CTR-001" },
          documents: [
            {
              id: "doc-b",
              source_version_id: "ver-2",
              role: "amendment",
              asserted_effective_date: "2025-01-15",
            },
            {
              id: "doc-a",
              source_version_id: "ver-1",
              role: "original",
              asserted_effective_date: "2024-06-01",
            },
          ],
          clauses: [],
          relationships: [
            {
              id: "rel-1",
              earlier: "ver-1",
              later: "ver-2",
              status: "proposed",
              confidence: "exact",
              applicability: { line_item: "LI-042", milestone: "M-04" },
            },
          ],
          decisions: [],
        }),
      ),
  );

  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/claims" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({ items: [
      { id: "claim-1", title: "Invoiced quantity exceeds permitted", version_no: 1, state: "evidence_gathering" },
    ] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => route.fulfill(json({
      id: "claim-1", case_id: "case-e2e", title: "Invoiced quantity exceeds permitted", version_no: 1,
      versions: [{ id: "cv-1", version_no: 1, wording: "The invoiced quantity exceeds permitted." }],
    })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/computations" && url.searchParams.get("workspace_id") === "ws-e2e",
    async (route) => {
      if (route.request().method() === "GET") return route.fulfill(json({ items: computations }));
      expect(route.request().method()).toBe("POST");
      const result = { ...provisionalComputation, id: `computation-${computations.length + 1}` };
      computations.push(result);
      return route.fulfill(json(result, 201));
    },
  );

  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/upload-sessions",
    async (route) =>
      route.fulfill(
        json({ session_id: "sess-1", upload_url: "/api/v1/uploads/sess-1" }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/uploads/sess-1",
    async (route) => route.fulfill({ status: 200, body: "" }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/upload-sessions/sess-1/finalize",
    async (route) =>
      route.fulfill(
        json({
          source_id: "src-3",
          version_id: "ver-3",
          artifact_sha256: "a".repeat(64),
          duplicate_within_case: false,
          job_id: "job-3",
          status: "accepted",
        }),
      ),
  );
  return unexpectedRequests;
}

async function capture(page: Page, name: string): Promise<void> {
  const dir = resolve(process.cwd(), "test-results", "evidence-shots");
  mkdirSync(dir, { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(100);
  await page.screenshot({ path: resolve(dir, `${name}.png`), fullPage: true });
}

async function visitSources(page: Page): Promise<void> {
  await page.goto("/cases/case-e2e/sources");
  await page.getByTestId("source-select").selectOption("src-1");
  await page.getByTestId("version-select").selectOption("ver-1");
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  await expect(page.getByTestId("region-box-reg-1")).toBeVisible();
  await expect(page.getByTestId("viewer-message")).toContainText("2 diagnostic(s)");
}

async function visitUpload(page: Page): Promise<void> {
  await page.goto("/cases/case-e2e/upload");
  await page.getByTestId("upload-file-input").setInputFiles({
    name: "invoice.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("invoiced 1260 m"),
  });
  await page.getByRole("button", { name: "Upload + finalize" }).click();
  await expect(page.getByTestId("upload-message")).toContainText("accepted: src-3");
  await expect(page.getByTestId("upload-session-status")).toBeVisible();
}

async function visitSearch(page: Page): Promise<void> {
  await page.goto("/cases/case-e2e/search");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByTestId("search-message")).toContainText(
    "2 candidate(s) via lexical+semantic",
  );
  await expect(page.getByTestId("search-candidate-cand-1")).toBeVisible();
  await expect(page.getByText("route visual unavailable: visual index is not configured")).toBeVisible();
}

async function visitTimeline(page: Page): Promise<void> {
  await page.goto("/cases/case-e2e/timeline");
  await page.getByRole("combobox", { name: "Contract", exact: true }).selectOption("contract-1");
  await expect(page.getByRole("combobox", { name: "Contract", exact: true })).toHaveValue("contract-1");
  await expect(page.getByRole("option", { name: "CTR-001 — Drainage works (active)" })).toHaveCount(1);
  await page.getByRole("button", { name: "Load timeline" }).click();
  await expect(page.getByTestId("timeline-message")).toContainText(
    "case case-e2e: 2 version(s), 1 relationship(s)",
  );
  const records = page.getByTestId(/timeline-document-/);
  await expect(records).toHaveCount(2);
  await expect(records.first()).toHaveAttribute("data-testid", "timeline-document-doc-b");
  await expect(records.first()).toContainText("effective 2025-01-15");
  await expect(records.last()).toContainText("effective 2024-06-01");
  const relationships = page.getByTestId("timeline-relationships");
  await expect(relationships.getByText("proposed", { exact: true })).toBeVisible();
  await expect(relationships).toContainText("requires human review");
  await expect(relationships).toContainText('"line_item":"LI-042"');
  await expect(relationships.getByText("confirmed", { exact: true })).toHaveCount(0);
}

async function visitReconcile(page: Page): Promise<void> {
  await page.goto("/cases/case-e2e/reconcile");
  await expect(page.getByRole("button", { name: "Run quantity variance" })).toBeDisabled();
  await page.getByLabel("claim id", { exact: true }).selectOption("claim-1");
  await page.getByLabel("claim version id", { exact: true }).selectOption("cv-1");
  for (const role of ["permitted", "invoiced"] as const) {
    const input = reconciliationInputs[role];
    await page.getByLabel(`${role} source`, { exact: true }).selectOption(role === "permitted" ? "src-1" : "src-invoice");
    await page.getByLabel(`${role} source version`, { exact: true }).selectOption(input.source_version_id);
    await page.getByLabel(`${role} page`, { exact: true }).selectOption(role === "permitted" ? "page-1" : "page-invoice");
    await page.getByLabel(`${role} citation target`, { exact: true }).selectOption(`region:${input.target_id}`);
  }
  await expect(page.getByLabel("permitted", { exact: true })).toHaveValue("Permitted quantity 1200 m");
  await page.getByLabel("permitted", { exact: true }).fill("1200 m");
  await expect(page.getByLabel("invoiced", { exact: true })).toHaveValue("1260 m");
  const submitted = page.waitForRequest((request) =>
    request.method() === "POST" && new URL(request.url()).pathname === "/api/v1/cases/case-e2e/computations",
  );
  await page.getByRole("button", { name: "Run quantity variance" }).click();
  const request = await submitted;
  expect(new URL(request.url()).searchParams.get("workspace_id")).toBe("ws-e2e");
  expect(request.postDataJSON()).toEqual({
    recipe_key: "quantity_permitted_vs_invoiced", claim_id: "claim-1", claim_version_id: "cv-1",
    inputs: reconciliationInputs,
    tolerance: provisionalComputation.tolerance,
    assumptions: provisionalComputation.assumptions,
  });
  await expect(page.getByTestId("reconcile-message")).toContainText(
    "provisional: delta 60 m, exceeds=true",
  );
  await expect(page.getByTestId("reconcile-delta")).toHaveText("60 m");
  await expect(page.getByTestId("reconcile-output").getByText("provisional", { exact: true })).toBeVisible();
  await expect(page.getByTestId("reconcile-output").getByText("complete", { exact: true })).toHaveCount(0);
  for (const reason of provisionalComputation.provisional_reasons) {
    await expect(page.getByTestId("reconcile-provisional-reasons")).toContainText(reason);
  }
  await expect(page.getByTestId("reconcile-provenance")).toContainText("region / reg-1");
  await expect(page.getByTestId("reconcile-provenance")).toContainText("region / reg-invoice");
  await expect(page.getByTestId("reconcile-provenance")).toContainText("extracted_unverified");
  await page.getByText("Inspect saved inputs, tolerance, assumptions, and digest", { exact: true }).click();
  const saved = JSON.parse(await page.getByTestId("reconcile-saved-details").innerText());
  expect(saved).toMatchObject({ ...provisionalComputation, id: await page.getByLabel("saved computation").inputValue() });
}

test("stubbed evidence tools journey renders at desktop and mobile widths", async ({ page }) => {
  test.setTimeout(180000);
  const unexpectedRequests = await stubEvidenceApi(page);

  await page.setViewportSize({ width: 1440, height: 1000 });
  await visitSources(page);
  await capture(page, "desktop-sources");
  await visitUpload(page);
  await capture(page, "desktop-upload");
  await visitSearch(page);
  await capture(page, "desktop-search");
  await visitTimeline(page);
  await capture(page, "desktop-timeline");
  await visitReconcile(page);
  await capture(page, "desktop-reconcile");

  await page.setViewportSize({ width: 390, height: 844 });
  await visitSources(page);
  await capture(page, "mobile-sources");
  await visitUpload(page);
  await capture(page, "mobile-upload");
  await visitSearch(page);
  await capture(page, "mobile-search");
  await visitTimeline(page);
  await capture(page, "mobile-timeline");
  await visitReconcile(page);
  await capture(page, "mobile-reconcile");
  expect(unexpectedRequests, "All API traffic must use explicit UI stubs").toEqual([]);
});
