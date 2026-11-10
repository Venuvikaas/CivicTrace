import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { reviewMetadata, valueProof } from "./current-contract";

/* T3 claim → evidence linking journey with fully stubbed API data:
 * open a claim -> requirements/coverage render -> pick a source version ->
 * T2 viewer opens with a region overlay -> select the region ->
 * candidate appears with provenance -> choose a role -> propose ->
 * confirm with a reason -> the confirmed link appears with provenance.
 * A second test proves a failed confirmation never looks successful.
 */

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
  const stream = `BT /F1 24 Tf 72 720 Td (Invoiced 1260 m) Tj ET`;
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
  push(`xref\n0 6\n0000000000 65535 f \n`);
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

interface StubLink {
  id: string;
  source_version_id: string;
  target_type: string;
  target_id: string;
  role: string;
  status: string;
  visual_verified?: boolean;
  reviewer?: string | null;
}

async function stubT3Api(
  page: Page,
  opts: { failConfirm?: boolean; seedConfirmedLink?: boolean } = {},
): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  await page.route((url) => url.pathname === "/api/v1/cases/case-e2e/evidence-verifications",
    (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ items: [valueProof] }) }));
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
  await page.route(
    (url) => url.pathname === "/api/v1/ai/operations",
    async (route) => route.fulfill(json({ items: [{ operation: "candidate_evidence_link" }] })),
  );
  const links: StubLink[] = [];
  let n = 0;
  if (opts.seedConfirmedLink) {
    links.push({
      id: "lnk-seeded",
      source_version_id: "sv-1",
      target_type: "region",
      target_id: "reg-1",
      role: "supports",
      status: "confirmed",
      visual_verified: true,
      reviewer: "reviewer-a",
    });
  }

  await page.route(
    (url) =>
      url.pathname === "/api/v1/cases/case-e2e/claims" &&
      url.searchParams.get("workspace_id") !== null,
    async (route) => {
      if (route.request().method() !== "GET") {
        return route.fulfill(json({ code: "unsupported", detail: "not part of this journey" }, 404));
      }
      return route.fulfill(
        json({
          items: [
            {
              id: "claim-1",
              title: "Invoiced quantity exceeds permitted",
              state: "evidence_gathering",
              version_no: 1,
              versions: [
                {
                  version_no: 1,
                  wording: "The invoiced quantity exceeds permitted.",
                  reason: "initial",
                },
              ],
            },
          ],
        }),
      );
    },
  );

  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1",
    async (route) =>
      route.fulfill(
        json({
          id: "claim-1",
          case_id: "case-e2e",
          template_id: "tmpl-1",
          title: "Invoiced quantity exceeds permitted",
          state: "evidence_gathering",
          version_no: 1,
          versions: [
            { id: "cv-1", version_no: 1, wording: "The invoiced quantity exceeds permitted.", reason: "initial", template_version: "1" },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/requirements",
    async (route) =>
      route.fulfill(
        json({
          items: [
            {
              id: "req-1",
              requirement_key: "invoiced-quantity",
              expected_class: "invoice",
              required: true,
              coverage: { id: "cov-1", state: "present" },
            },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/readiness/full",
    async (route) => route.fulfill(json({ unmet_gates: ["no confirmed evidence links on the current version"], ready: false, ...reviewMetadata() })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/templates",
    async (route) =>
      route.fulfill(
        json({
          items: [
            {
              id: "tmpl-1",
              template_key: "quantity-variance-v1",
              version: "1",
              claim_type: "quantity_variance",
              evidence_classes: [{ key: "invoice" }],
            },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/sources",
    async (route) =>
      route.fulfill(
        json({ items: [{ id: "src-1", source_type: "uploaded", original_filename: "scan.pdf" }] }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/src-1",
    async (route) =>
      route.fulfill(
        json({ versions: [{ id: "sv-1", version_no: 1, status: "ready", processing_status: "complete" }] }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/sv-1/original",
    async (route) =>
      route.fulfill({ status: 200, contentType: "application/pdf", body: Buffer.from(buildOnePagePdf()) }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/sv-1/pages",
    async (route) =>
      route.fulfill(
        json({
          items: [
            { id: "page-1", page_index: 0, label: "1", width_pt: 612, height_pt: 792, rotation_deg: 0, readability: "ok", run_id: "r1" },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/pages/page-1/regions",
    async (route) =>
      route.fulfill(
        json({
          items: [
            { id: "reg-1", kind: "text", bbox: [72, 72, 300, 120], effective_text: "Invoiced 1260 m", confidence: 0.9 },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/sv-1/diagnostics",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/regions/reg-1",
    async (route) =>
      route.fulfill(
        json({
          id: "reg-1",
          page_id: "page-1",
          bbox: [72, 72, 300, 120],
          normalized_text: "Invoiced 1260 m",
          confidence: 0.9,
          needs_visual_verification: false,
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claim-versions/cv-1/links" && url.searchParams.get("workspace_id") !== null,
    async (route) => {
      if (route.request().method() === "POST") {
        n += 1;
        const body = route.request().postDataJSON() as {
          source_version_id: string;
          target_type: string;
          target_id: string;
          role: string;
        };
        const row: StubLink = {
          id: `lnk-${n}`,
          source_version_id: body.source_version_id,
          target_type: body.target_type,
          target_id: body.target_id,
          role: body.role,
          status: "proposed",
        };
        links.push(row);
        return route.fulfill(json({ id: row.id, status: row.status }, 201));
      }
      return route.fulfill(json({ items: links }));
    },
  );
  await page.route(
    (url) => /^\/api\/v1\/links\/[^/]+\/(confirm|reject)$/.test(url.pathname),
    async (route) => {
      const pathname = new URL(route.request().url()).pathname;
      const parts = pathname.split("/");
      const linkId = parts[parts.length - 2];
      const kind = parts[parts.length - 1];
      const row = links.find((l) => l.id === linkId);
      if (!row) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      const body = (route.request().postDataJSON() ?? {}) as { reason?: string; visual_verified?: boolean };
      if (kind === "confirm") {
        expect(route.request().postDataJSON()).toMatchObject({ verification_id: valueProof.id });
        if (opts.failConfirm || !String(body.reason ?? "").trim()) {
          return route.fulfill(json({ code: "invalid_confirmation", detail: "confirmation requires a reason" }, 422));
        }
        row.status = "confirmed";
        row.visual_verified = Boolean(body.visual_verified);
        row.reviewer = "tester";
        return route.fulfill(json({ id: row.id, status: row.status }));
      }
      row.status = "rejected";
      return route.fulfill(json({ id: row.id, status: row.status }));
    },
  );
}

test("T3 journey: open claim, select region, propose with role, confirm", async ({ page }) => {
  await stubT3Api(page);

  await page.goto("/cases/case-e2e/claims/claim-1");
  await expect(page.getByTestId("claim-title")).toContainText("Invoiced quantity exceeds permitted");
  await expect(page.getByTestId("coverage-invoiced-quantity")).toContainText("present");
  await expect(page.getByTestId("links-empty")).toBeVisible();

  // The linking workspace auto-selects the first source/version.
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  const box = page.getByTestId("region-box-reg-1");
  await expect(box).toBeVisible();
  await box.click();

  // Candidate preserves provenance from the T2 selection.
  await expect(page.getByTestId("link-candidate")).toBeVisible();
  await expect(page.getByTestId("candidate-source-version")).toContainText("sv-1");
  await expect(page.getByTestId("candidate-page")).toContainText("page-1");
  await expect(page.getByTestId("candidate-region")).toContainText("reg-1");

  await page.getByTestId("link-role").selectOption("contradicts");
  await page.getByTestId("link-propose").click();
  await expect(page.getByTestId("propose-message")).toBeVisible();
  await expect(page.getByTestId("link-lnk-1")).toBeVisible();
  await expect(page.getByTestId("link-status-lnk-1")).toContainText("proposed");
  await expect(page.getByTestId("link-role-lnk-1")).toContainText("contradicts");
  const provenance = await page.getByTestId("link-provenance-lnk-1").textContent();
  expect(provenance).toContain("sv-1");
  expect(provenance).toContain("page-1");
  expect(provenance).toContain("reg-1");

  await page.getByTestId("link-reason-lnk-1").fill("matches the invoice line");
  await page.getByLabel("lnk-1 verification", { exact: true }).selectOption(valueProof.id);
  await page.getByTestId("link-confirm-lnk-1").click();
  await expect(page.getByTestId("link-status-lnk-1")).toContainText("confirmed");
  await expect(page.getByTestId("link-message-lnk-1")).toContainText("link confirmed");
  await expect(page.getByTestId("link-provenance-lnk-1")).toContainText("tester");
});

test("T3 failed confirmation never looks successful", async ({ page }) => {
  await stubT3Api(page, { failConfirm: true });

  await page.goto("/cases/case-e2e/claims/claim-1");
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  const box = page.getByTestId("region-box-reg-1");
  await expect(box).toBeVisible();
  await box.click();
  await page.getByTestId("link-propose").click();
  await expect(page.getByTestId("link-lnk-1")).toBeVisible();

  await page.getByTestId("link-reason-lnk-1").fill("looks right");
  await page.getByLabel("lnk-1 verification", { exact: true }).selectOption(valueProof.id);
  await page.getByTestId("link-confirm-lnk-1").click();
  await expect(page.getByText(/invalid_confirmation/)).toBeVisible();
  await expect(page.getByTestId("link-status-lnk-1")).toContainText("proposed");
  await expect(page.getByTestId("link-message-lnk-1")).toHaveCount(0);
});

async function captureClaims(page: Page, name: string): Promise<void> {
  const dir = resolve(process.cwd(), "test-results", "claims-shots");
  mkdirSync(dir, { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(100);
  await page.screenshot({ path: resolve(dir, `${name}.png`), fullPage: true });
}

test("claims register and dossier render at desktop and mobile widths", async ({ page }) => {
  test.setTimeout(180000);
  await stubT3Api(page, { seedConfirmedLink: true });

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/cases/case-e2e/claims");
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByTestId("claim-link-claim-1")).toBeVisible();
  const nav = page.getByTestId("case-nav");
  await expect(nav).toBeVisible();
  await expect(nav.getByRole("link", { name: "claims", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await captureClaims(page, "desktop-claims-register");

  await page.goto("/cases/case-e2e/claims/claim-1");
  await expect(page.getByTestId("claim-title")).toContainText(
    "Invoiced quantity exceeds permitted",
  );
  await expect(page.getByTestId("link-lnk-seeded")).toBeVisible();
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  await captureClaims(page, "desktop-claim-dossier");

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/cases/case-e2e/claims");
  await page.getByRole("button", { name: "Refresh" }).click();
  await expect(page.getByTestId("claim-link-claim-1")).toBeVisible();
  await captureClaims(page, "mobile-claims-register");

  await page.goto("/cases/case-e2e/claims/claim-1");
  await expect(page.getByTestId("claim-title")).toContainText(
    "Invoiced quantity exceeds permitted",
  );
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  await captureClaims(page, "mobile-claim-dossier");
});
