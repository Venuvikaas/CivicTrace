import { test, expect } from "@playwright/test";
test("boot status", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("status")).toBeVisible();
});
