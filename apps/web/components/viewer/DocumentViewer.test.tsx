import { act, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { DocumentViewer } from "./DocumentViewer";
import type { SelectedRegion } from "./types";

vi.mock("./usePdfDocument", () => ({
  usePdfDocument: () => ({ pdf: { numPages: 2 }, numPages: 2, loading: false, error: null }),
}));

const preview = vi.hoisted(() => ({ enabled: false }));

vi.mock("./PdfPageCanvas", async () => {
  const { useEffect, useRef } = await import("react");
  return {
    PdfPageCanvas: ({ pageNumber, scale, onRendered }: {
      pageNumber: number;
      scale: number;
      onRendered?: (canvas: HTMLCanvasElement, page: number, scale: number) => void;
    }) => {
      const ref = useRef<HTMLCanvasElement | null>(null);
      useEffect(() => {
        if (preview.enabled && ref.current) onRendered?.(ref.current, pageNumber, scale);
      }, [onRendered, pageNumber, scale]);
      return <canvas ref={ref} width={612} height={792} data-testid="pdf-canvas-stub" data-page={pageNumber} />;
    },
  };
});

const PAGES = [
  { id: "page-1", page_index: 0, label: "1", width_pt: 612, height_pt: 792, rotation_deg: 0, readability: "ok", run_id: "r1" },
  { id: "page-2", page_index: 1, label: "2", width_pt: 612, height_pt: 792, rotation_deg: 0, readability: "ok", run_id: "r1" },
];

const REGIONS: Record<string, unknown[]> = {
  "page-1": [
    { id: "reg-a", kind: "text", bbox: [72, 72, 300, 120], raw_text: "OCR Alpha", normalized_text: "OCR Alpha", effective_text: "Reviewed Alpha", confidence: 0.9 },
    { id: "reg-b", kind: "text", bbox: [72, 200, 300, 260], effective_text: "Beta", confidence: 0.5 },
  ],
  "page-2": [
    { id: "reg-c", kind: "table", bbox: [72, 300, 400, 400], effective_text: "Gamma", confidence: 0.7 },
  ],
};

function stubFetch() {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (rawUrl: string) => {
      const url = String(rawUrl);
      const json = (status: number, body: unknown) => ({
        ok: status >= 200 && status < 300,
        status,
        text: async () => JSON.stringify(body),
        arrayBuffer: async () => new TextEncoder().encode("%PDF-1.4").buffer,
      });
      if (url.includes("/pages?workspace_id=")) return json(200, { items: PAGES });
      if (url.includes("/original?")) return json(200, {});
      const match = url.match(/\/pages\/([^/?]+)\/regions/);
      if (match) return json(200, { items: REGIONS[match[1]] ?? [] });
      return json(404, { code: "not_found", detail: "Not found." });
    }),
  );
}

afterEach(() => {
  preview.enabled = false;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe("DocumentViewer", () => {
  test("observes available width after loading and preserves bbox scaling when zoom changes", async () => {
    stubFetch();
    let resized: ResizeObserverCallback = () => {};
    const observe = vi.fn();
    vi.stubGlobal("ResizeObserver", class {
      constructor(callback: ResizeObserverCallback) { resized = callback; }
      observe = observe;
      disconnect = vi.fn();
    });
    render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" />);
    const viewer = await screen.findByTestId("document-viewer");
    expect(observe).toHaveBeenCalledWith(viewer);
    await screen.findByTestId("region-box-reg-a");
    act(() => resized([{ contentRect: { width: 480 } } as ResizeObserverEntry], {} as ResizeObserver));
    expect(parseFloat(screen.getByTestId("region-box-reg-a").style.left)).toBeCloseTo(72 * 480 / 612);
    fireEvent.click(screen.getByTestId("zoom-in"));
    expect(parseFloat(screen.getByTestId("region-box-reg-a").style.left)).toBeCloseTo(72 * 600 / 612);
    fireEvent.click(screen.getByTestId("zoom-reset"));
    expect(parseFloat(screen.getByTestId("region-box-reg-a").style.left)).toBeCloseTo(72 * 480 / 612);
  });

  test("loads pages, shows indicator, and overlays current-page regions", async () => {
    stubFetch();
    render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" />);
    expect(await screen.findByTestId("document-viewer")).toBeDefined();
    expect(screen.getByTestId("page-indicator").textContent).toContain("Page 1 of 2");
    expect(await screen.findByTestId("region-box-reg-a")).toBeDefined();
    expect(await screen.findByTestId("region-box-reg-b")).toBeDefined();
    expect(screen.queryByTestId("region-box-reg-c")).toBeNull();
  });

  test("navigation swaps the page and its regions", async () => {
    stubFetch();
    render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" />);
    await screen.findByTestId("region-box-reg-a");
    fireEvent.click(screen.getByTestId("page-next"));
    expect(screen.getByTestId("page-indicator").textContent).toContain("Page 2 of 2");
    expect(await screen.findByTestId("region-box-reg-c")).toBeDefined();
    expect(screen.queryByTestId("region-box-reg-a")).toBeNull();
  });

  test("selecting a region shows metadata and notifies for T3", async () => {
    stubFetch();
    const seen: (SelectedRegion | null)[] = [];
    render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" onRegionSelect={(s) => seen.push(s)} />);
    fireEvent.click(await screen.findByTestId("region-box-reg-a"));
    const panel = await screen.findByTestId("selected-region");
    expect(panel.textContent).toContain("reg-a");
    expect(panel.textContent).toContain("0.9");
    expect(seen.at(-1)).toMatchObject({ pageIndex: 0, pageId: "page-1", versionId: "ver-1" });
    expect((seen.at(-1)?.region.id as string) ?? "").toBe("reg-a");
    fireEvent.click(screen.getByTestId("selected-clear"));
    expect(screen.queryByTestId("selected-region")).toBeNull();
    expect(seen.at(-1)).toBeNull();
  });

  test("shows the exact original crop beside extracted text and reviewed text", async () => {
    preview.enabled = true;
    const drawImage = vi.fn();
    vi.spyOn(window.HTMLCanvasElement.prototype, "getContext")
      .mockImplementation((() => ({ drawImage })) as never);
    stubFetch();
    render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" />);
    fireEvent.click(await screen.findByTestId("region-box-reg-a"));
    expect(screen.getByRole("img", { name: "Original source region" })).toBeDefined();
    expect(drawImage).toHaveBeenCalledWith(
      screen.getByTestId("pdf-canvas-stub"), 72, 72, 228, 48, 0, 0, 228, 48,
    );
    expect(screen.getByText("OCR Alpha")).toBeDefined();
    expect(screen.getByText("Reviewed Alpha")).toBeDefined();
  });

  test("page change clears the selection", async () => {
    stubFetch();
    render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" />);
    fireEvent.click(await screen.findByTestId("region-box-reg-a"));
    await screen.findByTestId("selected-region");
    fireEvent.click(screen.getByTestId("page-next"));
    expect(screen.queryByTestId("selected-region")).toBeNull();
  });

  test("source-version change resets page and selection", async () => {
    stubFetch();
    const { rerender } = render(<DocumentViewer versionId="ver-1" workspaceId="ws-1" />);
    fireEvent.click(await screen.findByTestId("region-box-reg-b"));
    await screen.findByTestId("selected-region");
    rerender(<DocumentViewer versionId="ver-2" workspaceId="ws-1" />);
    expect(await screen.findByTestId("document-viewer")).toBeDefined();
    expect(screen.queryByTestId("selected-region")).toBeNull();
    expect(screen.getByTestId("page-indicator").textContent).toContain("Page 1 of 2");
  });

  test("empty page list renders the empty state", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({
        ok: true,
        status: 200,
        text: async () => JSON.stringify({ items: [] }),
        arrayBuffer: async () => new ArrayBuffer(0),
      })),
    );
    render(<DocumentViewer versionId="ver-9" workspaceId="ws-1" />);
    expect(await screen.findByTestId("viewer-empty")).toBeDefined();
  });
});
