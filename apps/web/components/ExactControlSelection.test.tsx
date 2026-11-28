import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { ExactControlSelection } from "./ExactControlSelection";

function response(body: unknown, status = 200): Response {
  return { ok: status < 400, status, text: async () => JSON.stringify(body) } as Response;
}
afterEach(() => vi.unstubAllGlobals());

test.each([201, 409])("a changed target clears its control draft and drops late history/write responses (%s)", async (status) => {
  let finishRead!: (value: Response) => void;
  let finishWrite!: (value: Response) => void;
  let reads = 0;
  let oldReadSignal: AbortSignal | null | undefined;
  let oldWriteSignal: AbortSignal | null | undefined;
  const onChanged = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (_url: string, init?: RequestInit) => {
    if (init?.method === "POST") {
      oldWriteSignal = init.signal;
      return new Promise<Response>((resolve) => { finishWrite = resolve; });
    }
    if (++reads === 1) {
      oldReadSignal = init?.signal;
      return new Promise<Response>((resolve) => { finishRead = resolve; });
    }
    return response({ items: [{ id: "new-history", claim_id: "claim-1", input_role: "invoiced", status: "ambiguous", selected: "sv-2", scope: "New row" }] });
  }));
  const props = { workspaceId: "ws-1", caseId: "case-1", claimId: "claim-1", claimVersionId: "cv-1", inputRole: "invoiced" as const,
    currentVersion: true, citation: { source_version_id: "sv-1", target_type: "table_cell" as const, target_id: "cell-old" },
    available: true, disabled: false, onChanged };
  const view = render(<ExactControlSelection {...props} />);
  fireEvent.change(screen.getByLabelText("invoiced exact controlling target"), { target: { value: "table_cell:cell-old" } });
  fireEvent.change(screen.getByLabelText("invoiced control line_item"), { target: { value: "LI-old" } });
  fireEvent.change(screen.getByLabelText("invoiced control scope label"), { target: { value: "Old scope" } });
  fireEvent.change(screen.getByLabelText("invoiced control reason"), { target: { value: "Old reason" } });
  fireEvent.click(screen.getByRole("button", { name: "invoiced record controlling selection" }));
  await waitFor(() => expect(oldWriteSignal).toBeDefined());
  view.rerender(<ExactControlSelection {...props} citation={{ source_version_id: "sv-2", target_type: "table_cell", target_id: "cell-new" }} />);
  expect(oldReadSignal?.aborted).toBe(true);
  expect(oldWriteSignal?.aborted).toBe(true);
  expect((screen.getByLabelText("invoiced exact controlling target") as HTMLSelectElement).value).toBe("");
  expect((screen.getByLabelText("invoiced control line_item") as HTMLInputElement).value).toBe("");
  expect((screen.getByLabelText("invoiced control scope label") as HTMLInputElement).value).toBe("");
  expect((screen.getByLabelText("invoiced control reason") as HTMLInputElement).value).toBe("");
  expect((screen.getByRole("button", { name: "invoiced record controlling selection" }) as HTMLButtonElement).disabled).toBe(true);
  await screen.findByText(/new-history/);
  await act(async () => {
    finishRead(response({ items: [{ id: "old-history", claim_id: "claim-1", input_role: "invoiced", status: "confirmed", selected: "sv-1", scope: "Old row" }] }));
    finishWrite(response(status === 201 ? { id: "old-control", status: "confirmed" } : { code: "stale_target", detail: "Old target rejected." }, status));
  });
  expect(screen.queryByText(/old-history|old-control|Old target rejected/)).toBeNull();
  expect(screen.getByText(/new-history/)).toBeDefined();
  expect(onChanged).not.toHaveBeenCalled();
});
