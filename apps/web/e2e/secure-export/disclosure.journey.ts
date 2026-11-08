import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { expect, test, type APIRequestContext, type APIResponse, type Page, type Response } from "@playwright/test";

const API = "http://127.0.0.1:8000/api/v1";
const PII = "engineer@example.test";
const runDir = process.env.SECURE_EXPORT_RUN_DIR!;
const issuer = "secure-export-browser-disposable";
const headers = (role: "A" | "B" | "C") => ({
  "x-test-issuer": issuer,
  "x-test-subject": process.env[`SECURE_EXPORT_SUBJECT_${role}`]!,
});
const hash = (bytes: Buffer) => createHash("sha256").update(bytes).digest("hex");
type Field = { field_id: string; path: string; value: unknown; redactable: boolean; content_digest: string };
type Document = { version_id: string; source_id: string; target_id: string; raw: string; verification_id: string; sha256: string };
type Scope = { ws: string; caseId: string; claimId: string; versionId: string; aId: string; bId: string; cId: string };

async function json(response: APIResponse | Response, status = 200) {
  expect(response.status(), `${response.url()}: ${await response.text()}`).toBe(status);
  return response.json();
}

async function bootstrap(request: APIRequestContext, label: string) {
  const ws = await json(await request.post(`${API}/workspaces`, { data: { name: `Disposable disclosure ${label}` } }), 201);
  const row = await json(await request.post(`${API}/workspaces/${ws.id}/cases`, {
    data: { title: `Synthetic LI-042 ${label}`, purpose: `Disclosure test contact ${PII}`, access_basis: "Synthetic disposable native PDFs" },
  }), 201);
  const members = await json(await request.get(`${API}/cases/${row.id}/members?workspace_id=${ws.id}`));
  expect(members.items).toHaveLength(1);
  expect(members.items[0]).toMatchObject({ role: "case_lead", status: "active" });
  return { ws: ws.id as string, caseId: row.id as string, userId: members.items[0].user_id as string };
}

async function upload(request: APIRequestContext, scope: Scope, path: string, raw: string): Promise<Document> {
  const { ws, caseId } = scope;
  const bytes = readFileSync(path);
  expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
  const sha256 = hash(bytes);
  const session = await json(await request.post(`${API}/cases/${caseId}/upload-sessions?workspace_id=${ws}`, {
    data: { filename: `${PII}-${path.split(/[\\/]/).pop()}`, declared_mime: "application/pdf", declared_size: bytes.length,
      source_type: "uploaded", access_basis: "Synthetic fixture", idempotency_key: sha256 },
  }), 201);
  expect(session.backend).toBe("FilesystemObjectStore");
  const query = `workspace_id=${ws}&case_id=${caseId}`;
  await json(await request.put(`${API}/upload-sessions/${session.session_id}/bytes?${query}`, { data: bytes }));
  const finalized = await json(await request.post(`${API}/upload-sessions/${session.session_id}/finalize?${query}`, { data: {} }));
  expect(finalized.artifact_sha256).toBe(sha256);
  const run = await json(await request.post(`${API}/jobs/${finalized.job_id}/run?${query}`));
  expect(run.state).toBe("succeeded");
  const job = await json(await request.get(`${API}/jobs/${finalized.job_id}?workspace_id=${ws}`));
  for (const name of ["inspect", "render", "extract", "normalize"]) {
    expect(job.stages.find((stage: { name: string }) => stage.name === name)?.state).toBe("succeeded");
  }
  const pages = await json(await request.get(`${API}/sources/versions/${finalized.version_id}/pages?workspace_id=${ws}`));
  expect(pages.items).toHaveLength(1);
  const regions = await json(await request.get(`${API}/pages/${pages.items[0].id}/regions?workspace_id=${ws}`));
  expect(regions.items.some((region: { normalized_text: string }) => region.normalized_text.includes(raw))).toBe(true);
  const tables = await json(await request.get(`${API}/sources/versions/${finalized.version_id}/tables?workspace_id=${ws}`));
  const cells = tables.items.flatMap((table: { cells: { id: string; normalized_value: string }[] }) => table.cells);
  const matches = cells.filter((cell: { normalized_value: string }) => cell.normalized_value === raw);
  expect(matches, "Real ruled native PDF quantity cell").toHaveLength(1);
  expect(cells.map((cell: { normalized_value: string }) => cell.normalized_value)).toContain("LI-042");
  const verification = await json(await request.post(`${API}/cases/${caseId}/evidence-verifications?workspace_id=${ws}`, {
    data: { source_version_id: finalized.version_id, target_type: "table_cell", target_id: matches[0].id,
      confirmed_value: raw, reason: `Inspected exact synthetic LI-042 cell ${raw}`, visually_verified: true },
  }), 201);
  expect(verification).toMatchObject({ current: true, reviewer_id: scope.aId, confirmed_value: raw,
    source_version_id: finalized.version_id, target_id: matches[0].id, processing_run_id: run.id });
  const saved = await json(await request.get(`${API}/cases/${caseId}/evidence-verifications?workspace_id=${ws}`));
  expect(saved.items.find((item: { id: string }) => item.id === verification.id)).toEqual(verification);
  return { version_id: finalized.version_id, source_id: finalized.source_id, target_id: matches[0].id,
    raw, verification_id: verification.id, sha256 };
}

async function renewReview(a: APIRequestContext, b: APIRequestContext, c: APIRequestContext, scope: Scope) {
  const { ws, caseId, claimId, versionId } = scope;
  const query = `workspace_id=${ws}&case_id=${caseId}`;
  const detail = await json(await a.get(`${API}/claims/${claimId}?workspace_id=${ws}`));
  if (["draft", "corrected", "unresolved"].includes(detail.state)) {
    await json(await a.post(`${API}/claims/${claimId}/transition?${query}`, { data: { to_state: "evidence_gathering" } }));
  }
  await json(await a.post(`${API}/claims/${claimId}/transition?${query}`, { data: { to_state: "ready_for_challenge" } }));
  const snapshot = await json(await b.post(`${API}/claims/${claimId}/challenge/prepare?${query}`));
  const before = await json(await a.get(`${API}/claims/${claimId}/readiness/full?${query}`));
  expect(before.quorum).toEqual({ required: 1, eligible: 0, reviewers: [] });
  // Author and challenger identity are real authenticated principals, never DTO flags.
  await json(await a.post(`${API}/challenge/${snapshot.id}/decide?${query}`, {
    data: { decision: "challenge_approved", reason: "Author cannot satisfy independent review" },
  }), 403);
  await json(await b.post(`${API}/claim-versions/${versionId}/wording-approval?${query}`, {
    data: { reason: "Neutral 60 m variance wording qualifies absent acceptance evidence and timing uncertainty" },
  }));
  await json(await b.post(`${API}/challenge/${snapshot.id}/decide?${query}`, {
    data: { decision: "challenge_approved", reason: "Checked exact amendment, invoice, 10 m fixture tolerance, source independence and absent acceptance" },
  }));
  const reviewed = await json(await a.get(`${API}/claims/${claimId}/readiness/full?${query}`));
  expect(reviewed.quorum).toEqual({ required: 1, eligible: 1, reviewers: [scope.bId] });
  expect(reviewed.snapshot_id).toBe(snapshot.id);
  expect(reviewed.material_digest).toBe(before.material_digest);
  await json(await b.post(`${API}/claims/${claimId}/approve-export?${query}`, {
    data: { reason: "Challenger cannot also approve the claim for export" },
  }), 403);
  await json(await c.post(`${API}/claims/${claimId}/approve-export?${query}`, {
    data: { reason: "Independent disclosure reviewer approves qualified wording against the current exact-material review" },
  }));
  const approved = await json(await a.get(`${API}/claims/${claimId}?workspace_id=${ws}`));
  expect(approved.state).toBe("approved_for_export");
  return reviewed;
}

async function loadClaim(page: Page, scope: Scope) {
  await page.goto(`/cases/${scope.caseId}/export`);
  await expect(page.getByTestId("export-invariant")).toContainText("never the truth");
  await page.getByTestId("export-claim-id").fill(scope.claimId);
  const inventoryResponse = page.waitForResponse((r) => r.request().method() === "GET" && r.url().includes("/disclosure-inventory?"));
  await page.getByTestId("export-load-claim").click();
  const inventory = await json(await inventoryResponse);
  expect(inventory).toMatchObject({ schema: "disclosure-inventory-v2", policy: "whole-field-redaction-v2" });
  await expect(page.getByTestId("export-claim-title")).toBeVisible();
  return inventory as { fields: Field[] };
}

test.describe.serial("real secure disclosure", () => {
  test("whole-field redaction, renewed P1 review, signed disclosure, external trust and stale download denial", async ({ page, context, browser, playwright }, testInfo) => {
    expect(runDir, "Use scripts/secure_export_browser.py").toBeTruthy();
    expect(process.env.CIVICTRACE_EXPORT_PRIVATE_KEY, "Signing secret must never reach Playwright/Next").toBeUndefined();
    const fixture = JSON.parse(readFileSync(resolve(runDir, "fixture.json"), "utf8"));
    expect(Object.keys(fixture).sort()).toEqual(["documents", "fingerprint", "public_key_hex"]);
    expect(fixture.fingerprint).toBe(hash(Buffer.from(fixture.public_key_hex, "hex")));
    const requests = await Promise.all((["A", "B", "C"] as const).map((role) => playwright.request.newContext({ extraHTTPHeaders: headers(role) })));
    const [a, b, c] = requests;
    const disclosure = await browser.newContext({ baseURL: "http://127.0.0.1:3000", extraHTTPHeaders: headers("C"), viewport: { width: 1600, height: 1100 } });
    const cPage = await disclosure.newPage();
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(error.message));
    cPage.on("pageerror", (error) => errors.push(error.message));
    try {
      const primary = await bootstrap(a, "A");
      const reviewer = await bootstrap(b, "B identity");
      const approver = await bootstrap(c, "C identity");
      const scope: Scope = { ws: primary.ws, caseId: primary.caseId, claimId: "", versionId: "",
        aId: primary.userId, bId: reviewer.userId, cId: approver.userId };
      expect(new Set([scope.aId, scope.bId, scope.cId]).size).toBe(3);
      const { ws, caseId } = scope;
      const query = `workspace_id=${ws}&case_id=${caseId}`;
      for (const [user_id, role] of [[scope.bId, "reviewer"], [scope.cId, "disclosure_reviewer"]]) {
        await json(await a.post(`${API}/cases/${caseId}/members?workspace_id=${ws}`, { data: { user_id, role, status: "active" } }), 201);
      }
      const members = await json(await a.get(`${API}/cases/${caseId}/members?workspace_id=${ws}`));
      expect(members.items).toHaveLength(3);
      for (const [id, role] of [[scope.aId, "case_lead"], [scope.bId, "reviewer"], [scope.cId, "disclosure_reviewer"]]) {
        expect(members.items.find((member: { user_id: string }) => member.user_id === id)).toMatchObject({ role, status: "active" });
      }
      const key = await json(await a.post(`${API}/export/keys?workspace_id=${ws}`, { data: { public_key_hex: fixture.public_key_hex } }), 201);
      expect(key.key_id).toBe(`ed25519-${fixture.fingerprint}`);
      await json(await a.post(`${API}/packs/seed?workspace_id=${ws}`));
      await json(await a.post(`${API}/recipes/seed?workspace_id=${ws}`));
      const claim = await json(await a.post(`${API}/cases/${caseId}/claims?workspace_id=${ws}`, { data: {
        template_key: "quantity-variance-v1", title: `LI-042 review contact ${PII}`,
        wording: `Potential 60 m variance against the amended schedule under the fixture tolerance; acceptance evidence is not present in the collected corpus and timing remains unresolved. Contact ENGINEER@EXAMPLE.TEST.`,
        assertion: { line_item_ref: "LI-042", permitted_quantity: "1200 m", invoiced_quantity: "1260 m", unit: "m" },
      } }), 201);
      scope.claimId = claim.id;
      scope.versionId = claim.versions[0].id;
      const { claimId, versionId } = scope;
      const documents = {
        original: await upload(a, scope, fixture.documents.original, "1000 m"),
        amendment: await upload(a, scope, fixture.documents.amendment, "1200 m"),
        invoice: await upload(a, scope, fixture.documents.invoice, "1260 m"),
      };
      for (const [role, doc] of Object.entries(documents)) {
        const link = await json(await a.post(`${API}/claim-versions/${versionId}/links?${query}`, { data: {
          source_version_id: doc.version_id, target_type: "table_cell", target_id: doc.target_id,
          role: role === "original" ? "contextualizes" : "supports",
        } }), 201);
        expect(link.status).toBe("proposed");
        const confirmed = await json(await a.post(`${API}/links/${link.id}/confirm?${query}`, { data: {
          reason: "Checked exact native PDF quantity cell; original is context, amendment is the controlling candidate",
          visual_verified: true, verification_id: doc.verification_id,
        } }));
        expect(confirmed.status).toBe("confirmed");
      }
      const inputs: Record<string, object> = {};
      for (const [role, doc] of [["permitted", documents.amendment], ["invoiced", documents.invoice]] as const) {
        const selected = { source_version_id: doc.version_id, target_type: "table_cell", target_id: doc.target_id, verification_id: doc.verification_id };
        const control = await json(await a.post(`${API}/controlling-decisions?${query}`, { data: {
          claim_id: claimId, claim_version_id: versionId, input_role: role, scope_label: "M-04 / LI-042 only",
          dimensions: { line_item: "LI-042" },
          candidate_version_ids: role === "permitted" ? [documents.original.version_id, doc.version_id] : [doc.version_id],
          selected_version_id: doc.version_id, selected_target: selected,
          reason: role === "permitted" ? "A2 explicitly replaces original LI-042 1000 m with 1200 m effective 2024-06-01; original remains contextual" : "Exact INV-007 LI-042 invoiced cell 1260 m",
        } }), 201);
        expect(control.status).toBe("confirmed");
        inputs[role] = { ...selected, raw: doc.raw, verification: "extracted_verified" };
      }
      const computation = await json(await a.post(`${API}/cases/${caseId}/computations?workspace_id=${ws}`, { data: {
        recipe_key: "quantity_permitted_vs_invoiced", claim_id: claimId, claim_version_id: versionId, inputs,
        tolerance: { absolute: "10", precedence: "absolute_first", rounding: "ROUND_HALF_UP" }, assumptions: [],
      } }), 201);
      expect(computation).toMatchObject({ state: "complete", provisional_reasons: [], integrity_problems: [],
        outputs: { permitted: "1200 m", invoiced: "1260 m", delta: "60", delta_unit: "m", relative: "0.0500", exceeds_tolerance: true } });
      const replay = await json(await a.post(`${API}/computations/${computation.id}/replay?${query}`));
      expect(replay).toMatchObject({ match: true, code_drift: false, stored_digest: computation.result_digest, recomputed_digest: computation.result_digest });

      const requirements = await json(await a.get(`${API}/claims/${claimId}/requirements?workspace_id=${ws}`));
      const acceptance = requirements.items.find((req: { requirement_key: string }) => req.requirement_key === "acceptance");
      expect(acceptance).toBeTruthy();
      const recordsRequest = await json(await a.post(`${API}/claims/${claimId}/records-requests?${query}`, { data: {
        title: "Request final acceptance certificate; absence from collected corpus is not nonexistence", requirement_id: acceptance.id, assignee: scope.bId,
      } }), 201);
      for (const req of requirements.items) {
        const absent = ["acceptance", "measurement"].includes(req.requirement_key);
        await json(await a.post(`${API}/requirements/${req.id}/coverage?${query}`, { data: {
          state: absent ? "not_present_in_corpus" : "present",
          search_scope: "All three original/A2/invoice native PDFs, their regions and cells; no acceptance or measurement record collected",
          reason: absent ? "Not present in the collected corpus; records follow-up remains open" : `Checked synthetic ${req.requirement_key} in native documents including units and fixture tolerance`,
        } }));
      }
      const requestsReadback = await json(await a.get(`${API}/claims/${claimId}/records-requests?workspace_id=${ws}`));
      expect(requestsReadback.items.find((item: { id: string }) => item.id === recordsRequest.id)).toMatchObject({ assignee: scope.bId, requirement_id: acceptance.id, status: "open" });
      const alternative = await json(await a.post(`${API}/claims/${claimId}/alternatives?${query}`, { data: {
        text: "Measurement or approval timing may explain the variance; acceptance record has not been collected", category: "timing",
      } }), 201);
      await json(await b.post(`${API}/alternatives/${alternative.id}/decide?${query}`, { data: { status: "plausible", reason: "Timing is plausible and unresolved in this bounded three-document corpus" } }));
      const initialReview = await renewReview(a, b, c, scope);
      await context.setExtraHTTPHeaders(headers("A"));
      await page.addInitScript((id) => localStorage.setItem("civictrace.workspaceId", id), ws);
      await cPage.addInitScript((id) => localStorage.setItem("civictrace.workspaceId", id), ws);
      const inventory = await loadClaim(page, scope);
      await page.getByTestId("redaction-target-type").selectOption("field");
      const field = inventory.fields.find((item) => item.redactable && item.path === "/case/purpose");
      expect(field, "Actual case purpose field from loaded v2 inventory").toBeTruthy();
      if (!field) throw new Error("case purpose inventory field missing");
      expect(field.value).toContain(PII);
      await expect(page.getByTestId("redaction-custom-add")).toBeDisabled();
      await page.getByTestId("redaction-inventory-field").selectOption(field.field_id);
      await expect(page.getByTestId("redaction-target-id")).toHaveValue(field.field_id);
      await expect(page.getByTestId("redaction-selected-field")).toContainText(PII);
      await expect(page.getByTestId("redaction-selected-field")).toContainText(field.content_digest);
      await page.getByTestId("redaction-literal").fill(PII);
      await expect(page.getByTestId("redaction-custom-add")).toBeDisabled();
      await page.getByTestId("redaction-custom-reason").fill("Protect synthetic engineer contact throughout every disclosed narrative representation");
      const proposalResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/redactions/custom?"));
      await page.getByTestId("redaction-custom-add").click();
      const response = await proposalResponse;
      expect(response.request().postDataJSON()).toMatchObject({ target_type: "field", target_id: field.field_id, literal: PII });
      const proposal = await json(response, 201);
      await expect(page.getByTestId(`redaction-status-${proposal.id}`)).toContainText("proposed");
      await loadClaim(cPage, scope);
      await expect(cPage.getByTestId(`redaction-approve-${proposal.id}`)).toBeDisabled();
      await cPage.getByTestId(`redaction-approve-reason-${proposal.id}`).fill("Reviewed whole-field irreversible removal and cross-representation masking; originals retained");
      const approvalResponse = cPage.waitForResponse((r) => r.request().method() === "POST" && r.url().includes(`/redactions/${proposal.id}/approve?`));
      await cPage.getByTestId(`redaction-approve-${proposal.id}`).click();
      await json(await approvalResponse);
      await expect(cPage.getByTestId(`redaction-current-${proposal.id}`)).toHaveText("Current redaction approval");
      const invalidated = await json(await a.get(`${API}/claims/${claimId}/readiness/full?${query}`));
      expect(invalidated.material_digest).not.toBe(initialReview.material_digest);
      expect(invalidated.quorum.eligible).toBe(0);
      await json(await a.post(`${API}/claims/${claimId}/exports/request?${query}`, { data: {} }), 422);
      const renewed = await renewReview(a, b, c, scope);
      expect(renewed.snapshot_id).not.toBe(initialReview.snapshot_id);
      expect(renewed.quorum.reviewers).toEqual([scope.bId]);
      await loadClaim(page, scope);
      const requestResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes(`/claims/${claimId}/exports/request?`));
      await page.getByTestId("export-request").click();
      const pkg = await json(await requestResponse, 201);
      expect(pkg).toMatchObject({ status: "requested", requested_by: scope.aId, approved_by: "", disclosure_current: false });
      await expect(page.getByTestId(`package-download-${pkg.id}`)).toHaveCount(0);
      const missingApproval = await a.get(`${API}/exports/${pkg.id}/download?${query}`);
      expect(missingApproval.ok(), "Missing disclosure freeze must not yield package bytes").toBe(false);
      await loadClaim(cPage, scope);
      await expect(cPage.getByTestId(`package-approve-${pkg.id}`)).toBeDisabled();
      await cPage.getByTestId(`package-approve-reason-${pkg.id}`).fill("Current redaction and renewed independent exact-material claim review checked for this disclosure snapshot");
      const packageApproval = cPage.waitForResponse((r) => r.request().method() === "POST" && r.url().includes(`/exports/${pkg.id}/approve?`));
      await cPage.getByTestId(`package-approve-${pkg.id}`).click();
      const approved = await json(await packageApproval);
      expect(approved).toMatchObject({ approved_by: scope.cId, disclosure_current: true, disclosure_problems: [] });
      await loadClaim(page, scope);
      const buildResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes(`/exports/${pkg.id}/build?`));
      await page.getByTestId(`package-build-${pkg.id}`).click();
      const built = await json(await buildResponse);
      expect(built).toMatchObject({ status: "ready", disclosure_current: true, disclosure_problems: [], signature: { alg: "Ed25519", schema: "civictrace-disclosure-signature-v2" } });
      const verifyResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/exports/verify?"));
      const downloadEvent = page.waitForEvent("download");
      await page.getByTestId(`package-download-${pkg.id}`).click();
      await (await downloadEvent).saveAs(resolve(runDir, "disclosure.zip"));
      const untrusted = await json(await verifyResponse);
      expect(untrusted).toMatchObject({ ok: true, status: "cryptographically_consistent", trusted: false, warnings: ["signer_not_externally_trusted"], errors: [] });
      await expect(page.getByTestId(`package-verdict-${pkg.id}`)).toHaveAttribute("data-status", "cryptographically_consistent");
      await expect(page.getByTestId(`package-disclaimer-${pkg.id}`)).toContainText("whether any claim is true");
      const inspection = JSON.parse(execFileSync(process.env.SECURE_EXPORT_PYTHON!, [resolve("../../scripts/secure_export_browser.py"), "--inspect-package", runDir], {
        encoding: "utf8", maxBuffer: 4 * 1024 * 1024, timeout: 30_000,
      }));
      expect(inspection.members).toHaveLength(6);
      expect(inspection.pii_absent_json_html_pdf_text_metadata).toBe(true);
      expect(inspection.package_sha256).toBe(built.package_hash);
      // Explicit disposable operator-channel fixture: public runner key + API-known
      // workspace identity ONLY. Never learn trust from the downloaded archive.
      const policyPath = resolve(runDir, "external-trust.json");
      expect(JSON.parse(readFileSync(policyPath, "utf8")).keys).toEqual([]);
      const policy = { schema: "civictrace-trust-policy-v1", keys: [{ signer_id: `workspace:${ws}`,
        key_id: `ed25519-${fixture.fingerprint}`, public_key_hex: fixture.public_key_hex,
        fingerprint: fixture.fingerprint, status: "trusted" }] };
      writeFileSync(policyPath, JSON.stringify(policy, null, 2));
      const trustedResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/exports/verify?"));
      await page.getByTestId(`package-download-${pkg.id}`).click();
      const trusted = await json(await trustedResponse);
      expect(trusted).toMatchObject({ ok: true, status: "trusted_signer", trusted: true, errors: [], signer: { signer_id: `workspace:${ws}`, fingerprint: fixture.fingerprint } });
      await expect(page.getByTestId(`package-verdict-${pkg.id}`)).toHaveAttribute("data-status", "trusted_signer");
      await expect(page.getByTestId(`package-disclaimer-${pkg.id}`)).toContainText("whether any claim is true");
      for (const doc of Object.values(documents)) {
        const original = await a.get(`${API}/sources/versions/${doc.version_id}/original?workspace_id=${ws}`);
        expect(original.status()).toBe(200);
        expect(hash(await original.body())).toBe(doc.sha256);
      }
      // A real authenticated material command makes a ready package stale.
      await json(await a.post(`${API}/requirements/${acceptance.id}/coverage?${query}`, { data: {
        state: "not_present_in_corpus", search_scope: "Rechecked the same three-document corpus after disclosure; certificate still not collected", reason: "Follow-up search changes current material and must invalidate disclosure",
      } }));
      const staleReview = await json(await a.get(`${API}/claims/${claimId}/readiness/full?${query}`));
      expect(staleReview.material_digest).not.toBe(renewed.material_digest);
      expect(staleReview.quorum.eligible).toBe(0);
      const staleClaim = await json(await a.get(`${API}/claims/${claimId}?workspace_id=${ws}`));
      expect(staleClaim.state).toBe("evidence_gathering");
      await loadClaim(page, scope);
      await expect(page.getByTestId(`package-download-${pkg.id}`)).toBeDisabled();
      await expect(page.getByTestId(`package-disclosure-${pkg.id}`)).toContainText("Disclosure blocked");
      await expect(page.getByTestId(`package-disclosure-${pkg.id}`)).toContainText("claim_state_not_exportable");
      const staleDownload = await a.get(`${API}/exports/${pkg.id}/download?${query}`);
      expect(staleDownload.ok(), "Stale disclosure must not return ZIP bytes").toBe(false);
      expect((await staleDownload.body()).subarray(0, 2).toString()).not.toBe("PK");
      const audit = await json(await a.get(`${API}/cases/${caseId}/audit?workspace_id=${ws}`));
      for (const [action, actor] of [["export.request", scope.aId], ["export.approve", scope.cId]]) {
        expect(audit.items.some((event: { action: string; actor: string; object_id: string }) => event.action === action && event.actor === actor && event.object_id === pkg.id)).toBe(true);
      }
      expect(errors).toEqual([]);
      const evidence = { scope, documents, recordsRequest, initialReview, invalidated, renewed, pkg, approved, built, untrusted, trusted, staleReview, stale_download_status: staleDownload.status(), audit };
      writeFileSync(resolve(runDir, "journey-results.json"), JSON.stringify(evidence, null, 2));
      await testInfo.attach("live-disclosure-evidence", { body: JSON.stringify(evidence, null, 2), contentType: "application/json" });
      await testInfo.attach("package-inspection", { path: resolve(runDir, "package-inspection.json"), contentType: "application/json" });
      await testInfo.attach("stale-download-disabled", { body: await page.screenshot({ fullPage: true }), contentType: "image/png" });
    } finally {
      await disclosure.close();
      await Promise.all(requests.map((request) => request.dispose()));
    }
  });

  test("recipient uploads the actual downloaded ZIP and a tiny invalid file through the application's verifier UI", async ({ page, context }) => {
    const evidence = JSON.parse(readFileSync(resolve(runDir, "journey-results.json"), "utf8"));
    await context.setExtraHTTPHeaders(headers("A"));
    await page.addInitScript((id) => localStorage.setItem("civictrace.workspaceId", id), evidence.scope.ws);
    await loadClaim(page, evidence.scope);
    // This is deliberately an application control: no injected DOM, fetch wrapper,
    // route mocks or substitute test page may satisfy the upload requirement.
    const input = page.locator('input[type="file"]').first();
    await expect(input, "Export page must provide recipient ZIP upload verification UI").toHaveCount(1);
    const policyPath = resolve(runDir, "external-trust.json");
    const trustedPolicy = readFileSync(policyPath, "utf8");
    writeFileSync(policyPath, JSON.stringify({ schema: "civictrace-trust-policy-v1", keys: [] }));
    const goodResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/exports/verify?"));
    await input.setInputFiles(resolve(runDir, "disclosure.zip"));
    // The UI may verify immediately or provide an explicit submit action.
    const submit = page.getByRole("button", { name: /^Verify (uploaded )?package$/i });
    if (await submit.count()) await submit.click();
    expect(await json(await goodResponse)).toMatchObject({ ok: true, status: "cryptographically_consistent", trusted: false });
    await expect(page.getByText(/integrity.*signer not externally trusted/i).last()).toBeVisible();
    await expect(page.getByText(/whether any claim is true|never claim truth/i).last()).toBeVisible();
    writeFileSync(policyPath, trustedPolicy);
    const trustedResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/exports/verify?"));
    await input.setInputFiles(resolve(runDir, "disclosure.zip"));
    if (await submit.count()) await submit.click();
    expect(await json(await trustedResponse)).toMatchObject({ ok: true, status: "trusted_signer", trusted: true });
    await expect(page.getByText(/integrity.*externally trusted signer/i).last()).toBeVisible();
    const badResponse = page.waitForResponse((r) => r.request().method() === "POST" && r.url().includes("/exports/verify?"));
    await input.setInputFiles({ name: "invalid.zip", mimeType: "application/zip", buffer: Buffer.from("not a zip") });
    if (await submit.count()) await submit.click();
    expect(await json(await badResponse)).toMatchObject({ ok: false, status: "invalid", trusted: false });
    await expect(page.getByText(/Invalid package.*integrity check failed/i).last()).toBeVisible();
  });
});
