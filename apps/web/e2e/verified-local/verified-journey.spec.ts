import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test } from "@playwright/test";

test("upload, verify exact quantities, compute, and review a cited local summary", async ({ page }, testInfo) => {
  const statePath = process.env.CIVICTRACE_JOURNEY_STATE;
  if (!statePath) throw new Error("Set CIVICTRACE_JOURNEY_STATE to the strict guided-demo state file.");
  const state = JSON.parse(readFileSync(statePath, "utf8"));
  const { workspace_id: workspace, case_id: caseId, claim_id: claim, claim_version_id: version } = state;
  const base = `/cases/${caseId}`;
  const scope = `workspace_id=${workspace}&case_id=${caseId}`;
  await page.addInitScript((id) => localStorage.setItem("civictrace.workspaceId", id), workspace);
  await page.goto(`${base}/upload`);
  const invoice = Buffer.concat([
    readFileSync(resolve(__dirname, "../../../..", state.documents.invoice.fixture_path)),
    Buffer.from("\n% single-session acceptance copy\n"),
  ]);
  await page.getByTestId("upload-file-input").setInputFiles({
    name: "acceptance-invoice.pdf", mimeType: "application/pdf", buffer: invoice,
  });
  const finalized = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/finalize?"));
  await page.getByRole("button", { name: "Upload + finalize", exact: true }).click();
  const uploaded = await finalized;
  expect(uploaded.ok(), await uploaded.text()).toBe(true);
  const file = await uploaded.json();
  const processed = page.waitForResponse((response) =>
    response.request().method() === "POST" && response.url().includes("/run?"));
  await page.getByRole("button", { name: "Run processing", exact: true }).click();
  const run = await processed;
  expect((await run.json()).state).toBe("succeeded");
  const pages = await page.request.get(`/api/v1/sources/versions/${file.version_id}/pages?${scope}`);
  expect(pages.ok()).toBe(true);
  const [firstPage] = (await pages.json()).items;
  const regions = await page.request.get(`/api/v1/pages/${firstPage.id}/regions?${scope}`);
  expect(regions.ok()).toBe(true);

  const proofs: Record<string, string> = {};
  const selections: {
    role: string; quantity: string; sourceId: string; versionId: string;
    pageId: string; regionId: string; text: string;
  }[] = [];
  await page.goto(`${base}/reconcile`);
  await page.getByLabel("claim id", { exact: true }).selectOption(claim);
  await page.getByLabel("claim version id", { exact: true }).selectOption(version);
  for (const [role, quantity, source] of [
    ["permitted", "1200 m", state.documents.amendment],
    ["invoiced", "1260 m", { ...file, regions: (await regions.json()).items }],
  ] as const) {
    const region = source.regions.find((item: { normalized_text: string }) =>
      item.normalized_text.includes(quantity) && item.normalized_text !== quantity);
    expect(region, `prose region for ${role}`).toBeDefined();
    await page.getByLabel(`${role} source`, { exact: true }).selectOption(source.source_id);
    await page.getByLabel(`${role} source version`, { exact: true }).selectOption(source.version_id);
    await page.getByLabel(`${role} page`, { exact: true }).selectOption(region.page_id ?? firstPage.id);
    await page.getByLabel(`${role} citation target`, { exact: true }).selectOption(`region:${region.id}`);
    const form = page.getByLabel(`${role} value verification`, { exact: true });
    const extracted = form.getByLabel(`${role} extracted text`);
    await extracted.evaluate((field: HTMLTextAreaElement, value: string) => {
      const start = field.value.indexOf(value);
      if (start < 0) throw new Error("Quantity missing from extraction");
      field.focus();
      field.setSelectionRange(start, start + value.length);
    }, quantity);
    await form.getByRole("button", { name: "Use highlighted quantity" }).click();
    await expect(form.getByLabel(`${role} confirmed value`)).toHaveValue(quantity);
    await form.getByLabel(`${role} verification reason`).fill("Checked exactly against the synthetic PDF.");
    await form.getByLabel(`${role} visually inspected`).check();
    const recorded = page.waitForResponse((response) => response.request().method() === "POST"
      && response.url().includes("/evidence-verifications?"));
    await form.getByRole("button", { name: "Create value verification" }).click();
    const response = await recorded;
    expect(response.status(), await response.text()).toBe(201);
    const proof = await response.json();
    const text = region.normalized_text;
    const pageId = region.page_id ?? firstPage.id;
    const start = Array.from(text.slice(0, text.indexOf(quantity))).length;
    expect(proof).toMatchObject({
      source_version_id: source.version_id, target_type: "region", target_id: region.id,
      confirmed_value: quantity, original_value: text,
      text_span: { page_id: pageId, start, end: start + quantity.length },
    });
    proofs[role] = proof.id;
    selections.push({
      role, quantity, sourceId: source.source_id, versionId: source.version_id,
      pageId, regionId: region.id, text,
    });
    await form.getByLabel(`${role} verification`, { exact: true }).selectOption(proof.id);
  }
  const computed = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().includes("/computations?"));
  await page.getByRole("button", { name: "Run quantity variance", exact: true }).click();
  const result = await computed;
  expect(result.status(), await result.text()).toBe(201);
  const computation = await result.json();
  expect(computation.outputs.delta).toBe("60");
  expect(computation.state).toBe("provisional");
  for (const role of ["permitted", "invoiced"]) {
    expect(computation.inputs[role].verification_id).toBe(proofs[role]);
  }
  await expect(page.getByTestId("reconcile-delta")).toHaveText("60 m");

  const replay = await page.request.post(`/api/v1/computations/${computation.id}/replay?${scope}`);
  expect(replay.ok(), await replay.text()).toBe(true);
  expect(await replay.json()).toMatchObject({
    match: true, code_drift: false,
    stored_digest: computation.result_digest, recomputed_digest: computation.result_digest,
  });
  await page.reload();
  await page.getByLabel("saved computation", { exact: true }).selectOption(computation.id);
  const output = page.getByTestId("reconcile-output");
  await expect(output.getByTestId("reconcile-delta")).toHaveText("60 m");
  for (const { role, versionId, text, quantity } of selections) {
    await output.getByRole("button", { name: `Inspect ${role} citation` }).click();
    await expect(output.getByText(`Current verification · ${versionId}`, { exact: true })).toBeVisible();
    const passage = output.getByText(text, { exact: true });
    await expect(passage.locator("mark")).toHaveText(quantity);
  }
  await output.screenshot({ path: testInfo.outputPath("verified-computation.png") });

  await page.goto(`${base}/claims/${claim}`);
  const linked = new Map<string, typeof selections[number]>();
  for (const selection of selections) {
    await page.getByTestId("link-source").selectOption(selection.sourceId);
    await page.getByTestId("link-source-version").selectOption(selection.versionId);
    await page.getByTestId(`region-box-${selection.regionId}`).click();
    await expect(page.getByTestId("candidate-source-version")).toHaveText(selection.versionId);
    await expect(page.getByTestId("candidate-page")).toHaveText(selection.pageId);
    await expect(page.getByTestId("candidate-region")).toHaveText(selection.regionId);
    await expect(page.getByTestId("link-candidate")).toContainText(selection.text);
    const role = selection.role === "permitted" ? "supports" : "contextualizes";
    await page.getByTestId("link-role").selectOption(role);
    const proposed = page.waitForResponse((response) => response.request().method() === "POST"
      && response.url().includes(`/claim-versions/${version}/links?`));
    await page.getByTestId("link-propose").click();
    const link = await proposed;
    expect(link.ok(), await link.text()).toBe(true);
    const { id } = await link.json();
    await expect(page.getByTestId(`link-status-${id}`)).toHaveText("proposed");
    linked.set(id, selection);
  }
  const panel = page.getByRole("region", { name: "Local evidence summary" });
  for (const { text } of selections) {
    await panel.getByRole("checkbox", { name: text, exact: true }).check();
  }
  const requested = page.waitForResponse((response) => response.request().method() === "POST"
    && response.url().includes("/ai/propose?"), { timeout: 100000 });
  await panel.getByRole("button", { name: "Generate local summary" }).click();
  const response = await requested;
  expect(response.ok(), await response.text()).toBe(true);
  const summary = await response.json();
  expect(summary.status, JSON.stringify(summary.failure_reasons)).toBe("proposed");
  const proposal = panel.locator('[aria-label="Summary proposal"]');
  await expect(proposal).toContainText("1200 m", { timeout: 100000 });
  await expect(proposal).toContainText("1260 m");
  for (const [id, selection] of linked) {
    expect(Object.values(summary.citations)).toContainEqual(expect.objectContaining({
      link_id: id, source_version_id: selection.versionId,
      page_id: selection.pageId, target_id: selection.regionId, target_type: "region",
    }));
    const target = `#evidence-link-${id}`;
    await proposal.locator(`a[href="${target}"]`).first().click();
    await expect(page).toHaveURL((url) => url.hash === target);
    await expect(page.getByTestId(`link-confidence-${id}`)).toContainText(selection.text);
    await expect(page.locator(target)).toBeInViewport();
  }
  await panel.getByLabel("Summary review reason").fill("Compared both quantities with the cited evidence.");
  await panel.getByRole("button", { name: "Accept summary" }).click();
  await expect(proposal.getByText("accepted", { exact: true })).toBeVisible();
  await panel.screenshot({ path: testInfo.outputPath("accepted-summary.png") });
});
