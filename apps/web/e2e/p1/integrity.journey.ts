import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type APIRequestContext, type APIResponse, type Page } from "@playwright/test";

const API = "http://127.0.0.1:8000/api/v1";
const roles = ["permitted", "invoiced"] as const;
type Role = typeof roles[number];
type Document = {
  source_id: string; version_id: string; target_id: string; page_id: string;
  raw: string; run_id: string; artifact_sha256: string;
};

async function json(response: APIResponse, status = 200) {
  expect(response.status(), `${response.url()}: ${await response.text()}`).toBe(status);
  return response.json();
}

async function selectCitation(page: Page, role: Role, document: Document) {
  await page.getByLabel(`${role} source`, { exact: true }).selectOption(document.source_id);
  await page.getByLabel(`${role} source version`, { exact: true }).selectOption(document.version_id);
  await page.getByLabel(`${role} page`, { exact: true }).selectOption(document.page_id);
  await page.getByLabel(`${role} citation target`, { exact: true }).selectOption(`region:${document.target_id}`);
  await expect(page.getByLabel(role, { exact: true })).toHaveValue(document.raw);
  await expect(page.getByLabel(`${role} verification`, { exact: true })).toBeEnabled();
}

async function runFromUi(page: Page) {
  const response = page.waitForResponse((r) => r.request().method() === "POST" && /\/computations\?/.test(r.url()));
  await page.getByRole("button", { name: "Run quantity variance", exact: true }).click();
  const received = await response;
  expect(received.status(), await received.text()).toBe(201);
  return received.json();
}

async function upload(request: APIRequestContext, ws: string, caseId: string, fixture: { path: string; raw: string; sha256: string }): Promise<Document> {
  const bytes = readFileSync(fixture.path);
  expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
  expect(createHash("sha256").update(bytes).digest("hex")).toBe(fixture.sha256);
  const created = await json(await request.post(`${API}/cases/${caseId}/upload-sessions?workspace_id=${ws}`, {
    data: {
      filename: fixture.path.split(/[\\/]/).pop(), declared_mime: "application/pdf", declared_size: bytes.length,
      source_type: "uploaded", access_basis: "Synthetic P1 browser fixture", idempotency_key: fixture.sha256,
    },
  }), 201);
  expect(created.backend).toBe("FilesystemObjectStore");
  const query = `workspace_id=${ws}&case_id=${caseId}`;
  await json(await request.put(`${API}/upload-sessions/${created.session_id}/bytes?${query}`, { data: bytes }));
  const finalized = await json(await request.post(`${API}/upload-sessions/${created.session_id}/finalize?${query}`, { data: {} }));
  expect(finalized.artifact_sha256).toBe(fixture.sha256);
  const run = await json(await request.post(`${API}/jobs/${finalized.job_id}/run?${query}`));
  expect(run.state).toBe("succeeded");
  const job = await json(await request.get(`${API}/jobs/${finalized.job_id}?workspace_id=${ws}`));
  for (const name of ["inspect", "render", "extract", "normalize"]) {
    expect(job.stages.find((stage: { name: string }) => stage.name === name)?.state).toBe("succeeded");
  }
  const pages = await json(await request.get(`${API}/sources/versions/${finalized.version_id}/pages?workspace_id=${ws}`));
  expect(pages.items).toHaveLength(1);
  const pageId = pages.items[0].id;
  const regions = await json(await request.get(`${API}/pages/${pageId}/regions?workspace_id=${ws}`));
  const values = regions.items.filter((r: { normalized_text: string }) => r.normalized_text === fixture.raw);
  expect(values, "Exact real native PDF quantity region").toHaveLength(1);
  expect(values[0].raw_text).toBe(fixture.raw);
  expect(values[0].run_id).toBe(run.id);
  const original = await request.get(`${API}/sources/versions/${finalized.version_id}/original?workspace_id=${ws}`);
  expect(original.status()).toBe(200);
  expect(createHash("sha256").update(await original.body()).digest("hex")).toBe(fixture.sha256);
  return { ...finalized, target_id: values[0].id, page_id: pageId, raw: fixture.raw, run_id: run.id };
}

test("P1 live: explicit human proofs and exact controls yield replayable 60 m; flags and incomplete review stay blocked", async ({ page, request }, testInfo) => {
  const runDir = process.env.P1_BROWSER_RUN_DIR;
  expect(runDir, "Run via scripts/p1-browser.py against its newly created disposable database").toBeTruthy();
  if (!runDir) throw new Error("P1_BROWSER_RUN_DIR is required; no external backend reuse is supported.");
  const fixture = JSON.parse(readFileSync(resolve(runDir, "fixture.json"), "utf8"));
  expect(fixture.profile).toBe("p1-browser-new-disposable-v1");
  expect(fixture.subject).toBe(process.env.P1_BROWSER_SUBJECT);
  expect(fixture.issuer).toBe("p1-browser-disposable");
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  const workspace = await json(await request.post(`${API}/workspaces`, { data: { name: "P1 disposable browser verification" } }), 201);
  const ws: string = workspace.id;
  const caseRow = await json(await request.post(`${API}/workspaces/${ws}/cases`, {
    data: { title: "P1 synthetic LI-042", purpose: "Real-browser evidence integrity verification", access_basis: "Synthetic disposable fixture" },
  }), 201);
  const caseId: string = caseRow.id;
  const query = `workspace_id=${ws}&case_id=${caseId}`;
  const members = await json(await request.get(`${API}/cases/${caseId}/members?workspace_id=${ws}`));
  expect(members.items).toHaveLength(1);
  expect(members.items[0]).toMatchObject({ role: "case_lead", status: "active" });
  const reviewerId: string = members.items[0].user_id;
  const documents = {} as Record<Role, Document>;
  for (const role of roles) documents[role] = await upload(request, ws, caseId, fixture.documents[role]);
  await json(await request.post(`${API}/packs/seed?workspace_id=${ws}`));
  await json(await request.post(`${API}/recipes/seed?workspace_id=${ws}`));
  const claim = await json(await request.post(`${API}/cases/${caseId}/claims?workspace_id=${ws}`, {
    data: {
      template_key: "quantity-variance-v1", title: "LI-042 synthetic quantity variance",
      wording: "Potential 60 m quantity variance requires review; acceptance evidence has not been collected.",
      assertion: { line_item_ref: "LI-042", permitted_quantity: "1200 m", invoiced_quantity: "1260 m", unit: "m" },
    },
  }), 201);
  const claimId: string = claim.id;
  const versionId: string = claim.versions.find((v: { version_no: number }) => v.version_no === claim.version_no).id;
  await testInfo.attach("disposable-fixture-scope", {
    body: JSON.stringify({ ...fixture, workspace_id: ws, case_id: caseId, claim_id: claimId, claim_version_id: versionId, reviewer_id: reviewerId, documents }, null, 2),
    contentType: "application/json",
  });

  await page.addInitScript((id) => window.localStorage.setItem("civictrace.workspaceId", id), ws);
  await page.goto(`/cases/${caseId}/reconcile`);
  await page.getByLabel("claim id", { exact: true }).selectOption(claimId);
  await page.getByLabel("claim version id", { exact: true }).selectOption(versionId);
  for (const role of roles) await selectCitation(page, role, documents[role]);
  const unverified = await runFromUi(page);
  expect(unverified.state).toBe("provisional");
  expect(unverified.outputs.delta).toBe("60");
  await expect(page.getByTestId("reconcile-provisional-reasons")).toContainText("no durable target-bound reviewer verification");

  const verificationIds = {} as Record<Role, string>;
  const controlIds = {} as Record<Role, string>;
  const verificationReasons = {} as Record<Role, string>;
  const controlReasons = {} as Record<Role, string>;
  for (const role of roles) {
    const document = documents[role];
    // Actually fetch and paint each authorized immutable original before the human action.
    await page.getByRole("button", { name: `Inspect ${role} source version`, exact: true }).click();
    const viewer = page.getByTestId("document-viewer");
    await expect(viewer.getByTestId("page-indicator")).toContainText("Page 1 of 1");
    await expect.poll(() => viewer.getByTestId("pdf-canvas").evaluate((canvas: HTMLCanvasElement) => {
      if (!canvas.width || !canvas.height) return 0;
      const pixels = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height).data;
      let ink = 0;
      for (let i = 0; i < pixels.length; i += 16) if (pixels[i] < 180 && pixels[i + 3] > 0) ink++;
      return ink;
    })).toBeGreaterThan(100);
    await viewer.getByTestId(`region-box-${document.target_id}`).click();
    await expect(viewer.getByTestId("selected-region")).toContainText(document.raw);
    await testInfo.attach(`${role}-native-pdf-inspected`, { body: await viewer.screenshot(), contentType: "image/png" });
    await page.getByRole("button", { name: `Inspect ${role} source version`, exact: true }).click();

    const form = page.locator(`[aria-label="${role} value verification"]`);
    await expect(page.getByLabel(`${role} verification`, { exact: true })).toHaveValue("");
    await expect(form.getByRole("button", { name: "Create value verification", exact: true })).toBeDisabled();
    await page.getByLabel(`${role} confirmed value`, { exact: true }).fill(document.raw);
    verificationReasons[role] = `Inspected the native synthetic PDF and exact LI-042 ${role} region: ${document.raw}.`;
    await page.getByLabel(`${role} verification reason`, { exact: true }).fill(verificationReasons[role]);
    await page.getByLabel(`${role} visually inspected`, { exact: true }).check();
    const response = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/evidence-verifications?"));
    await form.getByRole("button", { name: "Create value verification", exact: true }).click();
    const received = await response;
    expect(received.status(), await received.text()).toBe(201);
    const record = await received.json();
    expect(received.request().postDataJSON()).toEqual({
      source_version_id: document.version_id, target_type: "region", target_id: document.target_id,
      confirmed_value: document.raw, reason: verificationReasons[role], visually_verified: true,
    });
    expect(record).toMatchObject({
      current: true, reviewer_id: reviewerId, visually_verified: true, confirmed_value: document.raw,
      source_version_id: document.version_id, target_type: "region", target_id: document.target_id,
      processing_run_id: document.run_id,
    });
    expect(Number.isNaN(Date.parse(record.created_at))).toBe(false);
    verificationIds[role] = record.id;
    await expect(form).toContainText(`Server recorded verification ${record.id}`);
    // Creation must not auto-select the new record as authority.
    await expect(page.getByLabel(`${role} verification`, { exact: true })).toHaveValue("");
    await page.getByLabel(`${role} verification`, { exact: true }).selectOption(record.id);
    await expect(page.getByTestId("reconcile-provenance")).toContainText(record.id);

    const control = page.locator(`[aria-label="${role} exact controlling source selection"]`);
    await expect(control).toContainText('"line_item_ref": "LI-042"');
    await expect(page.getByLabel(`${role} record controlling selection`, { exact: true })).toBeDisabled();
    await page.getByLabel(`${role} exact controlling target`, { exact: true }).selectOption(`region:${document.target_id}`);
    await page.getByLabel(`${role} control line_item`, { exact: true }).fill("LI-042");
    await page.getByLabel(`${role} control scope label`, { exact: true }).fill("Synthetic LI-042 only");
    controlReasons[role] = `Exact ${role} source region applies to current LI-042 assertion; inspected ${document.raw}.`;
    await page.getByLabel(`${role} control reason`, { exact: true }).fill(controlReasons[role]);
    const controlResponse = page.waitForResponse((r) => r.request().method() === "POST" && /\/controlling-decisions\?/.test(r.url()));
    await page.getByLabel(`${role} record controlling selection`, { exact: true }).click();
    const controlled = await controlResponse;
    expect(controlled.status(), await controlled.text()).toBe(201);
    expect(controlled.request().postDataJSON()).toEqual({
      claim_id: claimId, claim_version_id: versionId, input_role: role, scope_label: "Synthetic LI-042 only",
      dimensions: { line_item: "LI-042" }, candidate_version_ids: [document.version_id], selected_version_id: document.version_id,
      selected_target: { source_version_id: document.version_id, target_type: "region", target_id: document.target_id, verification_id: record.id },
      reason: controlReasons[role],
    });
    const decision = await controlled.json();
    expect(decision.status).toBe("confirmed");
    controlIds[role] = decision.id;
    await expect(control).toContainText(`Server control decision ${decision.id}: confirmed`);
  }
  expect(verificationIds.permitted).not.toBe(verificationIds.invoiced);

  // Real controls and even existing real proofs must not lend authority to flags alone.
  const forgedInputs = Object.fromEntries(roles.map((role) => [role, {
    raw: documents[role].raw, source_version_id: documents[role].version_id, target_type: "region", target_id: documents[role].target_id,
    verification: "extracted_verified", reviewer: reviewerId, visually_verified: true, verified: true,
  }]));
  const forged = await json(await request.post(`${API}/cases/${caseId}/computations?workspace_id=${ws}`, {
    data: { recipe_key: "quantity_permitted_vs_invoiced", claim_id: claimId, claim_version_id: versionId, inputs: forgedInputs, tolerance: { absolute: "10" } },
  }), 201);
  expect(forged.state).toBe("provisional");
  expect(forged.outputs.delta).toBe("60");
  for (const role of roles) {
    expect(forged.inputs[role].verification).toBe("extracted_unverified");
    expect(forged.inputs[role].verification_id).toBe("");
    expect(forged.inputs[role].reviewer).toBe("");
    expect(forged.provisional_reasons).toContain(`${role}: input has no durable target-bound reviewer verification`);
  }

  const complete = await runFromUi(page);
  expect(complete.state).toBe("complete");
  expect(complete.recorded_state).toBe("complete");
  expect(complete.outputs).toMatchObject({ permitted: "1200 m", invoiced: "1260 m", delta: "60", delta_unit: "m", relative: "0.0500", exceeds_tolerance: true });
  expect(complete.provisional_reasons).toEqual([]);
  expect(complete.integrity_problems).toEqual([]);
  for (const role of roles) {
    expect(complete.inputs[role]).toMatchObject({
      verification_id: verificationIds[role], reviewer: reviewerId, processing_run_id: documents[role].run_id,
      control_decision_id: controlIds[role], source_version_id: documents[role].version_id, target_id: documents[role].target_id,
    });
  }
  await expect(page.getByTestId("reconcile-message")).toHaveText("complete: delta 60 m, exceeds=true");
  await expect(page.getByTestId("reconcile-delta")).toHaveText("60 m");
  const replay = await json(await request.post(`${API}/computations/${complete.id}/replay?${query}`));
  expect(replay).toMatchObject({ match: true, stored_digest: complete.result_digest, recomputed_digest: complete.result_digest, code_drift: false });

  await page.reload();
  await page.getByLabel("saved computation", { exact: true }).selectOption(complete.id);
  await expect(page.getByTestId("reconcile-delta")).toHaveText("60 m");
  await page.getByText("Inspect saved inputs, tolerance, assumptions, and digest", { exact: true }).click();
  await expect(page.getByTestId("reconcile-saved-details")).toContainText('"state": "complete"');
  for (const role of roles) await expect(page.getByTestId("reconcile-saved-details")).toContainText(verificationIds[role]);
  const saved = await json(await request.get(`${API}/computations/${complete.id}?workspace_id=${ws}`));
  expect(saved).toEqual(complete);
  const verifications = await json(await request.get(`${API}/cases/${caseId}/evidence-verifications?workspace_id=${ws}`));
  expect(verifications.items).toHaveLength(2);
  expect(verifications.items.every((v: { current: boolean }) => v.current)).toBe(true);
  const controls = await json(await request.get(`${API}/cases/${caseId}/controlling-decisions?workspace_id=${ws}`));
  expect(controls.items).toHaveLength(2);
  const audit = await json(await request.get(`${API}/cases/${caseId}/audit?workspace_id=${ws}`));
  const verificationAudit = audit.items.filter((event: { action: string }) => event.action === "evidence.value_verify");
  expect(verificationAudit).toHaveLength(2);
  for (const role of roles) {
    expect(verificationAudit.find((event: { object_id: string }) => event.object_id === verificationIds[role])).toMatchObject({ actor: reviewerId, reason: verificationReasons[role] });
    expect(controls.items.find((item: { id: string }) => item.id === controlIds[role])).toMatchObject({ reason: controlReasons[role], reviewer: reviewerId, input_role: role });
  }

  // Complete arithmetic is not complete evidence review: no evidence/coverage is invented.
  const readiness = await json(await request.get(`${API}/claims/${claimId}/readiness/full?${query}`));
  expect(readiness.ready).toBe(false);
  expect(readiness.unmet_gates).toContain("no confirmed evidence links on the current version");
  expect(readiness.unmet_gates.some((gate: string) => gate.startsWith("required evidence class unsearched:"))).toBe(true);
  expect(readiness.material_digest).toMatch(/^[a-f0-9]{64}$/);
  expect(readiness.quorum).toMatchObject({ eligible: 0, reviewers: [] });
  expect(readiness.quorum.required).toBeGreaterThanOrEqual(1);
  expect(readiness.snapshot_id).toBeNull();
  await page.goto(`/cases/${caseId}/challenge`);
  await page.getByTestId("challenge-claim-id").fill(claimId);
  await page.getByTestId("challenge-load").click();
  await expect(page.getByTestId("readiness-state")).toHaveText("blocked");
  await expect(page.getByTestId("review-material-status")).toContainText(readiness.material_digest);
  await expect(page.getByTestId("review-quorum")).toHaveText(`Eligible distinct reviewers: 0 / ${readiness.quorum.required} required`);
  await expect(page.getByTestId("decision-blocked")).toContainText("Freeze a snapshot before deciding.");
  await expect(page.getByTestId("challenge-decide")).toBeDisabled();
  const prepareResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/challenge/prepare?"));
  await page.getByTestId("snapshot-prepare").click();
  const rejected = await prepareResponse;
  expect(rejected.status(), await rejected.text()).toBe(422);
  const blocked = await rejected.json();
  expect(blocked.code).toBe("transition_blocked");
  expect(blocked.detail).toContain("ready_for_challenge");
  await expect(page.getByTestId("snapshot-id")).toHaveCount(0);
  await expect(page.getByTestId("challenge-decide")).toBeDisabled();
  const after = await json(await request.get(`${API}/claims/${claimId}/readiness/full?${query}`));
  expect(after.material_digest).toBe(readiness.material_digest);
  expect(after.quorum.eligible).toBe(0);
  expect(after.snapshot_id).toBeNull();
  expect(pageErrors).toEqual([]);
  await testInfo.attach("live-integrity-results", {
    body: JSON.stringify({ verificationIds, controlIds, unverified, forged, complete, replay, readiness, after, verificationAudit, controls }, null, 2),
    contentType: "application/json",
  });
  await testInfo.attach("current-review-blocked", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
});
