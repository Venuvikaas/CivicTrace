import { createHash } from "node:crypto";
import { mkdirSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";

const ROOT = resolve(__dirname, "../../../..");
const state = JSON.parse(readFileSync(resolve(ROOT, "var/local/investigation-demo/state.json"), "utf8"));
const screenshots = resolve(ROOT, "var/local/investigation-demo/screenshots");
mkdirSync(screenshots, { recursive: true });
const ws: string = state.workspace_id;
const caseId: string = state.case_id;
const claimId: string = state.claim_id;
const base = `/cases/${caseId}`;

test.beforeEach(async ({ page }) => {
  await page.addInitScript((workspaceId) => {
    if (!window.localStorage.getItem("civictrace.workspaceId")) {
      window.localStorage.setItem("civictrace.workspaceId", workspaceId);
    }
  }, ws);
});

test("actual populated case, claim and proposed evidence survive refresh", async ({ page }) => {
  await page.goto(base);
  await expect(page.getByTestId("synthetic-demo-notice")).toBeVisible();
  await expect(page.getByTestId("case-purpose")).toContainText("1260 m");
  await expect(page.getByTestId("overview-sources")).toContainText("01_synthetic_original_contract.pdf");
  await expect(page.getByTestId("overview-computations")).toContainText("60 m");
  await expect(page.getByTestId("demo-export-limitations")).toContainText("redaction");
  await page.screenshot({ path: resolve(screenshots, "01-case-overview.png"), fullPage: true });
  await page.goto(`${base}/claims`);
  await expect(page.getByTestId(`claim-link-${claimId}`)).toBeVisible();
  await page.getByTestId(`claim-link-${claimId}`).click();
  await expect(page.getByTestId("claim-wording")).toContainText("Potential 60 m");
  for (const link of Object.values(state.evidence_links) as { id: string }[]) {
    await expect(page.getByTestId(`link-status-${link.id}`)).toHaveText("proposed");
  }
  await page.reload();
  for (const link of Object.values(state.evidence_links) as { id: string }[]) {
    await expect(page.getByTestId(`link-provenance-${link.id}`)).toBeVisible();
  }
  await expect(page.getByTestId("coverage-acceptance")).toContainText("not present");
  await page.screenshot({ path: resolve(screenshots, "02-claim-dossier.png"), fullPage: true });
});

test("stored original PDF renders and actual region geometry matches at two zoom levels", async ({ page, request }) => {
  const document = state.documents.contract;
  const original = await request.get(`/api/v1/sources/versions/${document.version_id}/original?workspace_id=${ws}`);
  expect(original.status()).toBe(200);
  expect(createHash("sha256").update(await original.body()).digest("hex")).toBe(document.artifact_sha256);
  await page.goto(`${base}/sources`);
  await page.getByTestId("source-select").selectOption(document.source_id);
  await page.getByTestId("version-select").selectOption(document.version_id);
  await expect(page.getByTestId("page-indicator")).toContainText("Page 1 of 2");
  await page.getByTestId("page-next").click();
  const region = document.regions.find((region: { normalized_text: string }) => region.normalized_text === "1000 m");
  const frame = page.getByTestId("pdf-page");
  const box = page.getByTestId(`region-box-${region.id}`);
  await expect(frame).toBeVisible();
  await expect(box).toBeVisible();
  await expect.poll(() => page.getByTestId("pdf-canvas").evaluate((canvas: HTMLCanvasElement) => {
    const pixels = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
    let ink = 0;
    for (let i = 0; i < pixels.length; i += 64) if (pixels[i] < 180 && pixels[i + 3] > 0) ink++;
    return ink;
  })).toBeGreaterThan(100);
  for (let zoom = 0; zoom < 2; zoom++) {
    const pageBox = (await frame.boundingBox())!;
    const actual = (await box.boundingBox())!;
    const scale = pageBox.width / document.pages[1].width_pt;
    expect(Math.abs(actual.x - pageBox.x - region.bbox[0] * scale)).toBeLessThanOrEqual(3);
    expect(Math.abs(actual.y - pageBox.y - region.bbox[1] * scale)).toBeLessThanOrEqual(3);
    expect(Math.abs(actual.width - (region.bbox[2] - region.bbox[0]) * scale)).toBeLessThanOrEqual(3);
    expect(Math.abs(actual.height - (region.bbox[3] - region.bbox[1]) * scale)).toBeLessThanOrEqual(3);
    if (zoom === 0) await page.getByTestId("zoom-in").click();
  }
  await box.click();
  await expect(page.getByTestId("selected-region")).toContainText("1000 m");
  await page.getByTestId("zoom-reset").click();
  await expect.poll(async () => {
    const frameBox = (await frame.boundingBox())!;
    const viewerBox = (await page.getByTestId("document-viewer").boundingBox())!;
    return frameBox.width - viewerBox.width;
  }).toBeLessThanOrEqual(1);
  await page.screenshot({ path: resolve(screenshots, "03-original-pdf-region.png"), fullPage: true });
});

test("search produces actual corpus references and amendment timeline stays proposed", async ({ page }) => {
  await page.goto(`${base}/search`);
  await page.getByLabel("query", { exact: true }).fill("LI-042");
  const [response] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === "POST" && response.url().includes("/retrieval-runs")),
    page.getByRole("button", { name: "Search", exact: true }).click(),
  ]);
  expect(response.status()).toBe(201);
  const result = await response.json();
  expect(result.candidates.length).toBeGreaterThan(0);
  const allowed = Object.values(state.documents as Record<string, { version_id: string }>).map((document) => document.version_id);
  for (const candidate of result.candidates) expect(allowed).toContain(candidate.source_version_id);
  await page.screenshot({ path: resolve(screenshots, "04-search-evidence.png"), fullPage: true });
  await page.goto(`${base}/timeline`);
  await expect(page.getByText(state.supersession_proposal.id, { exact: false })).toBeVisible();
  await expect(page.getByText("proposed", { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: resolve(screenshots, "05-amendment-timeline.png"), fullPage: true });
});

test("reconciliation UI submits actual source-backed unverified inputs and persists provisional output", async ({ page }) => {
  await page.goto(`${base}/reconcile`);
  await page.getByLabel("claim id", { exact: true }).selectOption(claimId);
  await page.getByLabel("claim version id", { exact: true }).selectOption(state.claim_version_id);
  for (const [role, alias, raw] of [["permitted", "amendment", "1200 m"], ["invoiced", "invoice", "1260 m"]]) {
    const document = state.documents[alias];
    const region = document.regions.find((region: { normalized_text: string }) => region.normalized_text === raw);
    await page.getByLabel(`${role} source`, { exact: true }).selectOption(document.source_id);
    await page.getByLabel(`${role} source version`, { exact: true }).selectOption(document.version_id);
    await page.getByLabel(`${role} page`, { exact: true }).selectOption(region.page_id);
    await page.getByLabel(`${role} citation target`, { exact: true }).selectOption(`region:${region.id}`);
    await expect(page.getByLabel(role, { exact: true })).toHaveValue(raw);
  }
  const [response] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === "POST" && /\/computations\?/.test(response.url()), { timeout: 20000 }),
    page.getByRole("button", { name: "Run quantity variance", exact: true }).click(),
  ]);
  expect(response.status(), await response.text()).toBe(201);
  const result = await response.json();
  expect(result.state).toBe("provisional");
  expect(result.outputs.delta).toBe("60");
  expect(result.inputs.permitted.source_version_id).toBe(state.documents.amendment.version_id);
  expect(result.inputs.invoiced.source_version_id).toBe(state.documents.invoice.version_id);
  expect(result.inputs.permitted.verification).toBe("extracted_unverified");
  await page.reload();
  await page.getByLabel("saved computation", { exact: true }).selectOption(result.id);
  await expect(page.getByTestId("reconcile-delta")).toHaveText("60 m");
  await expect(page.getByTestId("reconcile-provisional-reasons")).toContainText("unverified");
  await page.screenshot({ path: resolve(screenshots, "06-provisional-reconciliation.png"), fullPage: true });
});

test("real browser upload exposes explicit processing and retains originals", async ({ page, request }) => {
  const workspace = await request.post("/api/v1/workspaces", { data: { name: "Live browser upload validation - synthetic" } });
  expect(workspace.status()).toBe(201);
  const workspaceId = (await workspace.json()).id;
  const created = await request.post(`/api/v1/workspaces/${workspaceId}/cases`, { data: { title: "Browser upload validation - synthetic" } });
  expect(created.status()).toBe(201);
  const auxiliaryCase = (await created.json()).id;
  await page.goto("/");
  await page.getByRole("button", { name: "switch workspace" }).click();
  await page.getByLabel("workspace id", { exact: true }).fill(workspaceId);
  await page.getByRole("button", { name: "Use workspace", exact: true }).click();
  await page.goto(`/cases/${auxiliaryCase}/upload`);
  await page.getByTestId("upload-file-input").setInputFiles(resolve(ROOT, state.documents.register.fixture_path));
  await page.getByRole("button", { name: "Upload + finalize", exact: true }).click();
  await expect(page.getByTestId("upload-session-status")).toBeVisible();
  const [runResponse] = await Promise.all([
    page.waitForResponse((response) => response.request().method() === "POST" && response.url().includes("/run?")),
    page.getByRole("button", { name: "Run processing", exact: true }).click(),
  ]);
  expect(runResponse.status()).toBe(200);
  const run = await runResponse.json();
  expect(run.state).toBe("succeeded");
  const persisted = await request.get(`/api/v1/sources/versions/${run.source_version_id}/original?workspace_id=${workspaceId}`);
  expect(persisted.status()).toBe(200);
  expect(createHash("sha256").update(await persisted.body()).digest("hex")).toBe(state.documents.register.artifact_sha256);
});

test("outsider cannot access case, sources, claims, original or search", async ({ request }) => {
  const headers = { "x-test-issuer": "civictrace-local-demo", "x-test-subject": "riverside-outsider-development" };
  for (const path of [
    `/cases/${caseId}?workspace_id=${ws}`,
    `/cases/${caseId}/sources?workspace_id=${ws}`,
    `/claims/${claimId}?workspace_id=${ws}`,
    `/sources/versions/${state.documents.invoice.version_id}/original?workspace_id=${ws}`,
  ]) {
    const response = await request.get(`/api/v1${path}`, { headers });
    expect([403, 404]).toContain(response.status());
    expect(await response.text()).not.toContain("1260 m");
  }
  const response = await request.post(`/api/v1/cases/${caseId}/retrieval-runs?workspace_id=${ws}`, { headers, data: { query_text: "LI-042" } });
  expect([403, 404]).toContain(response.status());
});

test("review, fake-AI provenance and export blocks remain truthful in the UI", async ({ page, request }) => {
  await page.goto(`${base}/challenge`);
  await page.getByTestId("challenge-claim-id").fill(claimId);
  await page.getByTestId("challenge-load").click();
  await expect(page.getByTestId("readiness-state")).toHaveText("blocked");
  await expect(page.getByTestId(`alternative-status-${state.alternative.id}`)).toContainText("unresolved");
  const blocked = await request.post(`/api/v1/claims/${claimId}/challenge/prepare?workspace_id=${ws}&case_id=${caseId}`, {
    headers: state.reviewer.headers,
  });
  expect(blocked.status()).toBe(422);
  await page.screenshot({ path: resolve(screenshots, "07-review-blockers.png"), fullPage: true });
  await page.goto(`${base}/ai`);
  await expect(page.getByTestId(`ai-proposal-provenance-${state.ai_proposal.id}`)).toContainText("fake-assistant-v1");
  await expect(page.getByTestId(`ai-proposal-status-${state.ai_proposal.id}`)).toHaveText("accepted");
  await page.screenshot({ path: resolve(screenshots, "08-fake-provider-proposal.png"), fullPage: true });
  await page.goto(`${base}/export`);
  await expect(page.getByTestId("export-audit-limitations")).toContainText("unresolved");
  await page.getByTestId("export-claim-id").fill(claimId);
  await page.getByTestId("export-load-claim").click();
  await expect(page.getByTestId("export-ready-state")).toContainText("blocked");
  const rejected = await request.post(`/api/v1/claims/${claimId}/exports/request?workspace_id=${ws}&case_id=${caseId}`, { data: {} });
  expect(rejected.status()).toBe(422);
  await expect(page.getByTestId("packages-empty")).toBeVisible();
  await page.screenshot({ path: resolve(screenshots, "09-export-blocked.png"), fullPage: true });
});
