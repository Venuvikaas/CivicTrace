import { mkdirSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { reviewMetadata } from "./current-contract";

/* T4 challenge/review journeys with fully stubbed API data (no backend):
 * A. open claim from the review queue -> inspect readiness/gates ->
 *    freeze snapshot -> check freshness -> record a challenge decision ->
 *    authoritative state refreshes.
 * B. propose an alternative -> decide it -> open a dispute -> resolve it ->
 *    all state reflected from stubbed authoritative responses.
 */

interface State {
  claimState: string;
  decisions: { id: string; review_type: string; decision: string; reviewer: string }[];
  alternatives: { id: string; text: string; category: string; status: string }[];
  disputes: { id: string; statement: string; status: string }[];
  snapshot: { id: string; status: string; version_no: number } | null;
}

async function stubT4Api(page: Page): Promise<void> {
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
  const state: State = {
    claimState: "ready_for_challenge",
    decisions: [],
    alternatives: [],
    disputes: [],
    snapshot: null,
  };
  let altN = 0;
  let dspN = 0;

  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/review-queue",
    async (route) =>
      route.fulfill(
        json({
          claims: [{ id: "claim-1", title: "Claim one", state: state.claimState, version_no: 1 }],
          disputes: state.disputes
            .filter((d) => d.status === "open")
            .map((d) => ({ id: d.id, claim_id: "claim-1", statement: d.statement })),
          alternatives: state.alternatives
            .filter((a) => ["proposed", "under_review"].includes(a.status))
            .map((a) => ({ id: a.id, claim_id: "claim-1", status: a.status })),
          snapshots:
            state.snapshot && state.snapshot.status === "active"
              ? [{ id: state.snapshot.id, claim_id: "claim-1", version_no: 1 }]
              : [],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1",
    async (route) =>
      route.fulfill(
        json({
          id: "claim-1",
          title: "Claim one",
          state: state.claimState,
          version_no: 1,
          versions: [{ id: "cv-1", version_no: 1, wording: "Neutral wording.", reason: "initial" }],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/readiness/full",
    async (route) => route.fulfill(json({ unmet_gates: [], ready: true, ...reviewMetadata(state.snapshot) })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/requirements",
    async (route) =>
      route.fulfill(
        json({
          items: [
            { id: "req-1", requirement_key: "invoice", expected_class: "invoice", required: true, coverage: { state: "present" } },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/decisions",
    async (route) => route.fulfill(json({ items: state.decisions })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/alternatives",
    async (route) => {
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON() as { text?: string; category?: string };
        altN += 1;
        const row = { id: `alt-${altN}`, text: body.text ?? "", category: body.category ?? "", status: "proposed" };
        state.alternatives.push(row);
        return route.fulfill(json({ id: row.id, status: row.status }, 201));
      }
      return route.fulfill(json({ items: state.alternatives }));
    },
  );
  await page.route(
    (url) => /^\/api\/v1\/alternatives\/[^/]+\/decide$/.test(url.pathname),
    async (route) => {
      const altId = new URL(route.request().url()).pathname.split("/")[4];
      const row = state.alternatives.find((a) => a.id === altId);
      if (!row) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      const body = route.request().postDataJSON() as { status?: string; reason?: string };
      if (!["rejected", "plausible", "unresolved"].includes(body.status ?? "")) {
        return route.fulfill(json({ code: "unsupported_type", detail: "unknown alternative status" }, 422));
      }
      if (!String(body.reason ?? "").trim()) {
        return route.fulfill(json({ code: "invalid_decision", detail: "alternative decisions require reasons" }, 422));
      }
      row.status = body.status as string;
      return route.fulfill(json({ id: row.id, status: row.status }));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/disputes",
    async (route) => {
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON() as { statement?: string };
        if (!String(body.statement ?? "").trim()) {
          return route.fulfill(json({ code: "invalid_dispute", detail: "dispute needs a statement" }, 422));
        }
        dspN += 1;
        const row = { id: `dsp-${dspN}`, statement: body.statement as string, status: "open" };
        state.disputes.push(row);
        return route.fulfill(json({ id: row.id, status: row.status }, 201));
      }
      return route.fulfill(json({ items: state.disputes }));
    },
  );
  await page.route(
    (url) => /^\/api\/v1\/disputes\/[^/]+\/resolve$/.test(url.pathname),
    async (route) => {
      const dspId = new URL(route.request().url()).pathname.split("/")[4];
      const row = state.disputes.find((d) => d.id === dspId);
      if (!row) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      const body = route.request().postDataJSON() as { resolution?: string; withdraw?: boolean };
      row.status = body.withdraw ? "withdrawn" : "resolved";
      return route.fulfill(json({ id: row.id, status: row.status }));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claim-versions/cv-1/links",
    async (route) =>
      route.fulfill(
        json({
          items: [
            { id: "lnk-1", source_version_id: "sv-1", target_type: "region", target_id: "reg-1", role: "supports", status: "confirmed", visual_verified: true, reviewer: "r1" },
          ],
        }),
      ),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/regions/reg-1",
    async (route) =>
      route.fulfill(json({ id: "reg-1", page_id: "page-1", confidence: 0.9, needs_visual_verification: false, normalized_text: "Invoiced 1260 m" })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/challenge/prepare",
    async (route) => {
      state.snapshot = { id: "snap-1", status: "active", version_no: 1 };
      return route.fulfill(json(state.snapshot));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/challenge/snap-1/freshness",
    async (route) =>
      route.fulfill(json({ fresh: true, reasons: [], status: state.snapshot?.status ?? "active", ...reviewMetadata(state.snapshot) })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/challenge/snap-1/decide",
    async (route) => {
      const body = route.request().postDataJSON() as { decision?: string; reason?: string };
      if (!["challenge_approved", "request_evidence"].includes(body.decision ?? "")) {
        return route.fulfill(json({ code: "unsupported_type", detail: "unknown challenge decision" }, 422));
      }
      if (!String(body.reason ?? "").trim()) {
        return route.fulfill(json({ code: "invalid_decision", detail: "challenge decisions require reasons" }, 422));
      }
      if (state.snapshot) state.snapshot.status = body.decision === "challenge_approved" ? "decided" : "superseded";
      state.claimState = body.decision === "challenge_approved" ? "reviewed" : "evidence_gathering";
      state.decisions.push({ id: "dec-1", review_type: "challenge", decision: body.decision as string, reviewer: "tester" });
      return route.fulfill(json({ id: "dec-1", decision: body.decision }));
    },
  );
}

async function capture(page: Page, name: string): Promise<void> {
  const dir = resolve(process.cwd(), "test-results", "final-shots");
  mkdirSync(dir, { recursive: true });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.waitForTimeout(100);
  await page.screenshot({ path: resolve(dir, `${name}.png`), fullPage: true });
}

test("T4 challenge/readiness flow: queue, gates, freeze, decide", async ({ page }) => {
  await stubT4Api(page);

  await page.goto("/cases/case-e2e/challenge");
  await expect(page.getByTestId("queue-claim-claim-1")).toBeVisible();
  await page.getByTestId("queue-open-claim-1").click();

  await expect(page.getByTestId("challenge-claim-title")).toContainText("Claim one");
  await expect(page.getByTestId("readiness-state")).toContainText("ready for challenge");
  await expect(page.getByTestId("gates-clear")).toBeVisible();
  await expect(page.getByTestId("challenge-link-lnk-1")).toBeVisible();

  await page.getByTestId("snapshot-prepare").click();
  await expect(page.getByTestId("snapshot-identity")).toBeVisible();
  await expect(page.getByTestId("snapshot-id")).toContainText("snap-1");
  await expect(page.getByTestId("snapshot-version")).toContainText("v1");
  await expect(page.getByTestId("snapshot-fresh")).toContainText("fresh");

  await page.getByTestId("challenge-reason").fill("evidence is sufficient");
  await page.getByTestId("challenge-decide").click();
  await expect(page.getByTestId("decision-message")).toContainText("challenge_approved");
  await expect(page.getByTestId("challenge-claim-meta")).toContainText("reviewed");
  await expect(page.getByTestId("decision-dec-1")).toContainText("challenge_approved");
  // M1: the frozen snapshot identity survives the post-decision refresh.
  await expect(page.getByTestId("snapshot-identity")).toBeVisible();
  await expect(page.getByTestId("snapshot-id")).toContainText("snap-1");
  await expect(page.getByTestId("snapshot-status")).toContainText("decided");

  await page.setViewportSize({ width: 1440, height: 1000 });
  await capture(page, "desktop-challenge");
  await page.setViewportSize({ width: 390, height: 844 });
  await capture(page, "mobile-challenge");
});

test("T4 dispute/alternative flow: propose, decide, open, resolve", async ({ page }) => {
  await stubT4Api(page);

  await page.goto("/cases/case-e2e/challenge");
  await expect(page.getByTestId("queue-claim-claim-1")).toBeVisible();
  await page.getByTestId("queue-open-claim-1").click();
  await expect(page.getByTestId("challenge-claim")).toBeVisible();

  await page.getByTestId("alternative-text").fill("Meter misread explains the variance.");
  await page.getByTestId("alternative-category").fill("measurement");
  await page.getByTestId("alternative-add").click();
  await expect(page.getByTestId("alternative-alt-1")).toBeVisible();
  await expect(page.getByTestId("alternative-status-alt-1")).toContainText("proposed");
  await page.getByTestId("alternative-decide-alt-1").selectOption("plausible");
  await page.getByTestId("alternative-reason-alt-1").fill("consistent with the logs");
  await page.getByTestId("alternative-confirm-alt-1").click();
  await expect(page.getByTestId("alternative-status-alt-1")).toContainText("plausible");

  await page.getByTestId("dispute-statement").fill("Scope of LI-042 is ambiguous.");
  await page.getByTestId("dispute-open").click();
  await expect(page.getByTestId("dispute-dsp-1")).toBeVisible();
  await expect(page.getByTestId("dispute-status-dsp-1")).toContainText("open");
  // M2: the review queue reloads without a page reload.
  await expect(page.getByTestId("queue-dispute-dsp-1")).toBeVisible();
  await page.getByTestId("dispute-resolution-dsp-1").fill("scope clarified with the requester");
  await page.getByTestId("dispute-resolve-dsp-1").click();
  await expect(page.getByTestId("dispute-status-dsp-1")).toContainText("resolved");
  await expect(page.getByTestId("queue-dispute-dsp-1")).toHaveCount(0);
});
