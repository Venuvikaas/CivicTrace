import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import QuantityComparisonPage from "./page";

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "workspace", caseId: "case" }),
}));
vi.mock("../../../../components/viewer/DocumentViewer", () => ({
  DocumentViewer: ({ versionId, initialPageIndex, highlightRegionId }: {
    versionId: string; initialPageIndex: number; highlightRegionId: string;
  }) => <p>{[versionId, initialPageIndex, highlightRegionId].join(" ")}</p>,
}));

const baseline = {
  source_version_id: "schedule", target_type: "region", target_id: "schedule-region",
  filename: "Schedule.pdf", page_index: 1, text: "Permitted quantity: 500 m", value: "500 m",
  span: { start: 20, end: 25, expected_target_digest: "a".repeat(64) },
  correction_id: "", low_confidence: true,
};
const invoice = {
  ...baseline, source_version_id: "invoice", target_id: "invoice-region",
  filename: "Invoice.pdf", page_index: 0, text: "Invoiced quantity: 560 m", value: "560 m",
  span: { ...baseline.span, start: 19, end: 24 },
};
const candidate = { id: "b".repeat(64), item_ref: "", unit: "m", delta: "60", permitted: baseline, invoiced: invoice };

function response(body: unknown, status = 200) {
  return { ok: status < 400, status, text: async () => JSON.stringify(body) } as Response;
}

afterEach(() => vi.unstubAllGlobals());

test("compares selected PDFs, opens the exact region, and writes only after explicit review actions", async () => {
  const writes: Record<string, unknown> = {};
  let corrected = false;
  const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
    const route = String(url).split("?")[0];
    if (init?.method === "POST") writes[route] = JSON.parse(String(init.body));
    if (route.endsWith("/sources")) return response({ limited: false, items: [
      { id: "schedule", source_id: "s1", filename: "Schedule.pdf", version_no: 1, processing_status: "succeeded" },
      { id: "invoice", source_id: "s2", filename: "Invoice.pdf", version_no: 1, processing_status: "succeeded" },
    ] });
    if (route.endsWith("/preview")) return response({ items: corrected ? [] : [candidate], limited: false, can_save_draft: true });
    if (route.endsWith("/draft")) return response({ claim_id: "draft-id" });
    if (route.endsWith("/correction")) {
      corrected = true;
      return response({ correction_id: "correction-id" });
    }
    if (route.endsWith("/evidence-verifications")) {
      return init?.method === "POST" ? response({ id: "proof-id" }, 201)
        : response({ items: [], span_source: { text: baseline.text, target_digest: baseline.span.expected_target_digest } });
    }
    throw new Error("Unexpected request " + url);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<QuantityComparisonPage />);
  fireEvent.change(await screen.findByLabelText("Schedule or permit"), { target: { value: "schedule" } });
  fireEvent.change(screen.getByLabelText("Invoice"), { target: { value: "invoice" } });
  fireEvent.click(screen.getByRole("button", { name: "Compare quantities" }));
  expect(await screen.findByText("Invoice minus schedule 60 m")).toBeDefined();
  expect(Object.keys(writes).every((path) => path.endsWith("/preview"))).toBe(true);
  const left = within(screen.getByRole("region", { name: "Schedule or permit evidence" }));
  fireEvent.click(left.getByRole("button", { name: "Open source and review" }));
  expect(left.getByText("schedule 1 schedule-region")).toBeDefined();
  await left.findByText(/No durable verification records/);
  expect((left.getByLabelText("permitted-schedule-region confirmed value") as HTMLInputElement).value).toBe("500 m");
  fireEvent.change(left.getByLabelText("permitted-schedule-region verification reason"), {
    target: { value: "Read exact number on page two" },
  });
  fireEvent.click(left.getByLabelText("permitted-schedule-region visually inspected"));
  fireEvent.click(left.getByRole("button", { name: "Create value verification" }));
  await waitFor(() => expect(writes["/api/v1/cases/case/evidence-verifications"]).toMatchObject({
    source_version_id: "schedule", target_type: "region", target_id: "schedule-region",
    confirmed_value: "500 m", text_span: baseline.span, visually_verified: true,
  }));

  fireEvent.click(screen.getByRole("button", { name: "Save as draft claim" }));
  expect((await screen.findByRole("link", { name: "Open draft claim" })).getAttribute("href")).toBe("/cases/case/claims/draft-id");
  expect(writes["/api/v1/cases/case/quantity-comparisons/draft"]).toEqual({
    permitted_version_id: "schedule", invoiced_version_id: "invoice", candidate_id: candidate.id,
  });

  fireEvent.click(left.getByRole("button", { name: "Correct extracted quantity" }));
  fireEvent.change(left.getByLabelText("Quantity and unit from the original"), { target: { value: "560 m" } });
  fireEvent.change(left.getByLabelText("Why the extraction needs correction"), { target: { value: "Rechecked the rendered schedule" } });
  fireEvent.click(left.getByRole("button", { name: "Record reviewed correction" }));
  expect(await screen.findByText(/No unambiguous quantity differences found/)).toBeDefined();
  expect(writes["/api/v1/cases/case/quantity-comparisons/correction"]).toMatchObject({
    role: "permitted", value: "560 m", candidate_id: candidate.id,
  });
  expect(screen.queryByText("Invoice minus schedule 60 m")).toBeNull();
});
