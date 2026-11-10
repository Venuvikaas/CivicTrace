import { expect, test, type Page } from "@playwright/test";
import { reviewMetadata, valueProof, presentationSignature, presentationVerificationResult } from "./current-contract";

/* Canonical CivicTrace workflow journey (T7-A).
 *
 * One deterministic browser journey across the completed frontend slices,
 * using the established E2E convention (stubbed API data + manually started
 * `next dev`; no database, no external services):
 *
 *   workspace/case -> source/document (T2 viewer + region selection)
 *   -> claim detail + requirements/coverage (T3)
 *   -> exact region -> evidence link propose/confirm (T3)
 *   -> challenge/readiness + review decision (T4)
 *   -> AI-unavailable/manual path (T5, no-AI profile)
 *   -> redaction review (T6)
 *   -> export request/approval/build + download/verify (T6)
 *
 * A single mutable stub models authoritative backend state evolving across
 * phases (claim ready_for_challenge -> reviewed; link proposed -> confirmed;
 * redaction proposed -> approved; package requested -> ready).
 *
 * NOTE on the reviewed -> approved_for_export transition: the backend
 * performs it via the approve_export review command, which has no T4 UI
 * surface (documented T4 boundary). The stub applies that transition when
 * the export phase loads the claim, and says so explicitly. Nothing else
 * about the backend contract is invented here.
 */

function buildOnePagePdf(): Uint8Array {
  const enc = new TextEncoder();
  const chunks: Uint8Array[] = [];
  const offsets: number[] = [];
  let length = 0;
  const push = (s: string | Uint8Array): void => {
    const bytes = typeof s === "string" ? enc.encode(s) : s;
    chunks.push(bytes);
    length += bytes.length;
  };
  const obj = (n: number, body: string): void => {
    offsets[n] = length;
    push(`${n} 0 obj\n${body}\nendobj\n`);
  };
  const stream = `BT /F1 24 Tf 72 720 Td (Invoiced 1260 m) Tj ET`;
  push("%PDF-1.4\n");
  obj(1, "<< /Type /Catalog /Pages 2 0 R >>");
  obj(2, "<< /Type /Pages /Kids [3 0 R] /Count 1 >>");
  obj(
    3,
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] " +
      "/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
  );
  obj(4, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>");
  obj(5, `<< /Length ${enc.encode(stream).length} >>\nstream\n${stream}\nendstream`);
  const xrefAt = length;
  push(`xref\n0 6\n0000000000 65535 f \n`);
  for (let n = 1; n <= 5; n += 1) {
    push(`${String(offsets[n]).padStart(10, "0")} 00000 n \n`);
  }
  push(`trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xrefAt}\n%%EOF`);
  const out = new Uint8Array(length);
  let at = 0;
  for (const c of chunks) {
    out.set(c, at);
    at += c.length;
  }
  return out;
}

interface StubLink {
  id: string;
  source_version_id: string;
  target_type: string;
  target_id: string;
  role: string;
  status: string;
  visual_verified?: boolean;
  reviewer?: string | null;
}

async function stubCanonicalApi(page: Page): Promise<void> {
  await page.addInitScript(() => {
    window.localStorage.setItem("civictrace.workspaceId", "ws-e2e");
  });
  const json = (body: unknown, status = 200) => ({
    status,
    contentType: "application/json",
    body: JSON.stringify(body),
  });

  await page.route((url) => url.pathname === "/api/v1/cases/case-e2e/evidence-verifications",
    (route) => route.fulfill(json({ items: [valueProof] })));
  let claimState = "ready_for_challenge";
  let challengeCompleted = false;
  let pkgN = 0;
  const links: StubLink[] = [];
  const redactions = [
    { id: "red-1", target_type: "region", target_id: "reg-1", pattern: "email", status: "proposed", approved_by: null as string | null },
  ];
  const packages: {
    id: string; claim_id: string; profile: string; status: string; error_code: null;
    requested_by: string; approved_by: string | null;
    snapshot_digest: string | null; manifest_digest: string | null; package_hash: string | null;
    signature: Record<string, unknown> | null; supersedes_package_id: string;
    disclosure_current: boolean; disclosure_problems: string[];
  }[] = [];
  const decisions: { id: string; review_type: string; decision: string; reviewer: string }[] = [];
  let snapshot = null as { id: string; status: string; version_no: number } | null;

  const claimDetail = () => {
    return {
      id: "claim-1", case_id: "case-e2e", template_id: "tmpl-1",
      title: "Invoiced quantity exceeds permitted", state: claimState,
      owner: "reviewer-a", consequence_level: "material", version_no: 1,
      versions: [
        { id: "cv-1", version_no: 1, wording: "The invoiced quantity exceeds permitted.", assertion: {}, template_version: "1", reason: "initial" },
      ],
    };
  };

  // ---- workspace/case + sources (T2) ----
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/sources",
    async (route) =>
      route.fulfill(json({ items: [{ id: "src-1", source_type: "uploaded", original_filename: "scan.pdf" }] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/src-1",
    async (route) =>
      route.fulfill(json({ versions: [{ id: "sv-1", version_no: 1, status: "ready", processing_status: "complete" }] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/sv-1/original",
    async (route) =>
      route.fulfill({ status: 200, contentType: "application/pdf", body: Buffer.from(buildOnePagePdf()) }),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/sv-1/pages",
    async (route) =>
      route.fulfill(json({
        items: [
          { id: "page-1", page_index: 0, label: "1", width_pt: 612, height_pt: 792, rotation_deg: 0, readability: "ok", run_id: "r1" },
        ],
      })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/pages/page-1/regions",
    async (route) =>
      route.fulfill(json({
        items: [
          { id: "reg-1", kind: "text", bbox: [72, 72, 300, 120], effective_text: "Invoiced 1260 m", confidence: 0.9 },
        ],
      })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/sources/versions/sv-1/diagnostics",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/regions/reg-1",
    async (route) =>
      route.fulfill(json({
        id: "reg-1", page_id: "page-1", bbox: [72, 72, 300, 120],
        raw_text: "Invoiced 1260 m", normalized_text: "Invoiced 1260 m",
        confidence: 0.9, needs_visual_verification: false,
      })),
  );

  // ---- claims board (T1/T3 entry) ----
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/claims" && url.searchParams.get("workspace_id") !== null,
    async (route) => {
      if (route.request().method() === "GET") {
        const detail = claimDetail();
        return route.fulfill(json({
          items: [{
            id: "claim-1", title: detail.title, state: detail.state, version_no: 1,
            versions: [{ version_no: 1, wording: "The invoiced quantity exceeds permitted.", reason: "initial" }],
          }],
        }));
      }
      return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
    },
  );

  // ---- claim detail (T3) ----
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1",
    async (route) => route.fulfill(json(claimDetail())),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/requirements",
    async (route) =>
      route.fulfill(json({
        items: [
          {
            id: "req-1", requirement_key: "invoiced-quantity", expected_class: "invoice",
            cardinality: "1", rationale: "needs the invoice", required: true,
            coverage: { id: "cov-1", state: "present", notes: "", search_scope: "", searched_at: "", request_id: "" },
          },
        ],
      })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/readiness",
    async (route) => route.fulfill(json({ unmet_gates: [], ready: true, ...reviewMetadata(snapshot) })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/templates",
    async (route) =>
      route.fulfill(json({
        items: [{
          id: "tmpl-1", template_key: "quantity-variance-v1", version: "1", claim_type: "quantity_variance",
          evidence_classes: [{ key: "invoice" }],
        }],
      })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claim-versions/cv-1/links",
    async (route) => {
      if (route.request().method() === "POST") {
        const body = route.request().postDataJSON() as {
          source_version_id: string; target_type: string; target_id: string; role: string;
        };
        const row: StubLink = {
          id: "lnk-1", source_version_id: body.source_version_id, target_type: body.target_type,
          target_id: body.target_id, role: body.role, status: "proposed",
        };
        links.push(row);
        return route.fulfill(json({ id: row.id, status: row.status }, 201));
      }
      return route.fulfill(json({ items: links }));
    },
  );
  await page.route(
    (url) => /^\/api\/v1\/links\/[^/]+\/(confirm|reject)$/.test(url.pathname),
    async (route) => {
      const parts = new URL(route.request().url()).pathname.split("/");
      const linkId = parts[parts.length - 2];
      const kind = parts[parts.length - 1];
      const row = links.find((l) => l.id === linkId);
      if (!row) return route.fulfill(json({ code: "not_found", detail: "Not found." }, 404));
      const body = (route.request().postDataJSON() ?? {}) as { reason?: string };
      if (kind === "confirm") {
        expect(route.request().postDataJSON()).toMatchObject({ verification_id: valueProof.id });
        if (!String(body.reason ?? "").trim()) {
          return route.fulfill(json({ code: "invalid_confirmation", detail: "confirmation requires a reason" }, 422));
        }
        row.status = "confirmed";
        row.reviewer = "tester";
        return route.fulfill(json({ id: row.id, status: row.status }));
      }
      row.status = "rejected";
      return route.fulfill(json({ id: row.id, status: row.status }));
    },
  );

  // ---- challenge/review (T4) ----
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/review-queue",
    async (route) =>
      route.fulfill(json({
        claims: [{ id: "claim-1", title: "Invoiced quantity exceeds permitted", state: claimState, version_no: 1 }],
        disputes: [], alternatives: [],
        snapshots: snapshot && snapshot.status === "active" ? [{ id: snapshot.id, claim_id: "claim-1", version_no: 1 }] : [],
      })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/readiness/full",
    async (route) => route.fulfill(json({ unmet_gates: [], ready: true, ...reviewMetadata(snapshot) })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/decisions",
    async (route) => route.fulfill(json({ items: decisions })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/alternatives",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/disputes",
    async (route) => route.fulfill(json({ items: [] })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/claims/claim-1/challenge/prepare",
    async (route) => {
      snapshot = { id: "snap-1", status: "active", version_no: 1 };
      return route.fulfill(json(snapshot));
    },
  );
  await page.route(
    (url) => url.pathname === "/api/v1/challenge/snap-1/freshness",
    async (route) => route.fulfill(json({ fresh: true, reasons: [], status: snapshot?.status ?? "active", ...reviewMetadata(snapshot) })),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/challenge/snap-1/decide",
    async (route) => {
      const body = route.request().postDataJSON() as { decision?: string; reason?: string };
      if (!String(body.reason ?? "").trim()) {
        return route.fulfill(json({ code: "invalid_decision", detail: "challenge decisions require reasons" }, 422));
      }
      if (snapshot) snapshot.status = "decided";
      claimState = "reviewed";
      challengeCompleted = true;
      decisions.push({ id: "dec-1", review_type: "challenge", decision: body.decision as string, reviewer: "tester" });
      return route.fulfill(json({ id: "dec-1", decision: body.decision }));
    },
  );

  // ---- AI operations (T5, no-AI profile): registry unavailable ----
  await page.route(
    (url) => url.pathname === "/api/v1/ai/operations",
    async (route) => route.fulfill(json({ code: "forbidden", detail: "AI operations unavailable in this environment." }, 403)),
  );
  await page.route(
    (url) => url.pathname === "/api/v1/cases/case-e2e/ai/proposals",
    async (route) => route.fulfill(json({ items: [] })),
  );

  // ---- redactions + export (T6) ----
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
      // Models the approve_export review command (no T4 UI surface): the
      // reviewed claim becomes export-eligible at request time. Without a
      // completed challenge the backend gate below still blocks.
      if (challengeCompleted && claimState === "reviewed") claimState = "approved_for_export";
      if (claimState !== "approved_for_export") {
        return route.fulfill(
          json({ code: "not_approved", detail: `exports need approved snapshots (state=${claimState})` }, 422),
        );
      }
      pkgN += 1;
      const pkg = {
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
      route.fulfill(json(presentationVerificationResult)),
  );
}

test("canonical workflow: source to verified export with manual review", async ({ page }) => {
  test.setTimeout(180000);
  await stubCanonicalApi(page);

  // ---- workspace/case -> source/document (T2): viewer + region overlay ----
  await page.goto("/cases/case-e2e/sources");
  await page.getByTestId("source-select").selectOption("src-1");
  await page.getByTestId("version-select").selectOption("sv-1");
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  await expect(page.getByTestId("region-box-reg-1")).toBeVisible();

  // ---- claim detail + requirements/coverage (T3 reading) ----
  await page.goto("/cases/case-e2e/claims/claim-1");
  await expect(page.getByTestId("claim-title")).toContainText("Invoiced quantity exceeds permitted");
  await expect(page.getByTestId("coverage-invoiced-quantity")).toContainText("present");

  // ---- exact region -> evidence link propose/confirm (T3 writing) ----
  await page.getByTestId("link-source").selectOption("src-1");
  await page.getByTestId("link-source-version").selectOption("sv-1");
  await expect(page.getByTestId("document-viewer")).toBeVisible();
  await page.getByTestId("region-box-reg-1").click();
  // Selected-region provenance survives into the candidate.
  await expect(page.getByTestId("candidate-source-version")).toContainText("sv-1");
  await expect(page.getByTestId("candidate-page")).toContainText("page-1");
  await expect(page.getByTestId("candidate-region")).toContainText("reg-1");
  await page.getByTestId("link-role").selectOption("supports");
  await page.getByTestId("link-propose").click();
  await expect(page.getByTestId("link-lnk-1")).toBeVisible();
  await expect(page.getByTestId("link-status-lnk-1")).toContainText("proposed");
  await page.getByTestId("link-reason-lnk-1").fill("matches the invoice line");
  await page.getByLabel("lnk-1 verification", { exact: true }).selectOption(valueProof.id);
  await page.getByTestId("link-confirm-lnk-1").click();
  await expect(page.getByTestId("link-status-lnk-1")).toContainText("confirmed");
  // Confirmed evidence carries its provenance.
  await expect(page.getByTestId("link-provenance-lnk-1")).toContainText("sv-1");

  // ---- challenge/readiness + review decision (T4) ----
  await page.goto("/cases/case-e2e/challenge");
  await expect(page.getByTestId("queue-claim-claim-1")).toBeVisible();
  await page.getByTestId("queue-open-claim-1").click();
  await expect(page.getByTestId("challenge-claim-title")).toContainText("Invoiced quantity exceeds permitted");
  await expect(page.getByTestId("readiness-state")).toContainText("ready for challenge");
  // Confirmed evidence from T3 appears in the challenge workspace.
  await expect(page.getByTestId("challenge-link-lnk-1")).toBeVisible();
  await expect(page.getByTestId("challenge-link-lnk-1")).toContainText("confirmed");
  await page.getByTestId("snapshot-prepare").click();
  await expect(page.getByTestId("snapshot-id")).toContainText("snap-1");
  await expect(page.getByTestId("snapshot-fresh")).toContainText("fresh");
  await page.getByTestId("challenge-reason").fill("evidence is sufficient");
  await page.getByTestId("challenge-decide").click();
  await expect(page.getByTestId("decision-message")).toContainText("challenge_approved");
  await expect(page.getByTestId("challenge-claim-meta")).toContainText("reviewed");

  // ---- AI-unavailable/manual path (T5, no-AI profile) ----
  await page.goto("/cases/case-e2e/ai");
  // The global banner is driven by the failed operations endpoint...
  await expect(page.getByTestId("ai-unavailable-banner")).toBeVisible();
  await expect(page.getByTestId("ai-unavailable-banner")).toContainText(
    "AI unavailable — manual workflow remains available",
  );
  // ...and the manual workflow continues: the claims board still loads.
  await page.getByTestId("app-nav").getByText("Cases").click();
  await expect(page).toHaveURL(/\/cases$/);

  // ---- redaction review (T6) ----
  await page.goto("/cases/case-e2e/export");
  await page.getByTestId("export-claim-id").fill("claim-1");
  await page.getByTestId("export-load-claim").click();
  await expect(page.getByTestId("export-claim")).toBeVisible();
  // Review/readiness changes are reflected: the claim the challenge
  // approved is now export-eligible with no unmet gates.
  await expect(page.getByTestId("export-ready-state")).toContainText("ready for challenge review");
  await expect(page.getByTestId("redaction-red-1")).toBeVisible();
  await page.getByTestId("redaction-approve-reason-red-1").fill("Reviewed the exact synthetic disclosure field");
  await page.getByTestId("redaction-approve-red-1").click();
  await expect(page.getByTestId("redaction-status-red-1")).toContainText("approved");
  await expect(page.getByTestId("export-proposed-redactions")).toContainText("0");

  // ---- export request/approval/build + download/verify (T6) ----
  await page.getByTestId("export-request").click();
  await expect(page.getByTestId("export-message")).toBeVisible();
  await expect(page.getByTestId("package-pkg-1")).toBeVisible();
  await expect(page.getByTestId("package-status-pkg-1")).toContainText("requested");
  await page.getByTestId("package-approve-reason-pkg-1").fill("disclosure reviewed");
  await page.getByTestId("package-approve-pkg-1").click();
  await page.getByTestId("package-build-pkg-1").click();
  await expect(page.getByTestId("package-status-pkg-1")).toContainText("ready");
  await expect(page.getByTestId("package-provenance-pkg-1")).toContainText("packagehash");
  await page.getByTestId("package-download-pkg-1").click();
  await expect(page.getByTestId("package-verification-pkg-1")).toBeVisible();
  await expect(page.getByTestId("package-verdict-pkg-1")).toContainText("Package integrity valid — signer not externally trusted.");
  await expect(page.getByTestId("package-disclaimer-pkg-1")).toContainText("never claim truth");
  // Integrity verification is never presented as claim truth.
  await expect(page.getByTestId("package-verdict-pkg-1")).not.toContainText(/finding/i);
});

test.skip(
  "local-AI profile: requires pinned model weights (none in this environment)",
  async () => {
    // The backend AI contract (civictrace/application/ai.py `_require_model`)
    // raises `model_unavailable` for qwen3-8b-instruct / qwen3-vl-embedding-2b
    // ("has no pinned weights in this environment"); only the deterministic
    // fake assistant (fake-assistant-v1, scripts/demo.py `--profile ai`)
    // executes. There is no pinned-weight local model fixture, no model
    // server, and no environment-gated Playwright convention in this repo,
    // so a genuine local-AI browser journey cannot run here. Unskip this
    // test only when pinned weights + a local model runtime exist.
  },
);
