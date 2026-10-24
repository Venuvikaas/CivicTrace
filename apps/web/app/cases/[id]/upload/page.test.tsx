import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import UploadPage from "./page";

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: "case-1" }),
}));

function jsonResponse<T>(body: T, status = 200): Response {
  return {
    ok: status < 400,
    status,
    text: () => Promise.resolve(body === undefined ? "" : JSON.stringify(body)),
  } as Response;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("UploadPage", () => {
  test("preserves the create, byte-upload, and finalize sequence and payload", async () => {
    const fetchMock = vi.fn(async (rawUrl: string, init?: RequestInit) => {
      const url = String(rawUrl);
      if (url.includes("/upload-sessions?")) {
        return jsonResponse({
          session_id: "sess-1",
          upload_url: "https://uploads.example/session-1",
        });
      }
      if (url === "https://uploads.example/session-1") {
        return jsonResponse({});
      }
      if (url.includes("/upload-sessions/sess-1/finalize")) {
        return jsonResponse({
          source_id: "src-1",
          version_id: "ver-1",
          artifact_sha256: "a".repeat(64),
          duplicate_within_case: true,
          job_id: "job-1",
          status: "duplicate_accepted",
        });
      }
      return jsonResponse({ code: "not_found", detail: url }, 404);
    });
    vi.stubGlobal("fetch", fetchMock);

    render(<UploadPage />);
    const file = new File(["hello"], "report.pdf", { type: "application/pdf" });
    const input = screen.getByTestId("upload-file-input") as HTMLInputElement;
    Object.defineProperty(input, "files", { configurable: true, value: [file] });
    fireEvent.change(input);
    expect(screen.getByText("report.pdf")).toBeDefined();
    expect(screen.getByText("report.pdf-5")).toBeDefined();

    fireEvent.click(screen.getByRole("button", { name: "Upload + finalize" }));

    await waitFor(() =>
      expect(screen.getByTestId("upload-message").textContent).toBe("accepted: src-1"),
    );
    expect(screen.getByTestId("upload-session-status")).toBeDefined();
    expect(screen.getByText("ver-1")).toBeDefined();
    expect(screen.getByText("job-1")).toBeDefined();
    expect(screen.getByText("duplicate_accepted")).toBeDefined();
    expect(screen.getByText("Duplicate within case")).toBeDefined();

    expect(fetchMock).toHaveBeenCalledTimes(3);
    const [createUrl, createInit] = fetchMock.mock.calls[0];
    expect(String(createUrl)).toBe("/api/v1/cases/case-1/upload-sessions?workspace_id=ws-1");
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
      "/api/v1/upload-sessions/sess-1/finalize?workspace_id=ws-1&case_id=case-1",
    );
    expect(finalizeInit?.method).toBe("POST");
    expect(finalizeInit?.body).toBe("{}");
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
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
