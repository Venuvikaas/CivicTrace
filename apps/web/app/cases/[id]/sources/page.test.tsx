import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import SourceViewerPage from "./page";

vi.mock("../../../../components/viewer/DocumentViewer", () => ({
  DocumentViewer: ({ versionId }: { versionId: string }) => (
    <div data-testid="viewer-stub" data-version-id={versionId} />
  ),
}));

vi.mock("../../../../lib/workspace-context", () => ({
  useCase: () => ({ workspaceId: "ws-1", caseId: "case-1" }),
}));

interface Deferred<T> {
  promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

function deferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

function jsonResponse<T>(body: T): Promise<Response> {
  return Promise.resolve({
    ok: true,
    status: 200,
    text: () => Promise.resolve(JSON.stringify(body)),
  } as Response);
}

function optionsOf(select: HTMLElement): string[] {
  return Array.from((select as HTMLSelectElement).options).map((o) => o.value);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SourceViewerPage async ordering", () => {
  test("late source response cannot overwrite a newer source's versions", async () => {
    const versionsA = deferred<{ versions: unknown[] }>();
    const versionsB = deferred<{ versions: unknown[] }>();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (rawUrl: string) => {
        const url = String(rawUrl);
        if (url.includes("/api/v1/cases/case-1/sources")) {
          return jsonResponse({
            items: [
              { id: "src-a", source_type: "uploaded", original_filename: "a.pdf" },
              { id: "src-b", source_type: "uploaded", original_filename: "b.pdf" },
            ],
          });
        }
        if (url.includes("/api/v1/sources/src-a?")) return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify(await versionsA.promise),
        } as Response;
        if (url.includes("/api/v1/sources/src-b?")) return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify(await versionsB.promise),
        } as Response;
        return jsonResponse({ code: "not_found", detail: url });
      }),
    );

    render(<SourceViewerPage />);
    const sourceSelect = (await screen.findByTestId("source-select")) as HTMLSelectElement;
    fireEvent.change(sourceSelect, { target: { value: "src-a" } });
    fireEvent.change(sourceSelect, { target: { value: "src-b" } });
    expect(sourceSelect.value).toBe("src-b");

    await act(async () => {
      versionsB.resolve({ versions: [{ id: "ver-b", version_no: 1, status: "ready", processing_status: "complete" }] });
      await Promise.resolve();
    });
    await waitFor(() => {
      const versionSelect = screen.getByTestId("version-select") as HTMLSelectElement;
      expect(optionsOf(versionSelect)).toContain("ver-b");
    });

    await act(async () => {
      versionsA.resolve({ versions: [{ id: "ver-a", version_no: 1, status: "ready", processing_status: "complete" }] });
      await Promise.resolve();
    });
    await waitFor(() => expect(screen.getByTestId("viewer-message").textContent).toBe(""));
    const versionSelect = screen.getByTestId("version-select") as HTMLSelectElement;
    expect(optionsOf(versionSelect)).not.toContain("ver-a");
    expect(screen.queryByText(/diagnostics failed/)).toBeNull();
  });

  test("late diagnostics cannot overwrite a newer version's diagnostics", async () => {
    const diagA = deferred<{ items: unknown[] }>();
    const diagB = deferred<{ items: unknown[] }>();
    vi.stubGlobal(
      "fetch",
      vi.fn(async (rawUrl: string) => {
        const url = String(rawUrl);
        if (url.includes("/api/v1/cases/case-1/sources")) {
          return jsonResponse({ items: [{ id: "src-c", source_type: "uploaded", original_filename: "c.pdf" }] });
        }
        if (url.includes("/api/v1/sources/src-c?")) {
          return jsonResponse({
            versions: [
              { id: "ver-a", version_no: 1, status: "ready", processing_status: "complete" },
              { id: "ver-b", version_no: 2, status: "ready", processing_status: "complete" },
            ],
          });
        }
        if (url.includes("/api/v1/sources/versions/ver-a/diagnostics")) return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify(await diagA.promise),
        } as Response;
        if (url.includes("/api/v1/sources/versions/ver-b/diagnostics")) return {
          ok: true,
          status: 200,
          text: async () => JSON.stringify(await diagB.promise),
        } as Response;
        return jsonResponse({ code: "not_found", detail: url });
      }),
    );

    render(<SourceViewerPage />);
    fireEvent.change(await screen.findByTestId("source-select"), { target: { value: "src-c" } });
    const versionSelect = (await screen.findByTestId("version-select")) as HTMLSelectElement;
    fireEvent.change(versionSelect, { target: { value: "ver-a" } });
    fireEvent.change(versionSelect, { target: { value: "ver-b" } });
    expect(versionSelect.value).toBe("ver-b");

    await act(async () => {
      diagB.resolve({ items: [{ id: "d-b", code: "bbox_ok", detail: "ok", acknowledged_by: "" }] });
      await Promise.resolve();
    });
    await waitFor(() => expect(screen.getByTestId("viewer-message").textContent).toContain("1 diagnostic"));
    expect(screen.getByText(/bbox_ok/)).toBeDefined();

    await act(async () => {
      diagA.resolve({ items: [{ id: "d-a", code: "stale_diag", detail: "old", acknowledged_by: "" }] });
      await Promise.resolve();
    });
    await waitFor(() => expect(screen.getByTestId("viewer-message").textContent).toContain("1 diagnostic"));
    expect(screen.queryByText(/stale_diag/)).toBeNull();
    expect(screen.getByText(/bbox_ok/)).toBeDefined();
    expect(screen.getByTestId("viewer-stub").getAttribute("data-version-id")).toBe("ver-b");
  });
});
