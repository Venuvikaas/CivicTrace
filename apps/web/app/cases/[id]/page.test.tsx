import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import CaseOverview from "./page";

vi.mock("../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-overview", caseId: "case-overview" }),
}));

afterEach(() => vi.unstubAllGlobals());

function stub(failedPath?: string) {
  const fetch = vi.fn(async (url: string) => {
    const failed = failedPath && url.includes(failedPath);
    const body = failed ? { code: "forbidden", detail: "No case access" }
      : url.includes("/sources?") ? { items: [{ id: "source-a", original_filename: "Synthetic contract.pdf", access_basis: "Synthetic fixture" }] }
      : url.includes("/claims?") ? { items: [{ id: "claim-a", title: "Potential quantity variance", state: "evidence_gathering", version_no: 1, versions: [{ version_no: 1, wording: "Evidence awaits review." }] }] }
      : url.includes("/computations?") ? { items: [{ id: "run-a", state: "provisional", outputs: { delta: "60", delta_unit: "m" }, provisional_reasons: ["Input is unverified"] }] }
      : { id: "case-overview", title: "Synthetic investigation", purpose: "Compare collected records.", access_basis: "Synthetic fixture", period_start: "2024-01-01", period_end: "2024-08-05", status: "draft" };
    return { ok: !failed, status: failed ? 403 : 200, text: async () => JSON.stringify(body) } as Response;
  });
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

test("renders stored case narrative, citations and provisional outcome without approval claims", async () => {
  const fetch = stub();
  render(<CaseOverview />);
  await screen.findByTestId("case-overview");
  expect(screen.getByTestId("case-purpose").textContent).toContain("Compare collected records");
  expect(screen.getByTestId("overview-sources").textContent).toContain("Synthetic contract.pdf");
  expect(screen.getByTestId("overview-computations").textContent).toContain("60 m");
  expect(screen.getByTestId("overview-computations").textContent).toContain("Input is unverified");
  expect(screen.getByTestId("demo-export-limitations").textContent).toContain("No human approval");
  for (const [url] of fetch.mock.calls) expect(url).toContain("workspace_id=ws-overview");
});

test("an inaccessible source endpoint does not masquerade as an empty corpus", async () => {
  stub("/sources?");
  render(<CaseOverview />);
  await screen.findByTestId("access-denied");
  expect(screen.queryByTestId("case-overview")).toBeNull();
  expect(screen.queryByText("No collected sources.")).toBeNull();
});
