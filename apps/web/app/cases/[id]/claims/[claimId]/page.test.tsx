import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import ClaimDetailPage from "./page";

vi.mock("next/navigation", () => ({
  useParams: () => ({ claimId: "claim-1" }),
}));

vi.mock("../../../../../components/viewer/DocumentViewer", () => ({
  DocumentViewer: ({
    versionId,
    onRegionSelect,
  }: {
    versionId: string;
    onRegionSelect?: (sel: unknown) => void;
  }) => (
    <div data-testid="viewer-stub" data-version-id={versionId}>
      <button
        data-testid="stub-select"
        onClick={() =>
          onRegionSelect?.({
            region: {
              id: "reg-1",
              bbox: [72, 72, 300, 120],
              effective_text: "Invoiced 1260 m",
              normalized_text: "Invoiced 1260 m",
              confidence: 0.9,
            },
            pageIndex: 0,
            pageId: "page-1",
            versionId,
          })
        }
      >
        Select region
      </button>
      <button
        data-testid="stub-select-low"
        onClick={() =>
          onRegionSelect?.({
            region: {
              id: "reg-low",
              bbox: [10, 10, 100, 40],
              normalized_text: "faint stamp",
              confidence: 0.3,
              needs_visual_verification: true,
            },
            pageIndex: 0,
            pageId: "page-1",
            versionId,
          })
        }
      >
        Select low region
      </button>
    </div>
  ),
}));

vi.mock("../../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: "case-1" }),
}));

interface LinkRow {
  id: string;
  source_version_id: string;
  target_type: string;
  target_id: string;
  role: string;
  status: string;
  visual_verified?: boolean;
  reviewer?: string | null;
}

function ok<T>(body: T): Promise<Response> {
  return Promise.resolve({
    ok: true,
    status: 200,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response);
}

function err(status: number, code: string, detail: string): Promise<Response> {
  return Promise.resolve({
    ok: false,
    status,
    text: () => Promise.resolve(JSON.stringify({ code, detail })),
  } as Response);
}

const CLAIM = {
  id: "claim-1",
  case_id: "case-1",
  template_id: "tmpl-1",
  title: "Invoiced quantity exceeds permitted",
  state: "evidence_gathering",
  owner: "reviewer-a",
  consequence_level: "material",
  version_no: 1,
  versions: [
    {
      id: "cv-1",
      version_no: 1,
      wording: "The invoiced quantity exceeds the permitted quantity.",
      assertion: {},
      template_version: "1",
      reason: "initial",
    },
  ],
};

const TEMPLATES = {
  items: [
    {
      id: "tmpl-1",
      template_key: "quantity-variance-v1",
      version: "1",
      claim_type: "quantity_variance",
      evidence_classes: [{ key: "invoice" }, { key: "contract" }],
      valid_roles: ["supports", "contradicts"],
    },
  ],
};

const REQUIREMENTS = {
  items: [
    {
      id: "req-1",
      requirement_key: "invoiced-quantity",
      expected_class: "invoice",
      cardinality: "1",
      rationale: "needs the invoice",
      required: true,
      coverage: { id: "cov-1", state: "present", notes: "", search_scope: "", searched_at: "", request_id: "" },
    },
    {
      id: "req-2",
      requirement_key: "contract-terms",
      expected_class: "contract",
      cardinality: "1",
      rationale: "needs the contract",
      required: true,
      coverage: {
        id: "cov-2",
        state: "not_present_in_corpus",
        notes: "",
        search_scope: "contract folder Q1",
        searched_at: "",
        request_id: "",
      },
    },
  ],
};

const READINESS = { unmet_gates: ["no confirmed evidence links on the current version"], ready: false,
  review_status: { material_digest: "current-material", snapshot_id: null, quorum: { required: 2, eligible: 0, reviewers: [] } } };

const REGIONS: Record<string, object> = {
  "reg-1": {
    id: "reg-1",
    page_id: "page-1",
    bbox: [72, 72, 300, 120],
    raw_text: "Invoiced 1260 m",
    normalized_text: "Invoiced 1260 m",
    confidence: 0.9,
    needs_visual_verification: false,
  },
  "reg-low": {
    id: "reg-low",
    page_id: "page-1",
    bbox: [10, 10, 100, 40],
    raw_text: "faint",
    normalized_text: "faint stamp",
    confidence: 0.3,
    needs_visual_verification: true,
  },
};

function setup(opts: { claimStatus?: number; failPropose?: boolean; verificationError?: string; missingSchema?: boolean; staleConfirm?: boolean } = {}) {
  const links: LinkRow[] = [];
  const verifications: Record<string, unknown>[] = [];
  let n = 0;
  const fetchMock = vi.fn(async (rawUrl: string, init?: RequestInit) => {
    const url = String(rawUrl);
    const method = (init?.method ?? "GET").toUpperCase();
    const body = init?.body ? JSON.parse(String(init.body)) : {};
    if (url.includes("/api/v1/claims/claim-1?")) {
      if (opts.claimStatus === 403) return err(403, "forbidden", "Access denied: the current principal lacks access.");
      return ok(CLAIM);
    }
    if (url.includes("/api/v1/claims/claim-1/requirements")) return ok(REQUIREMENTS);
    if (url.includes("/api/v1/claims/claim-1/readiness")) return opts.missingSchema
      ? err(503, "integrity_schema_required", "P1 schema required.") : ok(READINESS);
    if (url.includes("/cases/case-1/evidence-verifications")) {
      if (opts.missingSchema) return err(503, "integrity_schema_required", "P1 schema required.");
      if (method === "POST") {
        if (opts.verificationError) return err(409, opts.verificationError, "Extraction changed; verify again.");
        const record = { ...body, id: "verification-1", current: true, reviewer_id: "actual-reviewer", created_at: "2026-10-29T10:00:00Z" };
        verifications.push(record);
        return ok(record);
      }
      const targetId = new URL(url, "http://test").searchParams.get("target_id");
      return ok({ items: verifications.filter((item) => item.target_id === targetId) });
    }
    if (url.includes("/api/v1/templates?")) return ok(TEMPLATES);
    if (url.includes("/api/v1/cases/case-1/sources")) {
      return ok({ items: [{ id: "src-1", source_type: "uploaded", original_filename: "scan.pdf" }] });
    }
    if (url.includes("/api/v1/sources/src-1?")) {
      return ok({ versions: [{ id: "sv-1", version_no: 1, status: "ready", processing_status: "complete" }] });
    }
    if (url.includes("/api/v1/claim-versions/cv-1/links")) {
      if (method === "POST") {
        if (opts.failPropose) return err(422, "invalid_target", "region not in the cited source version");
        n += 1;
        const row: LinkRow = {
          id: `lnk-${n}`,
          source_version_id: body.source_version_id,
          target_type: body.target_type,
          target_id: body.target_id,
          role: body.role,
          status: "proposed",
        };
        links.push(row);
        return ok({ id: row.id, status: row.status });
      }
      return ok({ items: links });
    }
    const confirm = url.match(/\/api\/v1\/links\/(lnk-\d+)\/confirm/);
    if (confirm && method === "POST") {
      const row = links.find((l) => l.id === confirm[1]);
      if (!row || row.status !== "proposed") return err(422, "unsupported_type", "link already confirmed");
      if (!String(body.reason ?? "").trim()) {
        return err(422, "invalid_confirmation", "confirmation requires a reason");
      }
      if (opts.staleConfirm) {
        verifications.forEach((record) => { record.current = false; record.unmet_reason = "stale_verification"; });
        return err(409, "stale_verification", "Target processing changed.");
      }
      const meta = REGIONS[row.target_id] as { confidence?: number } | undefined;
      if ((meta?.confidence ?? 1) < 0.8 && (!body.visual_verified || !verifications.some((record) => record.id === body.verification_id && record.visually_verified === true && record.target_id === row.target_id))) {
        return err(422, "visual_verification_required", "low-confidence extraction must be visually verified before confirm");
      }
      row.status = "confirmed";
      row.visual_verified = Boolean(body.visual_verified);
      row.reviewer = "tester";
      return ok({ id: row.id, status: row.status });
    }
    const reject = url.match(/\/api\/v1\/links\/(lnk-\d+)\/reject/);
    if (reject && method === "POST") {
      const row = links.find((l) => l.id === reject[1]);
      if (!row) return err(404, "not_found", "Not found.");
      row.status = "rejected";
      return ok({ id: row.id, status: row.status });
    }
    const region = url.match(/\/api\/v1\/regions\/(reg-[\w-]+)/);
    if (region) {
      const meta = REGIONS[region[1]];
      if (!meta) return err(404, "not_found", "Not found.");
      return ok(meta);
    }
    if (url.includes("/api/v1/claims/claim-1/versions") && method === "POST") {
      if (!String(body.wording ?? "").trim()) return err(422, "invalid_wording", "wording is required");
      CLAIM.versions.push({
        id: "cv-2",
        version_no: 2,
        wording: body.wording,
        assertion: {},
        template_version: "1",
        reason: body.reason,
      });
      CLAIM.version_no = 2;
      return ok({ id: "cv-2", version_no: 2, wording: body.wording });
    }
    return err(404, "not_found", `unexpected ${method} ${url}`);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<ClaimDetailPage />);
  return { links, fetchMock };
}

afterEach(() => {
  vi.unstubAllGlobals();
  CLAIM.version_no = 1;
  CLAIM.versions.splice(1);
});

describe("ClaimDetailPage (T3)", () => {
  test("renders claim, requirements, coverage states, gates, and history", async () => {
    setup();
    expect(await screen.findByTestId("claim-title")).toBeDefined();
    expect(screen.getByTestId("claim-meta").textContent).toContain("evidence_gathering");
    expect(screen.getByTestId("claim-meta").textContent).toContain("quantity_variance");
    expect(screen.getByTestId("claim-wording").textContent).toContain("invoiced quantity");
    expect(screen.getByTestId("coverage-invoiced-quantity").textContent).toBe("present");
    const absent = screen.getByTestId("coverage-contract-terms").textContent ?? "";
    expect(absent).toContain("not present in corpus");
    expect(absent).toContain("contract folder Q1");
    expect(absent).toContain("not a finding that the item does not exist");
    expect(absent).not.toMatch(/^(the item )?does not exist/i);
    expect(screen.getByText("no confirmed evidence links on the current version")).toBeDefined();
    expect(screen.getByTestId("review-material-status").textContent).toContain("current-material");
    expect(screen.getByTestId("review-quorum").textContent).toBe("Eligible distinct reviewers: 0 / 2 required");
    expect(screen.getByTestId("links-empty")).toBeDefined();
  });

  test("region selection creates a candidate preserving provenance", async () => {
    setup();
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select"));
    expect(await screen.findByTestId("link-candidate")).toBeDefined();
    expect(screen.getByTestId("candidate-source-version").textContent).toBe("sv-1");
    expect(screen.getByTestId("candidate-page").textContent).toBe("page-1");
    expect(screen.getByTestId("candidate-region").textContent).toBe("reg-1");
    expect(screen.getByTestId("candidate-confidence").textContent).toContain("0.9");
  });

  test("role selection and propose render the link with provenance", async () => {
    setup();
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select"));
    await screen.findByTestId("link-candidate");
    fireEvent.change(screen.getByTestId("link-role"), { target: { value: "contradicts" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-propose"));
    });
    expect(await screen.findByTestId("propose-message")).toBeDefined();
    expect(screen.queryByTestId("link-candidate")).toBeNull();
    expect(await screen.findByTestId("link-lnk-1")).toBeDefined();
    expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("proposed");
    expect(screen.getByTestId("link-role-lnk-1").textContent).toBe("contradicts");
    const prov = screen.getByTestId("link-provenance-lnk-1").textContent ?? "";
    expect(prov).toContain("sv-1");
    expect(prov).toContain("page-1");
    expect(prov).toContain("reg-1");
    expect(screen.getByTestId("link-confidence-lnk-1").textContent).toContain("0.9");
  });

  test("confirm success marks the link confirmed", async () => {
    setup();
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select"));
    await screen.findByTestId("link-candidate");
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-propose"));
    });
    await screen.findByTestId("link-lnk-1");
    fireEvent.change(screen.getByTestId("link-reason-lnk-1"), { target: { value: "matches the invoice line" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-confirm-lnk-1"));
    });
    await waitFor(() => expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("confirmed"));
    expect(screen.getByTestId("link-message-lnk-1").textContent).toBe("link confirmed");
    expect(screen.getByTestId("link-provenance-lnk-1").textContent).toContain("tester");
  });

  test("failed confirmation stays proposed and shows the error", async () => {
    setup();
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select"));
    await screen.findByTestId("link-candidate");
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-propose"));
    });
    await screen.findByTestId("link-lnk-1");
    // No reason supplied: backend rejects with invalid_confirmation.
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-confirm-lnk-1"));
    });
    await waitFor(() => expect(screen.getByText(/invalid_confirmation/)).toBeDefined());
    expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("proposed");
    expect(screen.queryByTestId("link-message-lnk-1")).toBeNull();
  });

  test("reject marks the link rejected", async () => {
    setup();
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select"));
    await screen.findByTestId("link-candidate");
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-propose"));
    });
    await screen.findByTestId("link-lnk-1");
    fireEvent.change(screen.getByTestId("link-reason-lnk-1"), { target: { value: "wrong page" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-reject-lnk-1"));
    });
    await waitFor(() => expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("rejected"));
  });

  test("low-confidence links stay visibly low-confidence and gate confirmation", async () => {
    const { fetchMock } = setup();
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select-low"));
    await screen.findByTestId("link-candidate");
    expect(screen.getByTestId("candidate-confidence").textContent).toContain("low-confidence");
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-propose"));
    });
    await screen.findByTestId("link-lnk-1");
    const conf = screen.getByTestId("link-confidence-lnk-1").textContent ?? "";
    expect(conf).toContain("0.3");
    expect(conf).toContain("remains visibly low-confidence");
    const confirmBtn = screen.getByTestId("link-confirm-lnk-1") as HTMLButtonElement;
    expect(confirmBtn.disabled).toBe(true);
    fireEvent.click(screen.getByTestId("link-visual-lnk-1"));
    expect((screen.getByTestId("link-confirm-lnk-1") as HTMLButtonElement).disabled).toBe(true);
    const verificationForm = within(screen.getByLabelText("lnk-1 value verification"));
    await waitFor(() => expect((verificationForm.getByLabelText("lnk-1 confirmed value") as HTMLInputElement).value).toBe("faint stamp"));
    fireEvent.change(verificationForm.getByLabelText("lnk-1 verification reason"), { target: { value: "Read exact stamp" } });
    fireEvent.click(verificationForm.getByLabelText("lnk-1 visually inspected"));
    await act(async () => { fireEvent.click(verificationForm.getByRole("button", { name: "Create value verification" })); });
    await verificationForm.findByRole("option", { name: /verification-1 · current/ });
    expect((screen.getByTestId("link-confirm-lnk-1") as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(verificationForm.getByLabelText("lnk-1 verification"), { target: { value: "verification-1" } });
    expect((screen.getByTestId("link-confirm-lnk-1") as HTMLButtonElement).disabled).toBe(false);
    fireEvent.change(screen.getByTestId("link-reason-lnk-1"), { target: { value: "visually checked the stamp" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-confirm-lnk-1"));
    });
    await waitFor(() => expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("confirmed"));
    const confirmation = fetchMock.mock.calls.find(([url, init]) => url.includes("/confirm") && init?.method === "POST");
    expect(JSON.parse(String(confirmation?.[1]?.body))).toEqual({ reason: "visually checked the stamp", visual_verified: true, verification_id: "verification-1" });
  });

  test("missing P1 schema keeps the dossier and source browser readable while blocking confirmation", async () => {
    setup({ missingSchema: true });
    await screen.findByTestId("viewer-stub");
    expect(screen.getByTestId("claim-title")).toBeDefined();
    expect(screen.getByTestId("review-material-status").textContent).toContain("P1 material integrity unavailable / legacy");
    fireEvent.click(screen.getByTestId("stub-select"));
    await act(async () => { fireEvent.click(screen.getByTestId("link-propose")); });
    await screen.findByTestId("link-lnk-1");
    expect((screen.getByTestId("link-confirm-lnk-1") as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("proposed");
  });

  test("server-rejected stale verification cannot confirm a low-confidence link and is refreshed as stale", async () => {
    setup({ staleConfirm: true });
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select-low"));
    await act(async () => { fireEvent.click(screen.getByTestId("link-propose")); });
    await screen.findByTestId("link-lnk-1");
    const form = within(screen.getByLabelText("lnk-1 value verification"));
    await waitFor(() => expect((form.getByLabelText("lnk-1 confirmed value") as HTMLInputElement).value).toBe("faint stamp"));
    fireEvent.change(form.getByLabelText("lnk-1 verification reason"), { target: { value: "Read stamp" } });
    fireEvent.click(form.getByLabelText("lnk-1 visually inspected"));
    await act(async () => { fireEvent.click(form.getByRole("button", { name: "Create value verification" })); });
    await form.findByRole("option", { name: /verification-1 · current/ });
    fireEvent.change(form.getByLabelText("lnk-1 verification"), { target: { value: "verification-1" } });
    fireEvent.click(screen.getByTestId("link-visual-lnk-1"));
    fireEvent.change(screen.getByTestId("link-reason-lnk-1"), { target: { value: "Review exact stamp" } });
    await act(async () => { fireEvent.click(screen.getByTestId("link-confirm-lnk-1")); });
    await screen.findByText("stale_verification: Target processing changed.");
    const stale = await form.findByRole("option", { name: /verification-1 · stale/ }) as HTMLOptionElement;
    expect(stale.disabled).toBe(true);
    expect((form.getByLabelText("lnk-1 verification") as HTMLSelectElement).value).toBe("");
    expect(screen.getByTestId("link-status-lnk-1").textContent).toBe("proposed");
    expect(screen.queryByTestId("link-message-lnk-1")).toBeNull();
  });

  test("propose validation failure shows the error and adds no link", async () => {
    setup({ failPropose: true });
    await screen.findByTestId("viewer-stub");
    fireEvent.click(screen.getByTestId("stub-select"));
    await screen.findByTestId("link-candidate");
    await act(async () => {
      fireEvent.click(screen.getByTestId("link-propose"));
    });
    await waitFor(() => expect(screen.getByText(/invalid_target/)).toBeDefined());
    expect(screen.queryByTestId("link-lnk-1")).toBeNull();
    expect(screen.getByTestId("link-candidate")).toBeDefined();
  });

  test("403 on claim load renders access denied", async () => {
    setup({ claimStatus: 403 });
    expect(await screen.findByTestId("access-denied")).toBeDefined();
  });

  test("new claim version saves and refreshes history", async () => {
    setup();
    await screen.findByTestId("claim-title");
    fireEvent.change(screen.getByTestId("version-wording"), { target: { value: "Revised wording." } });
    fireEvent.change(screen.getByTestId("version-reason"), { target: { value: "clarify scope" } });
    await act(async () => {
      fireEvent.click(screen.getByTestId("version-save"));
    });
    expect(await screen.findByTestId("version-message")).toBeDefined();
    await waitFor(() => expect(screen.getByTestId("claim-meta").textContent).toContain("version 2"));
  });
});
