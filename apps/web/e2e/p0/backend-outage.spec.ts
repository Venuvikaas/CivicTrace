import { expect, test } from "@playwright/test";

// Stop only your own local API before opting into this separate outage drill.
test("real backend outage gives actionable proxy diagnostics", async ({ page }) => {
  test.skip(process.env.P0_EXPECT_API_OUTAGE !== "1", "Requires intentionally stopped local API");
  const id = process.env.P0_WORKSPACE_ID;
  expect(id, "Supply a workspace id returned by the real local API").toBeTruthy();
  await page.addInitScript((workspaceId) => {
    window.localStorage.setItem("civictrace.workspaceId", workspaceId!);
  }, id);
  await page.goto("/cases");
  await expect(page.getByTestId("api-startup-help")).toContainText("local_dev.py doctor");
  await expect(page.getByTestId("global-error")).toHaveCount(0);
});
