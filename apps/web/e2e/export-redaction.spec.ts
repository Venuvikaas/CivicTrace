import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { presentationSignature, presentationVerificationResult } from "./current-contract";

/* T6 export journeys with fully stubbed API data (no backend):
 * A. Blocked export: a claim that is not export-eligible -> the exact
 *    backend blocking reason renders -> no package is created and export
 *    cannot proceed.
 * B. Redaction/export happy path: inspect a proposed redaction, approve it,
 *    request an export for an eligible claim, approve disclosure, build,
 *    download+verify, and see the authoritative package status/result with
 *    the integrity-only disclaimer.
 */

interface StubPackage {
  id: string;
  claim_id: string;
  profile: string;
  status: string;
  error_code: string | null;
  requested_by: string | null;
  approved_by: string | null;
  snapshot_digest: string | null;
  manifest_digest: string | null;
  package_hash: string | null;
  signature: Record<string, unknown> | null;
  supersedes_package_id: string;
  disclosure_current: boolean;
  disclosure_problems: string[];
}

interface StubRedaction {
  id: string;
  target_type: string;
  target_id: string;
  pattern: string;
  status: string;
  approved_by: string | null;
}

async function stubT6Api(page: Page, opts: { claimState?: string } = {}): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });
  await page.route(
    (url) => url.pathname === "/api/v1/ai/operations",
    async (route) => route.fulfill(json({ items: [{ operation: "candidate_evidence_link" }] })),
  );
  const claimState = opts.claimState ?? "approved_for_export";
  const redactions: StubRedaction[] = [
    { id: "red-1", target_type: "region", target_id: "reg-1", pattern: "email", status: "proposed", approved_by: null },
  ];
  const packages: StubPackage[] = [];
  let pkgN = 0;

  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1",
    async (route) =>
      route.fulfill(
        json({ id: "claim-1", title: "Claim one", state: claimState, version_no: 1 }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/readiness/full",
    async (route) =>
      route.fulfill(
        json({
          unmet_gates: claimState === "approved_for_export" ? [] : ["claim is draft: move to evidence_gathering to begin"],
          ready: claimState === "approved_for_export",
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/disputes",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/alternatives",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/redactions",
    async (route) => route.fulfill(json({ items: redactions })),
  );
  await page.route(
    (url) => url.pathname.startsWith("/api/v1/redactions/") && url.pathname.endsWith("/approve"),
    async (route) => {
      const id = new URL(route.request().url()).pathname.split("/")[4];
      const row = redactions.find((r) => r.id === id);
      if (!row) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      row.status = "approved";
      row.approved_by = "tester";
      return route.fulfill(json({ id: row.id, status: row.status }));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/exports/request",
    async (route) => {
      if (claimState !== "approved_for_export") {
        return route.fulfill(
          json({ code: "not_approved", detail: `exports need approved snapshots (state=${claimState})` }, 422),
        );
      }
      pkgN += 1;
      const pkg: StubPackage = {
        id: `pkg-${pkgN}`, claim_id: "claim-1", profile: "standard", status: "requested",
        error_code: null, requested_by: "tester", approved_by: null,
        snapshot_digest: null, manifest_digest: null, package_hash: null,
        signature: null, supersedes_package_id: "", disclosure_current: false, disclosure_problems: [],
      };
      packages.push(pkg);
      return route.fulfill(json(pkg, 201));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/exports",
    async (route) => route.fulfill(json({ items: packages })),
  );
  await page.route(
    (url) => /^\/api\/v1\/exports\/[^/]+\/(approve|build)$/.test(url.pathname),
    async (route) => {
      const parts = new URL(route.request().url()).pathname.split("/");
      const pkgId = parts[4];
      const kind = parts[5];
      const pkg = packages.find((p) => p.id === pkgId);
      if (!pkg) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      const body = (route.request().postDataJSON() ?? {}) as { reason?: string };
      if (kind === "approve") {
        if (!String(body.reason ?? "").trim()) {
          return route.fulfill(json({ code: "invalid_approval", detail: "export approval requires a reason" }, 422));
        }
        pkg.approved_by = "tester";
        return route.fulfill(json(pkg));
      }
      if (!pkg.approved_by) {
        return route.fulfill(json({ code: "not_approved", detail: "package needs disclosure approval first" }, 422));
      }
      pkg.status = "ready";
      pkg.snapshot_digest = "snapdigest";
      pkg.manifest_digest = "manifestdigest";
      pkg.package_hash = "packagehash";
      pkg.signature = presentationSignature;
      pkg.disclosure_current = true;
      return route.fulfill(json(pkg));
    },
  );
  await page.route(
    (url) => /^\/api\/v1\/exports\/[^/]+\/download$/.test(url.pathname),
    async (route) =>
      route.fulfill({ status: 200, contentType: "application/zip", body: Buffer.from("ZIPBYTES") }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/exports/verify",
    async (route) =>
      route.fulfill(
        json(presentationVerificationResult),
      ),
  );
}

async function capture(page: Page, name: string): Promise<void> {
  const dir = resolve(process.cwd(), "test-results", "final-shots");
  mkdirSync(dir, { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(100);
  await page.screenshot({ path: resolve(dir, `${name}.png`), fullPage: true });
}

test("T6 blocked export: exact backend reason, nothing created", async ({ page }) => {
  await stubT6Api(page, { claimState: "evidence_gathering" });

  await page.goto("/cases/case-e2e/export");
  await expect(page.getByTestId("redaction-red-1")).toBeVisible();
  await page.getByTestId("export-claim-id").fill("claim-1");
  await page.getByTestId("export-load-claim").click();
  await expect(page.getByTestId("export-claim")).toBeVisible();
  await expect(page.getByTestId("export-ready-state")).toContainText("blocked");

  await page.getByTestId("export-request").click();
  await expect(page.getByText(/not_approved/)).toBeVisible();
  await expect(page.getByText(/state=evidence_gathering/)).toBeVisible();
  // No package was created: the list stays empty and no download exists.
  await expect(page.getByTestId("packages-empty")).toBeVisible();
  await expect(page.getByTestId("package-download-pkg-1")).toHaveCount(0);
});

test("T6 redaction/export happy path: approve, request, build, verify", async ({ page }) => {
  await stubT6Api(page);

  await page.goto("/cases/case-e2e/export");
  await expect(page.getByTestId("redaction-red-1")).toBeVisible();
  await page.getByTestId("export-claim-id").fill("claim-1");
  await page.getByTestId("export-load-claim").click();
  await expect(page.getByTestId("export-claim")).toBeVisible();
  await expect(page.getByTestId("export-ready-state")).toContainText("ready for challenge review");

  // Inspect and approve the proposed redaction.
  await expect(page.getByTestId("redaction-status-red-1")).toContainText("proposed");
  await page.getByTestId("redaction-approve-reason-red-1").fill("Reviewed the exact synthetic disclosure field");
  await page.getByTestId("redaction-approve-red-1").click();
  await expect(page.getByTestId("redaction-status-red-1")).toContainText("approved");

  // Request, approve disclosure, and build the export.
  await page.getByTestId("export-request").click();
  await expect(page.getByTestId("export-message")).toBeVisible();
  await expect(page.getByTestId("package-pkg-1")).toBeVisible();
  await expect(page.getByTestId("package-status-pkg-1")).toContainText("requested");
  await page.getByTestId("package-approve-reason-pkg-1").fill("disclosure reviewed");
  await page.getByTestId("package-approve-pkg-1").click();
  await page.getByTestId("package-build-pkg-1").click();
  await expect(page.getByTestId("package-status-pkg-1")).toContainText("ready");
  await expect(page.getByTestId("package-provenance-pkg-1")).toContainText("packagehash");

  // Download through the backend flow and verify integrity only.
  await page.getByTestId("package-download-pkg-1").click();
  await expect(page.getByTestId("package-verification-pkg-1")).toBeVisible();
  await expect(page.getByTestId("package-verdict-pkg-1")).toContainText("Package integrity valid — signer not externally trusted.");
  await expect(page.getByTestId("package-disclaimer-pkg-1")).toContainText("never claim truth");
  await expect(page.getByTestId("package-verdict-pkg-1")).not.toContainText(/finding/i);

  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture(page, "desktop-export");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, "mobile-export");
});
