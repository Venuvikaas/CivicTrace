import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";

/* T5 AI proposal journeys with fully stubbed API data (no backend):
 * A. operations available -> request a proposal -> provenance appears ->
 *    accept with a reason -> authoritative accepted state appears.
 * B. operations endpoint reports unavailable -> the global banner appears
 *    and manual navigation (the cases board) remains usable.
 */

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
  ],
};

interface StubProposal {
  id: string;
  operation: string;
  model: string;
  model_revision: string;
  status: string;
}

async function stubAiApi(page: Page, opts: { opsStatus?: number } = {}): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
  const proposals: StubProposal[] = [];

  await page.route(
    (url) => url.pathname === "/api/v1/ai/operations",
    async (route) => {
      if (opts.opsStatus && opts.opsStatus >= 400) {
        return route.fulfill(json({ code: "forbidden", detail: "Access denied." }, opts.opsStatus));
      }
      return route.fulfill(json(OPERATIONS));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/ai/proposals",
    async (route) => route.fulfill(json({ items: proposals })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/ai/propose",
    async (route) => {
      const body = route.request().postDataJSON() as { operation?: string };
      const row: StubProposal = {
        id: "prop-1",
        operation: body.operation ?? "candidate_evidence_link",
        model: "fake-assistant-v1",
        model_revision: "fake-asst-rev-001",
        status: "proposed",
      };
      proposals.push(row);
      return route.fulfill(json(row, 201));
    },
  );
  await page.route(
    (url) => /^\/api\/v1\/ai\/proposals\/[^/]+\/(accept|dismiss)$/.test(url.pathname),
    async (route) => {
      const parts = new URL(route.request().url()).pathname.split("/");
      const id = parts[5];
      const kind = parts[6];
      const row = proposals.find((p) => p.id === id);
      if (!row) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      const body = (route.request().postDataJSON() ?? {}) as { reason?: string };
      if (kind === "accept") {
        if (!String(body.reason ?? "").trim()) {
          return route.fulfill(json({ code: "invalid_accept", detail: "acceptance requires a reviewer reason" }, 422));
        }
        row.status = "accepted";
        return route.fulfill(json({ proposal_id: row.id, status: "accepted", created: {} }));
      }
      row.status = "rejected";
      return route.fulfill(json({ id: row.id, status: "rejected" }));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/sources",
    async (route) => route.fulfill(json({ items: [] })),
  );
}

async function capture(page: Page, name: string): Promise<void> {
  const dir = resolve(process.cwd(), "test-results", "final-shots");
  mkdirSync(dir, { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(100);
  await page.screenshot({ path: resolve(dir, `${name}.png`), fullPage: true });
}

test("T5 proposal happy path: request, provenance, accept", async ({ page }) => {
  await stubAiApi(page);

  await page.goto("/cases/case-e2e/ai");
  await expect(page.getByTestId("ai-operation-candidate_evidence_link")).toBeVisible();
  await expect(page.getByTestId("ai-proposals-empty")).toBeVisible();
  await expect(page.getByTestId("ai-unavailable-banner")).toHaveCount(0);

  await page.getByTestId("ai-propose").click();
  await expect(page.getByTestId("ai-propose-message")).toBeVisible();
  await expect(page.getByTestId("ai-proposal-prop-1")).toBeVisible();
  const provenance = await page.getByTestId("ai-proposal-provenance-prop-1").textContent();
  expect(provenance).toContain("fake-assistant-v1");
  expect(provenance).toContain("fake-asst-rev-001");

  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture(page, "desktop-ai");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, "mobile-ai");
  await page.setViewportSize({ width: 1440, height: 1000 });

  await page.getByTestId("ai-reason-prop-1").fill("reviewed the candidates");
  await page.getByTestId("ai-accept-prop-1").click();
  await expect(page.getByTestId("ai-proposal-status-prop-1")).toContainText("accepted");
  await expect(page.getByTestId("ai-message-prop-1")).toContainText("accepted");
});

test("T5 unavailable: banner appears, manual workflow stays usable", async ({ page }) => {
  await stubAiApi(page, { opsStatus: 403 });

  await page.goto("/cases/case-e2e/ai");
  const banner = page.getByTestId("ai-unavailable-banner");
  await expect(banner).toBeVisible();
  await expect(banner).toContainText("AI unavailable — manual workflow remains available");

  // Manual navigation remains usable: the cases board still loads.
  await page.getByTestId("app-nav").getByText("Cases").click();
  await expect(page).toHaveURL(/\/cases$/);
});
