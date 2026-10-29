import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import UploadPage from "./page";

const caseContext = vi.hoisted(() => ({
  workspaceId: "0193a001-0000-7000-8000-000000000001",
  caseId: "0193a001-0000-7000-8000-000000000002",
}));

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => caseContext,
}));

const workspaceId = caseContext.workspaceId;
const caseId = caseContext.caseId;
const accepted = {
  source_id: "0193a001-0000-7000-8000-000000000003",
  version_id: "0193a001-0000-7000-8000-000000000004",
  job_id: "0193a001-0000-7000-8000-000000000005",
  artifact_sha256: "a".repeat(64),
  duplicate_within_case: true,
  status: "duplicate_accepted",
};
const sessionId = "0193a001-0000-7000-8000-000000000006";
const succeededRun = {
  id: "0193a001-0000-7000-8000-000000000007",
  job_id: accepted.job_id,
  state: "succeeded",
  source_version_id: accepted.version_id,
  unavailable_capabilities: [] as string[],
  error_code: "",
  result_digest: "b".repeat(64),
};

function jsonResponse<T>(body: T, status = 200): Response {
  return {
    ok: status < 400,
    status,
    text: () => Promise.resolve(body === undefined ? "" : JSON.stringify(body)),
  } as Response;
}

function mockUpload(runResponse: () => Response | Promise<Response> = () => jsonResponse(succeededRun)) {
  const fetchMock = vi.fn(async (rawUrl: string, _init?: RequestInit) => {
    const url = String(rawUrl);
    if (url === `/api/v1/cases/${caseContext.caseId}/upload-sessions?workspace_id=${caseContext.workspaceId}`) {
      return jsonResponse({ session_id: sessionId, upload_url: "https://uploads.example/session-1" });
    }
    if (url === "https://uploads.example/session-1") return jsonResponse({});
    if (url === `/api/v1/upload-sessions/${sessionId}/finalize?workspace_id=${caseContext.workspaceId}&case_id=${caseContext.caseId}`) {
      return jsonResponse(accepted);
    }
    if (url === `/api/v1/jobs/${accepted.job_id}/run?workspace_id=${caseContext.workspaceId}&case_id=${caseContext.caseId}`) {
      return runResponse();
    }
    return jsonResponse({ code: "not_found", detail: url }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

async function uploadFile() {
  const file = new File(["hello"], "report.pdf", { type: "application/pdf" });
  fireEvent.change(screen.getByTestId("upload-file-input"), { target: { files: [file] } });
  fireEvent.click(screen.getByRole("button", { name: "Upload + finalize" }));
  await waitFor(() =>
    expect(screen.getByTestId("upload-message").textContent).toBe(`accepted: ${accepted.source_id}`),
  );
  return file;
}

function expectAcceptedSource() {
  const session = within(screen.getByTestId("upload-session-status"));
  expect(session.getByText("Session accepted")).toBeDefined();
  expect(session.getByText(accepted.source_id)).toBeDefined();
  expect(session.getByText(accepted.version_id)).toBeDefined();
  expect(session.getByText(accepted.job_id)).toBeDefined();
  expect(session.getByText(accepted.artifact_sha256)).toBeDefined();
  expect(screen.getByTestId("upload-message").textContent).toBe(`accepted: ${accepted.source_id}`);
  expect(session.getByRole("link", { name: "Open source library" }).getAttribute("href")).toBe(
    `/cases/${caseContext.caseId}/sources`,
  );
}

beforeEach(() => {
  caseContext.workspaceId = workspaceId;
  caseContext.caseId = caseId;
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("UploadPage", () => {
  test("preserves the create, byte-upload, and finalize sequence and payload", async () => {
    const fetchMock = mockUpload();

    render(<UploadPage />);
    const file = await uploadFile();
    expect(screen.getByText("report.pdf")).toBeDefined();
    expect(screen.getByText("report.pdf-5")).toBeDefined();

    expectAcceptedSource();
    expect(screen.getByText("duplicate_accepted")).toBeDefined();
    expect(screen.getByText("Duplicate within case")).toBeDefined();

    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [createUrl, createInit] = fetchMock.mock.calls[0];
    expect(String(createUrl)).toBe(`/api/v1/cases/${caseId}/upload-sessions?workspace_id=${workspaceId}`);
    expect(createInit?.method).toBe("POST");
    expect(JSON.parse(String(createInit?.body))).toEqual({
      filename: "report.pdf",
      declared_mime: "application/pdf",
      declared_size: 5,
      source_type: "uploaded",
      access_basis: "lawfully obtained upload",
      idempotency_key: "report.pdf-5",
    });

    const [bytesUrl, bytesInit] = fetchMock.mock.calls[1];
    expect(String(bytesUrl)).toBe("https://uploads.example/session-1");
    expect(bytesInit?.method).toBe("PUT");
    expect(bytesInit?.body).toBe(file);

    const [finalizeUrl, finalizeInit] = fetchMock.mock.calls[2];
    expect(String(finalizeUrl)).toBe(
      `/api/v1/upload-sessions/${sessionId}/finalize?workspace_id=${workspaceId}&case_id=${caseId}`,
    );
    expect(finalizeInit?.method).toBe("POST");
    expect(finalizeInit?.body).toBe("{}");
    expect(screen.queryByTestId("upload-processing-result")).toBeNull();
    expect((screen.getByRole("button", { name: "Run processing" }) as HTMLButtonElement).disabled).toBe(false);
  });

  test("stops after a failed session and keeps the existing failure message", async () => {
    const fetchMock = vi.fn(async () =>
      jsonResponse({ code: "ingest_failed", detail: "Stored bytes rejected." }, 500),
    );
    vi.stubGlobal("fetch", fetchMock);

    render(<UploadPage />);
    const file = new File(["hello"], "report.pdf", { type: "application/pdf" });
    const input = screen.getByTestId("upload-file-input") as HTMLInputElement;
    Object.defineProperty(input, "files", { configurable: true, value: [file] });
    fireEvent.change(input);
    fireEvent.click(screen.getByRole("button", { name: "Upload + finalize" }));

    await waitFor(() =>
      expect(screen.getByTestId("upload-message").textContent).toBe("session failed: 500"),
    );
    expect(screen.getByTestId("api-error")).toBeDefined();
    expect(screen.queryByRole("button", { name: "Run processing" })).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  test("runs only on explicit action with the finalized job and current scoped IDs, and waits for the actual result", async () => {
    caseContext.workspaceId = "0193b001-0000-7000-8000-000000000001";
    caseContext.caseId = "0193b001-0000-7000-8000-000000000002";
    let resolveRun!: (value: Response) => void;
    const fetchMock = mockUpload(() => new Promise<Response>((resolve) => { resolveRun = resolve; }));
    render(<UploadPage />);
    await uploadFile();
    expect(fetchMock).toHaveBeenCalledTimes(3);
    const button = screen.getByRole("button", { name: "Run processing" }) as HTMLButtonElement;
    fireEvent.click(button);
    await waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(4));
    expect(button.disabled).toBe(true);
    expect((screen.getByRole("button", { name: "Upload + finalize" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(button);
    expect(fetchMock).toHaveBeenCalledTimes(4);
    expect(screen.getByTestId("upload-processing-message").textContent).toContain("waiting for the API result");
    expect(screen.queryByTestId("upload-processing-result")).toBeNull();
    const [url, init] = fetchMock.mock.calls[3];
    expect(url).toBe(`/api/v1/jobs/${accepted.job_id}/run?workspace_id=${caseContext.workspaceId}&case_id=${caseContext.caseId}`);
    expect(init?.method).toBe("POST");
    expect(init?.body).toBeUndefined();

    resolveRun(jsonResponse(succeededRun));
    const result = within(await screen.findByTestId("upload-processing-result"));
    expect(result.getByText("succeeded")).toBeDefined();
    expect(result.getByText(succeededRun.id)).toBeDefined();
    expect(result.getByText(succeededRun.job_id)).toBeDefined();
    expect(result.getByText(succeededRun.source_version_id)).toBeDefined();
    expect(result.getByText(succeededRun.result_digest)).toBeDefined();
    expect(screen.getByTestId("upload-processing-message").textContent).toBe("Processing succeeded as reported by the API.");
    expectAcceptedSource();
  });

  test("an HTTP-200 failed run is a processing failure and preserves accepted source facts", async () => {
    const fetchMock = mockUpload(() => jsonResponse({
      ...succeededRun, state: "failed", error_code: "required_stage_failed", result_digest: "",
      unavailable_capabilities: ["render"],
    }));
    render(<UploadPage />);
    await uploadFile();
    fireEvent.click(screen.getByRole("button", { name: "Run processing" }));
    const result = within(await screen.findByTestId("upload-processing-result"));
    expect(result.getByText("failed")).toBeDefined();
    expect(result.getByText("required_stage_failed")).toBeDefined();
    expect(result.getByText("render")).toBeDefined();
    expect(result.getByText("Not returned")).toBeDefined();
    expect(screen.getByTestId("upload-processing-message").textContent).toContain("Processing failed (required_stage_failed)");
    expect(screen.queryByText("succeeded")).toBeNull();
    expectAcceptedSource();
    // Running again is not a substitute for the backend's retry eligibility command.
    fireEvent.click(screen.getByRole("button", { name: "Run processing" }));
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  test.each([
    ["partial", "Processing is partial, not complete.", ["tables", "images"]],
    ["canceled", "Processing was canceled.", []],
    ["queued", "Completion is not confirmed.", []],
  ])("displays returned %s state without implying completion", async (state, message, unavailable) => {
    mockUpload(() => jsonResponse({
      ...succeededRun, state, unavailable_capabilities: unavailable, result_digest: "",
    }));
    render(<UploadPage />);
    await uploadFile();
    fireEvent.click(screen.getByRole("button", { name: "Run processing" }));
    const result = within(await screen.findByTestId("upload-processing-result"));
    expect(result.getByText(state as string)).toBeDefined();
    expect(screen.getByTestId("upload-processing-message").textContent).toContain(message);
    if (state === "partial") expect(result.getByText("tables, images")).toBeDefined();
    expect(screen.queryByText("succeeded")).toBeNull();
    expectAcceptedSource();
  });

  test.each([500, 403])("HTTP %s from processing retains the accepted upload and shows the API error", async (status) => {
    const fetchMock = mockUpload(() => jsonResponse({ code: "processing_unavailable", detail: "Processing cannot run." }, status));
    render(<UploadPage />);
    await uploadFile();
    fireEvent.click(screen.getByRole("button", { name: "Run processing" }));
    await screen.findByTestId(status === 403 ? "access-denied" : "api-error");
    expect(screen.getByText(/Processing cannot run\./)).toBeDefined();
    expect(screen.getByTestId("upload-processing-message").textContent).toContain("No run outcome was confirmed");
    expect(screen.queryByTestId("upload-processing-result")).toBeNull();
    expect(screen.queryByText("succeeded")).toBeNull();
    expectAcceptedSource();
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });

  test("switching case discards the previous accepted job instead of running it in the new scope", async () => {
    const fetchMock = mockUpload();
    const view = render(<UploadPage />);
    await uploadFile();
    caseContext.caseId = "0193c001-0000-7000-8000-000000000002";
    view.rerender(<UploadPage />);
    expect(screen.queryByTestId("upload-session-status")).toBeNull();
    expect(screen.queryByRole("button", { name: "Run processing" })).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });
});
