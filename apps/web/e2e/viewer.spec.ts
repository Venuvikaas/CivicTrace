import { expect, test, type Page } from "@playwright/test";

/* T2 viewer journey with fully stubbed API data (no external services):
 * open a source -> viewer visible -> navigate -> overlay visible -> select a
 * region, plus a geometric assertion that a region box is positioned from its
 * backend bbox (not merely present/clickable). The PDF bytes are a minimal
 * generated 2-page document.
 */

function buildTwoPagePdf(): Uint8Array {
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
  const content = (text: string): string => {
    const stream = `BT /F1 24 Tf 72 720 Td (${text}) Tj ET`;
    return `<< /Length ${enc.encode(stream).length} >>\nstream\n${stream}\nendstream`;
  };
  push("%PDF-1.4\n");
  obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
  obj(2, "<< /Type /Pages /Kids [3 0 R 4 0 R] /Count 2 >>");
  obj(
    3,
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
      "/Resources << /Font << /F1 5 0 R >> >> /Contents 6 0 R >>",
  );
  obj(
    4,
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
      "/Resources << /Font << /F1 5 0 R >> >> /Contents 7 0 R >>",
  );
  obj(5, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  obj(6, content("Hello page 1"));
  obj(7, content("Hello page 2"));
  const xrefAt = length;
  push(`xref\n0 8\n0000000000 65535 f \n`);
  for (let n = 1; n <= 7; n += 1) {
    push(`${String(offsets[n]).padStart(10, "0")} 00000 n \n`);
  }
  push(`trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF`);
  const out = new Uint8Array(length);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

// Known page dimensions used by the fixture: MediaBox [0 0 612 792], no /Rotate.
const PAGE_W_PT = 612;
const PAGES = [
  { id: "page-1", page_index: 0, label: "1", width_pt: 612, height_pt: 792, rotation_deg: 0, readability: "ok", run_id: "r1" },
  { id: "page-2", page_index: 1, label: "2", width_pt: 612, height_pt: 792, rotation_deg: 0, readability: "ok", run_id: "r1" },
];

const REGIONS: Record<string, unknown[]> = {
  "page-1": [
    { id: "reg-1", kind: "text", bbox: [72, 72, 300, 120], effective_text: "Hello page 1", confidence: 0.95 },
  ],
  "page-2": [
    { id: "reg-2", kind: "text", bbox: [72, 200, 400, 260], effective_text: "Hello page 2", confidence: 0.8 },
  ],
};

// Page-2 region bbox in PDF points (top-left origin): [x0, y0, x1, y1].
const REGION_2_BBOX = [72, 200, 400, 260] as const;
// Allowed drift: layout/rounding between the DOM box and bbox * scale.
const GEOMETRY_TOLERANCE_PX = 1.5;

async function stubApi(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  const json = (body: unknown) => ({
    status: 200,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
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
      route.fulfill(json({ versions: [{ id: "ver-1", version_no: 1, status: "ready", processing_status: "complete" }] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-1/original",
    async (route) =>
      route.fulfill({
        status: 200,
        contentType: "application/pdf",
        body: Buffer.from(buildTwoPagePdf()),
      }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-1/pages",
    async (route) => route.fulfill(json({ items: PAGES })),
  );
  await page.route(
    (url) => /^\/api\/v1\/pages\/[^/]+\/regions$/.test(url.pathname),
    async (route) => {
      const pageId = route.request().url().split("/pages/")[1].split("/")[0];
      return route.fulfill(json({ items: REGIONS[pageId] ?? [] }));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/ver-1/diagnostics",
    async (route) => route.fulfill(json({ items: [] })),
  );
}

test("viewer journey: open source, navigate, overlay, select", async ({ page }) => {
  await stubApi(page);

  await page.goto("/cases/case-e2e/sources");
  await page.getByTestId("source-select").selectOption("src-1");
  await page.getByTestId("version-select").selectOption("ver-1");

  const viewer = page.getByTestId("document-viewer");
  await expect(viewer).toBeVisible();
  await expect(page.getByTestId("page-indicator")).toContainText("Page 1 of 2");

  const box1 = page.getByTestId("region-box-reg-1");
  await expect(box1).toBeVisible();
  await page.getByTestId("page-next").click();
  await expect(page.getByTestId("page-indicator")).toContainText("Page 2 of 2");
  const box2 = page.getByTestId("region-box-reg-2");
  await expect(box2).toBeVisible();

  await box2.click();
  const selected = page.getByTestId("selected-region");
  await expect(selected).toBeVisible();
  await expect(selected).toContainText("reg-2");
});

test("viewer geometry: region box position derives from backend bbox × display scale", async ({ page }) => {
  await stubApi(page);

  await page.goto("/cases/case-e2e/sources");
  await page.getByTestId("source-select").selectOption("src-1");
  await page.getByTestId("version-select").selectOption("ver-1");

  await expect(page.getByTestId("page-indicator")).toContainText("Page 1 of 2");
  await page.getByTestId("page-next").click();
  await expect(page.getByTestId("page-indicator")).toContainText("Page 2 of 2");

  const pageEl = page.getByTestId("pdf-page");
  const boxEl = page.getByTestId("region-box-reg-2");
  await expect(pageEl).toBeVisible();
  await expect(boxEl).toBeVisible();

  const pageBox = await pageEl.boundingBox();
  const regionBox = await boxEl.boundingBox();
  expect(pageBox).not.toBeNull();
  expect(regionBox).not.toBeNull();
  if (!pageBox || !regionBox) return;

  // Derive the scale from the rendered page itself (same known 612pt width
  // the backend/fixture uses), never from hardcoded viewport coordinates.
  expect(pageBox.width).toBeGreaterThan(0);
  const scale = pageBox.width / PAGE_W_PT;

  const [x0, y0, x1, y1] = REGION_2_BBOX;
  const expectedLeft = x0 * scale;
  const expectedTop = y0 * scale;
  const expectedWidth = (x1 - x0) * scale;
  const expectedHeight = (y1 - y0) * scale;

  const relLeft = regionBox.x - pageBox.x;
  const relTop = regionBox.y - pageBox.y;

  // A box wrongly pinned at (0,0) must fail these.
  expect(relLeft).toBeGreaterThan(1);
  expect(relTop).toBeGreaterThan(1);

  expect(Math.abs(relLeft - expectedLeft)).toBeLessThanOrEqual(GEOMETRY_TOLERANCE_PX);
  expect(Math.abs(relTop - expectedTop)).toBeLessThanOrEqual(GEOMETRY_TOLERANCE_PX);
  expect(Math.abs(regionBox.width - expectedWidth)).toBeLessThanOrEqual(GEOMETRY_TOLERANCE_PX);
  expect(Math.abs(regionBox.height - expectedHeight)).toBeLessThanOrEqual(GEOMETRY_TOLERANCE_PX);
});
