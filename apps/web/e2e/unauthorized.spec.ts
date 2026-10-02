import { expect, test } from "@playwright/test";

/* A stubbed 403 from the API must surface an explicit access-denied state,
 * never an empty list or a bare status code.
 */
test("stubbed 403 renders access denied", async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  await page.route("**/api/**", async (route) => {
    await route.fulfill({
      status: 403,
      contentType: "application/json",
      body: JSON.stringify({
        type: "https://civictrace.example/problems/forbidden",
        title: "Forbidden",
        status: 403,
        code: "forbidden",
        detail: "no workspace membership",
        correlationId: "e2e-corr-1",
      }),
    });
  });
  await page.goto("/cases");
  await expect(page.getByTestId("access-denied")).toBeVisible();
  await expect(page.getByTestId("access-denied")).toContainText("Access denied");
});
