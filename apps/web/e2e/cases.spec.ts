import { expect, test } from "@playwright/test";

const CASES = [
  {
    id: "case-1",
    title: "Harbor review",
    status: "active",
    disclosure_status: "internal",
  },
  {
    id: "case-2",
    title: "Transit contract audit",
    status: "draft",
    disclosure_status: "internal",
  },
];

// Presentation-only fixtures must select a workspace explicitly. Real API
// verification lives in e2e/p0, not these existing stubbed journeys.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-1");
  });
});

test("case register lists visible cases with links into the case workspace", async ({ page }) => {
  await page.route("**/api/v1/ai/operations**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [{ operation: "candidate_evidence_link" }] }),
    }),
  );
  await page.route("**/api/v1/workspaces/*/cases", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: CASES, sort: "created_at" }),
    }),
  );

  await page.goto("/cases");

  await expect(page.getByTestId("cases-empty")).toHaveText("2 case(s)");
  await expect(page.getByTestId("case-row-case-1")).toBeVisible();
  await expect(page.getByTestId("case-row-case-1")).toHaveAttribute(
    "href",
    "/cases/case-1/claims",
  );
  await expect(page.getByTestId("case-row-case-2")).toContainText("Transit contract audit");
  await expect(page.getByTestId("case-row-case-2")).toContainText("draft");
  await expect(page.getByText("The register is empty")).toHaveCount(0);
});

test("empty case register keeps the explicit empty state", async ({ page }) => {
  await page.route("**/api/v1/ai/operations**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [{ operation: "candidate_evidence_link" }] }),
    }),
  );
  await page.route("**/api/v1/workspaces/*/cases", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], sort: "created_at" }),
    }),
  );

  await page.goto("/cases");

  await expect(page.getByTestId("cases-empty")).toHaveText(
    "No cases visible to your principal (Phase 1: membership-gated).",
  );
  await expect(page.getByText("The register is empty")).toBeVisible();
});

test("creating a case posts the title and exposes the returned case link", async ({ page }) => {
  let postedBody: unknown = null;
  await page.route("**/api/v1/ai/operations**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [{ operation: "candidate_evidence_link" }] }),
    }),
  );
  await page.route("**/api/v1/workspaces/*/cases", async (route) => {
    if (route.request().method() === "POST") {
      postedBody = route.request().postDataJSON();
      await route.fulfill({
        status: 201,
        contentType: "application/json",
        body: JSON.stringify({ id: "case-9", title: "Harbor review", status: "draft" }),
      });
      return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ items: [], sort: "created_at" }),
    });
  });

  await page.goto("/cases/new");
  await page.getByLabel("Title").fill("Harbor review");
  await page.getByRole("button", { name: "Create" }).click();

  await expect(page.getByTestId("new-case-message")).toHaveText("created");
  await expect(page.getByRole("link", { name: "Open case" })).toHaveAttribute(
    "href",
    "/cases/case-9/claims",
  );
  expect(postedBody).toEqual({ title: "Harbor review" });
});
