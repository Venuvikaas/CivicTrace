import { expect, test } from "@playwright/test";

test("SSR and hydration gate storage-only workspace selection across reload and switch", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error" && /hydrat|Minified React error/.test(message.text())) {
      errors.push(message.text());
    }
  });
  await page.route("**/api/v1/**", (route) => route.fulfill({ json: { items: [] } }));
  const response = await page.goto("/cases");
  expect(response?.status()).toBe(200);
  if (!response) throw new Error("Expected an SSR document response");
  expect(await response.text()).toContain("Loading workspace selection");
  await expect(page.getByTestId("workspace-required")).toBeVisible();
  await page.getByLabel("workspace id", { exact: true }).fill("synthetic-hydration-workspace");
  await page.getByRole("button", { name: "Use workspace", exact: true }).click();
  await expect(page.getByTestId("cases-empty")).toBeVisible();
  await page.reload();
  await expect(page.getByTestId("workspace-id")).toHaveText("synthetic-hydration-workspace");
  await expect(page.getByTestId("cases-empty")).toBeVisible();
  await page.getByRole("button", { name: "switch workspace", exact: true }).click();
  await expect(page.getByTestId("workspace-required")).toBeVisible();
  await expect(page.getByTestId("cases-empty")).toHaveCount(0);
  expect(errors).toEqual([]);
});
