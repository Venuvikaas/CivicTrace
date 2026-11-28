import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { EvidenceValueVerification, type ValueVerification } from "./EvidenceValueVerification";

const target = { source_version_id: "sv-1", target_type: "region" as const, target_id: "reg-1" };
const record: ValueVerification = { ...target, id: "proof-1", confirmed_value: "1200 m", visually_verified: true,
  reviewer_id: "server-reviewer", created_at: "2026-10-29T12:00:00Z", processing_run_id: "run-1", current: true };
function response(body: unknown, status = 200) {
  return { ok: status < 400, status, text: async () => JSON.stringify(body) } as Response;
}
afterEach(() => vi.unstubAllGlobals());

test("creates only on explicit request with the strict DTO, then requires explicit selection of a current durable record", async () => {
  const onSelect = vi.fn();
  let stored = false;
  let complete!: (value: Response) => void;
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "POST") return new Promise<Response>((resolve) => { complete = resolve; });
    return response({ items: stored ? [record] : [] });
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<EvidenceValueVerification workspaceId="ws-1" caseId="case-1" target={target} initialValue="1200 m" label="quantity" lowConfidence onSelect={onSelect} />);
  await screen.findByText(/No durable verification records/);
  expect(fetchMock.mock.calls).toHaveLength(1);
  expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/cases/case-1/evidence-verifications?workspace_id=ws-1&source_version_id=sv-1&target_type=region&target_id=reg-1");
  fireEvent.change(screen.getByLabelText("quantity verification reason"), { target: { value: "Read exact rendered value" } });
  const button = screen.getByRole("button", { name: "Create value verification" }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText("quantity visually inspected"));
  fireEvent.click(button);
  await waitFor(() => expect(fetchMock.mock.calls).toHaveLength(2));
  expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({
    ...target, confirmed_value: "1200 m", reason: "Read exact rendered value", visually_verified: true,
  });
  expect(fetchMock.mock.calls[1][0]).toBe("/api/v1/cases/case-1/evidence-verifications?workspace_id=ws-1");
  expect(onSelect.mock.calls.every(([value]) => value === null)).toBe(true);
  expect(screen.queryByText(/Server recorded verification/)).toBeNull();
  await act(async () => { stored = true; complete(response(record, 201)); });
  await screen.findByRole("option", { name: /proof-1 · current/ });
  expect((screen.getByLabelText("quantity verification") as HTMLSelectElement).value).toBe("");
  expect(screen.getByText(/reviewer server-reviewer/).textContent).toContain("2026-10-29T12:00:00Z");
  fireEvent.change(screen.getByLabelText("quantity verification"), { target: { value: "proof-1" } });
  expect(onSelect).toHaveBeenLastCalledWith(record);
});

test("lists stale and nonvisual records honestly and rejects unrelated target proofs", async () => {
  const onSelect = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async () => response({ items: [
    { ...record, id: "stale-proof", current: false, unmet_reason: "stale_verification" },
    { ...record, id: "nonvisual-proof", visually_verified: false },
    { ...record, id: "wrong-target", target_id: "reg-other" },
  ] })));
  render(<EvidenceValueVerification workspaceId="ws-1" caseId="case-1" target={target} initialValue="1200 m" label="quantity" lowConfidence onSelect={onSelect} />);
  const stale = await screen.findByRole("option", { name: /stale-proof/ }) as HTMLOptionElement;
  expect(stale.disabled).toBe(true);
  expect((screen.getByRole("option", { name: /nonvisual-proof/ }) as HTMLOptionElement).disabled).toBe(true);
  expect(screen.getByText(/stale \/ ineligible: stale_verification/)).toBeDefined();
  expect(screen.queryByRole("option", { name: /wrong-target/ })).toBeNull();
  fireEvent.change(screen.getByLabelText("quantity verification"), { target: { value: "stale-proof" } });
  expect(onSelect).toHaveBeenLastCalledWith(null);
});

test.each(["stale_verification", "verification_value_mismatch", "correction_target_mismatch", "integrity_schema_required"])("server rejection %s never creates selected/verified state", async (code) => {
  const onSelect = vi.fn();
  const fetchMock = vi.fn(async (_url: string, init?: RequestInit) => init?.method === "POST"
    ? response({ code, detail: "Cannot verify this target." }, code === "integrity_schema_required" ? 503 : 409)
    : response({ items: [] }));
  vi.stubGlobal("fetch", fetchMock);
  render(<EvidenceValueVerification workspaceId="ws-1" caseId="case-1" target={target} initialValue="1200 m" label="quantity" onSelect={onSelect} />);
  await screen.findByText(/No durable verification records/);
  fireEvent.change(screen.getByLabelText("quantity verification reason"), { target: { value: "Check correction" } });
  fireEvent.change(screen.getByLabelText("quantity correction id"), { target: { value: "accepted-correction" } });
  fireEvent.click(screen.getByRole("button", { name: "Create value verification" }));
  await screen.findByTestId("api-error");
  expect(JSON.parse(String(fetchMock.mock.calls[1][1]?.body))).toEqual({ ...target, confirmed_value: "1200 m", reason: "Check correction", visually_verified: false, correction_annotation_id: "accepted-correction" });
  expect(screen.getByText(`${code}: Cannot verify this target.`)).toBeDefined();
  expect(screen.queryByText(/Server recorded verification/)).toBeNull();
  expect(onSelect.mock.calls.every(([value]) => value === null)).toBe(true);
});

test("changing targets aborts a pending verification and drops its late response", async () => {
  let finish!: (value: Response) => void;
  let signal: AbortSignal | null | undefined;
  const onSelect = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      signal = init.signal;
      return new Promise<Response>((resolve) => { finish = resolve; });
    }
    return response({ items: [] });
  }));
  const props = { workspaceId: "ws-1", caseId: "case-1", target, initialValue: "1200 m", label: "quantity", onSelect };
  const view = render(<EvidenceValueVerification {...props} />);
  await screen.findByText(/No durable verification records/);
  fireEvent.change(screen.getByLabelText("quantity verification reason"), { target: { value: "Inspected" } });
  fireEvent.click(screen.getByRole("button", { name: "Create value verification" }));
  await waitFor(() => expect(signal).toBeDefined());
  view.rerender(<EvidenceValueVerification {...props} target={{ ...target, target_id: "reg-2" }} />);
  expect(signal?.aborted).toBe(true);
  await act(async () => { finish(response(record, 201)); });
  expect(screen.queryByText(/Server recorded verification/)).toBeNull();
  expect(onSelect.mock.calls.every(([value]) => value === null)).toBe(true);
});

test("uses newly committed callbacks without refetching or clearing proof on callback-only changes", async () => {
  const oldSelect = vi.fn();
  const oldAvailability = vi.fn();
  const newSelect = vi.fn();
  const newAvailability = vi.fn();
  const fetchMock = vi.fn(async () => response({ items: [record] }));
  vi.stubGlobal("fetch", fetchMock);
  const props = { workspaceId: "ws-1", caseId: "case-1", target, initialValue: "1200 m", label: "quantity" };
  const view = render(<EvidenceValueVerification {...props} onSelect={oldSelect} onAvailability={oldAvailability} />);
  await screen.findByRole("option", { name: /proof-1 · current/ });
  oldSelect.mockClear();
  oldAvailability.mockClear();

  view.rerender(<EvidenceValueVerification {...props} onSelect={newSelect} onAvailability={newAvailability} />);
  expect(fetchMock).toHaveBeenCalledTimes(1);
  expect(newSelect).not.toHaveBeenCalled();
  fireEvent.change(screen.getByLabelText("quantity verification"), { target: { value: record.id } });
  expect(newSelect).toHaveBeenLastCalledWith(record);
  expect(oldSelect).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole("button", { name: "Refresh verification records" }));
  await waitFor(() => expect(newAvailability).toHaveBeenLastCalledWith(true));
  expect(fetchMock).toHaveBeenCalledTimes(2);
  expect(newSelect).toHaveBeenLastCalledWith(null);
  expect(oldSelect).not.toHaveBeenCalled();
  expect(oldAvailability).not.toHaveBeenCalled();
});
