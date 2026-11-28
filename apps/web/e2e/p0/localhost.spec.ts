import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

async function workspace(request: APIRequestContext, name: string): Promise<string> {
  const response = await request.post("/api/v1/workspaces", { data: { name } });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()).id;
}

async function selectWorkspace(page: Page, id: string): Promise<void> {
  await page.getByLabel("workspace id", { exact: true }).fill(id);
  await page.getByRole("button", { name: "Use workspace", exact: true }).click();
  await expect(page.getByTestId("workspace-id")).toHaveText(id);
}

test("missing selection gates direct routes without exceptions", async ({ page, request }) => {
  const id = await workspace(request, "P0 route-gate workspace");
  const created = await request.post(`/api/v1/workspaces/${id}/cases`, {
    data: { title: "P0 route-gate case" },
  });
  expect(created.status()).toBe(201);
  const caseId = (await created.json()).id;
  const errors: string[] = [];
  const caseRequests: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/workspaces/") || request.url().includes("/api/v1/cases/")) {
      caseRequests.push(request.url());
    }
  });
  const sections = ["claims", "sources", "search", "upload", "timeline", "reconcile", "challenge", "ai", "export"];
  const paths = ["/cases", "/cases/new", ...sections.map((section) => `/cases/${caseId}/${section}`)];
  for (const path of paths) {
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    await expect(page.getByTestId("workspace-required")).toBeVisible();
    await expect(page.getByTestId("workspace-setup")).toBeVisible();
    await expect(page.getByTestId("global-error")).toHaveCount(0);
  }
  expect(errors).toEqual([]);
  expect(caseRequests).toEqual([]);
});

test("storage selection survives navigation, refresh and real UI case creation", async ({ page, request }) => {
  const id = await workspace(request, "P0 browser-create workspace");
  await page.goto("/cases");
  await selectWorkspace(page, id);
  await expect(page.getByTestId("cases-empty")).toContainText("No cases visible");
  await page.goto("/cases/new");
  await expect(page.getByTestId("workspace-id")).toHaveText(id);
  await page.getByLabel("Title", { exact: true }).fill("P0 browser-created case");
  const [response] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === "POST"
      && response.url().includes(`/workspaces/${id}/cases`)),
    page.getByRole("button", { name: "Create", exact: true }).click(),
  ]);
  expect(response.status(), await response.text()).toBe(201);
  const caseId = (await response.json()).id;
  await expect(page.getByRole("link", { name: "Open case", exact: true })).toHaveAttribute(
    "href", `/cases/${caseId}/claims`,
  );
  await page.goto("/cases");
  await expect(page.getByTestId(`case-row-${caseId}`)).toContainText("P0 browser-created case");
  await page.reload();
  await expect(page.getByTestId("workspace-id")).toHaveText(id);
  await expect(page.getByTestId(`case-row-${caseId}`)).toBeVisible();
  const direct = await request.get(`http://127.0.0.1:8000/api/v1/workspaces/${id}/cases`);
  expect(direct.status()).toBe(200);
  expect((await direct.json()).items.map((row: { id: string }) => row.id)).toContain(caseId);
  await expect(page.getByTestId("api-error")).toHaveCount(0);
});

test("switch clears prior page and replacement survives refresh", async ({ page, request }) => {
  const first = await workspace(request, "P0 switch-first workspace");
  const second = await workspace(request, "P0 switch-second workspace");
  const response = await request.post(`/api/v1/workspaces/${first}/cases`, {
    data: { title: "P0 first-workspace-only case" },
  });
  expect(response.status()).toBe(201);
  const caseId = (await response.json()).id;
  await page.goto("/cases");
  await selectWorkspace(page, first);
  await expect(page.getByTestId(`case-row-${caseId}`)).toBeVisible();
  await page.getByRole("button", { name: "switch workspace" }).click();
  await expect(page.getByTestId("workspace-required")).toBeVisible();
  await expect(page.getByTestId(`case-row-${caseId}`)).toHaveCount(0);
  await selectWorkspace(page, second);
  await expect(page.getByTestId("cases-empty")).toContainText("No cases visible");
  await page.reload();
  await expect(page.getByTestId("workspace-id")).toHaveText(second);
  await expect(page.getByTestId(`case-row-${caseId}`)).toHaveCount(0);
  await expect(page.getByTestId("api-error")).toHaveCount(0);
});
