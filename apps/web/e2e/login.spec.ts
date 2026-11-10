import { expect, test } from "@playwright/test";

test("account sign-in is accessible on desktop and mobile", async ({ page }, testInfo) => {
  await page.route("**/auth/session", route => route.fulfill({ status: 401, json: { code: "unauthorized" } }));
  for (const width of [1280, 375]) {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in to your casework" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Continue to sign in" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Continue to sign in" }).locator("..")).toHaveAttribute("method", "post");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.getByRole("region", { name: "CivicTrace account" }).screenshot({ path: testInfo.outputPath(`account-${width}.png`) });
  }
});

test("callback failure and unavailable identity stay explicit", async ({ page }) => {
  await page.route("**/auth/session", route => route.fulfill({ status: 401, json: { code: "unauthorized" } }));
  await page.goto("/login?error=sign_in_failed");
  await expect(page.getByRole("region", { name: "CivicTrace account" }).getByRole("alert")).toHaveText("Sign-in could not be completed. Please try again.");
  await page.unroute("**/auth/session");
  await page.route("**/auth/session", route => route.fulfill({ status: 503, json: { code: "authentication_unavailable" } }));
  await page.goto("/login");
  await expect(page.getByRole("region", { name: "CivicTrace account" }).getByRole("alert")).toContainText("Sign-in is currently unavailable");
  await expect(page.getByRole("button", { name: "Continue to sign in" })).toHaveCount(0);
});

test("signed-in account offers cases and explicit sign out", async ({ page, context, baseURL }) => {
  const cookieOrigin = new URL(baseURL ?? "http://localhost:3000");
  cookieOrigin.protocol = "https:";
  await context.addCookies([{ name: "__Host-ct_csrf", value: "a".repeat(43), url: cookieOrigin.origin + "/", secure: true, sameSite: "Strict" }]);
  await page.route("**/auth/session", route => route.fulfill({ json: { authenticated: true,
    user: { displayName: "Synthetic reviewer" }, expiresAt: Math.floor(Date.now() / 1000) + 120 } }));
  await page.goto("/login");
  await expect(page.getByText("Synthetic reviewer")).toBeVisible();
  await expect(page.getByRole("link", { name: "Open cases" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Sign out" })).toBeEnabled();
});
