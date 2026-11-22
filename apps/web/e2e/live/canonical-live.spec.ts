import { readFileSync } from "node:fs";
import { expect, test } from "@playwright/test";
import { IDS_PATH } from "./setup";

/* Canonical LIVE journey (Phase-12 release gap T4).
 *
 * Unlike the stubbed specs, this runs against a REAL local backend
 * (migrated disposable PostgreSQL, AUTH_MODE=fake) through the real Next rewrite proxy:
 * browser -> Next /api/v1/* rewrite -> uvicorn -> PostgreSQL, authenticated
 * with the same x-test-issuer/subject seeded in setup.ts.
 *
 * Seeding uses only public HTTP endpoints (workspaces -> cases -> packs);
 * CI applies the frozen migrations with separate runtime and identity roles.
 * Fake identity remains explicitly non-production.
 *
 * The journey is deliberately thin and deterministic: status page, empty
 * claims board (read path through auth + RLS + serialization), claim
 * creation through the real UI form (write path + readback), and claim
 * detail rendering.
 */

interface LiveIds {
  workspaceId: string;
  caseId: string;
}

function liveIds(): LiveIds {
  return JSON.parse(readFileSync(IDS_PATH, "utf-8")) as LiveIds;
}

test("live canonical journey: status, board, create claim, detail", async ({ page }) => {
  const { workspaceId, caseId } = liveIds();

  // Web tier serves the status page.
  await page.goto("/");
  await expect(page.getByTestId("status")).toBeVisible();

  // The seeded workspace is active on first load: globalSetup writes it to
  // the web tier's env (server seeding), so no setup prompt appears.
  await expect(page.getByTestId("workspace-id")).toContainText(workspaceId);
  // The setup UI path works too: switch away and re-confirm through it.
  await page.getByRole("button", { name: "switch workspace" }).click();
  await expect(page.getByTestId("workspace-setup")).toBeVisible();
  await page.getByLabel("workspace id").fill(workspaceId);
  await page.getByRole("button", { name: "Use workspace" }).click();
  await expect(page.getByTestId("workspace-id")).toContainText(workspaceId);

  // Claims board loads through rewrite + auth + RLS. The page fetches on
  // demand: Refresh on a fresh case must return 200 through the whole chain
  // (browser -> Next rewrite -> API -> RLS -> serialization) with no error
  // view and an empty message (no claims yet, no "load failed").
  await page.goto(`/cases/${caseId}/claims`);
  await expect(page.getByRole("heading", { name: "Claim board" })).toBeVisible();
  const [readResponse] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.url().includes(`/api/v1/cases/${caseId}/claims`) && r.request().method() === "GET",
    ),
    page.getByRole("button", { name: "Refresh" }).click(),
  ]);
  expect(readResponse.ok()).toBeTruthy();
  await expect(page.getByTestId("claims-message")).toBeEmpty();
  await expect(page.getByTestId("api-error")).toHaveCount(0);

  // Create a claim through the real UI form (write path + readback).
  await page.getByLabel("claim title").fill("Live journey claim");
  await page.getByRole("button", { name: "New quantity-variance claim" }).click();
  await expect(page.getByTestId("claims-message")).toContainText("created claim");
  await expect(page.getByText("Live journey claim")).toBeVisible();

  // Claim detail renders the authoritative record.
  const claimId = (await page.getByTestId("claims-message").textContent())?.match(/created claim (\S+)/)?.[1];
  expect(claimId).toBeTruthy();
  await page.goto(`/cases/${caseId}/claims/${claimId}`);
  await expect(page.getByTestId("claim-title")).toContainText("Live journey claim");
});
