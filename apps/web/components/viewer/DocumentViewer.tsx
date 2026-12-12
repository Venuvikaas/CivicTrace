"use client";

/* Composed document-review viewer (T2).
 *
 * Owns page state, region fetching, and selection state; PDF parsing and
 * painting live in usePdfDocument/PdfPageCanvas, coordinate math in
 * coordinates.ts. The selected region is surfaced through `onRegionSelect`
 * (and the metadata panel) for later T3 evidence-linking work — no
 * linking UI is built here.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { ApiError, apiFetch } from "../../lib/api";
import { ApiErrorView, LoadingState } from "../../lib/api-state";
import { PdfPageCanvas } from "./PdfPageCanvas";
import { RegionOverlay } from "./RegionOverlay";
import { displayLayoutForWidth, isValidBbox } from "./coordinates";
import { usePdfDocument } from "./usePdfDocument";
import type { SelectedRegion, ViewerPage, ViewerRegion } from "./types";

interface DocumentViewerProps {
  versionId: string;
  workspaceId: string;
  initialPageIndex?: number;
  onRegionSelect?: (selection: SelectedRegion | null) => void;
}

const FALLBACK_WIDTH_PX = 640;

export function DocumentViewer(props: DocumentViewerProps): React.JSX.Element {
  return <DocumentReview key={`${props.workspaceId}:${props.versionId}`} {...props} />;
}

function DocumentReview({
  versionId, workspaceId, initialPageIndex = 0, onRegionSelect,
}: DocumentViewerProps): React.JSX.Element {
  const [pages, setPages] = useState<ViewerPage[]>([]);
  const [pagesLoading, setPagesLoading] = useState(true);
  const [pagesError, setPagesError] = useState<ApiError | null>(null);
  const [pdfData, setPdfData] = useState<ArrayBuffer | null>(null);
  const [pdfError, setPdfError] = useState<ApiError | null>(null);
  const [pageIndex, setPageIndex] = useState(initialPageIndex);
  const [selected, setSelected] = useState<SelectedRegion | null>(null);
  const [zoom, setZoom] = useState(1);
  const [painted, setPainted] = useState<{
    canvas: HTMLCanvasElement;
    pageNumber: number;
    scale: number;
  } | null>(null);
  const onRendered = useCallback((canvas: HTMLCanvasElement, pageNumber: number, scale: number) => {
    setPainted({ canvas, pageNumber, scale });
  }, []);
  const [containerWidth, setContainerWidth] = useState(FALLBACK_WIDTH_PX);
  const [container, setContainer] = useState<HTMLElement | null>(null);

  // Fit-width measuring; jsdom/tests keep the fallback width.
  useEffect(() => {
    if (!container || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver((entries) => {
      const width = entries[0]?.contentRect.width;
      if (width && width > 0) setContainerWidth(width);
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [container]);

  // Source-version change clears page/region/selection state and refetches.
  useEffect(() => {
    let cancelled = false;
    onRegionSelect?.(null);
    apiFetch<{ items: ViewerPage[] }>(
      `/sources/versions/${versionId}/pages?workspace_id=${workspaceId}`,
    )
      .then((body) => {
        if (!cancelled) setPages(body.items);
      })
      .catch((e) => {
        if (!cancelled) setPagesError(e as ApiError);
      })
      .finally(() => {
        if (!cancelled) setPagesLoading(false);
      });
    apiFetch<ArrayBuffer>(
      `/sources/versions/${versionId}/original?workspace_id=${workspaceId}`,
      { raw: "arrayBuffer" },
    )
      .then((buffer) => {
        if (!cancelled) setPdfData(buffer);
      })
      .catch((e) => {
        if (!cancelled) setPdfError(e as ApiError);
      });
    return () => {
      cancelled = true;
    };
    // onRegionSelect is a stable parent callback contract; version/workspace
    // drive refetching.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [versionId, workspaceId]);

  const page = pages[pageIndex] ?? null;
  const { pdf, numPages, loading: pdfLoading, error: pdfDocError } = usePdfDocument(pdfData);

  const handleSelect = useCallback(
    (region: ViewerRegion | null) => {
      if (!region || !page) {
        setSelected(null);
        onRegionSelect?.(null);
        return;
      }
      const selection: SelectedRegion = {
        region,
        pageIndex,
        pageId: page.id,
        versionId,
      };
      setSelected(selection);
      onRegionSelect?.(selection);
    },
    [page, pageIndex, versionId, onRegionSelect],
  );

  const goTo = useCallback(
    (next: number) => {
      if (pages.length === 0) return;
      const clamped = Math.min(pages.length - 1, Math.max(0, next));
      setPageIndex(clamped);
      setSelected(null);
      onRegionSelect?.(null);
    },
    [pages.length, onRegionSelect],
  );

  if (pagesLoading) return <LoadingState message="Loading document…" />;
  if (pagesError) return <ApiErrorView error={pagesError} />;
  if (pages.length === 0) {
    return <p data-testid="viewer-empty">No pages processed for this source version yet.</p>;
  }

  const layout = page
    ? displayLayoutForWidth(page, containerWidth * Math.min(4, Math.max(0.5, zoom)))
    : null;

  return (
    <PageRegions key={page?.id ?? "none"} pageId={page?.id ?? null} workspaceId={workspaceId}>
      {({ regions, regionsLoading, regionsError }) => (
    <section ref={setContainer} data-testid="document-viewer" aria-label="Document viewer" style={{ width: "100%", minWidth: 0 }}>
      <div>
        <button onClick={() => goTo(pageIndex - 1)} disabled={pageIndex === 0} aria-label="previous page" data-testid="page-prev">
          Prev
        </button>{" "}
        <span data-testid="page-indicator">
          Page {pageIndex + 1} of {pages.length}
          {page ? ` (${page.label || `p${page.page_index}`})` : ""}
        </span>{" "}
        <button
          onClick={() => goTo(pageIndex + 1)}
          disabled={pageIndex >= pages.length - 1}
          aria-label="next page"
          data-testid="page-next"
        >
          Next
        </button>{" "}
        <button onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))} aria-label="zoom out" data-testid="zoom-out">
          −
        </button>{" "}
        <button onClick={() => setZoom((z) => Math.min(4, z + 0.25))} aria-label="zoom in" data-testid="zoom-in">
          +
        </button>{" "}
        <button onClick={() => setZoom(1)} aria-label="reset zoom" data-testid="zoom-reset">
          Fit
        </button>
      </div>
      {pdfError ? (
        <ApiErrorView error={pdfError} />
      ) : pdfDocError ? (
        <p data-testid="viewer-error" role="alert">
          {pdfDocError}
        </p>
      ) : pdfLoading || !pdf ? (
        <LoadingState message="Loading PDF…" />
      ) : page && layout ? (
        <div style={{ maxWidth: "100%", overflow: "auto" }}>
        <div style={{ position: "relative", width: layout.displayWidth }}>
          <PdfPageCanvas
            pdf={pdf}
            pageNumber={pageIndex + 1}
            scale={layout.scale}
            displayWidth={layout.displayWidth}
            displayHeight={layout.displayHeight}
            rotationDeg={page.rotation_deg ?? 0}
            onRendered={onRendered}
          />
          <RegionOverlay
            regions={regions}
            scale={layout.scale}
            selectedId={selected?.region.id ?? null}
            onSelect={handleSelect}
          />
        </div>
        </div>
      ) : null}
      {regionsLoading ? <p data-testid="regions-loading">Loading regions…</p> : null}
      {regionsError ? <ApiErrorView error={regionsError} /> : null}
      {!regionsLoading && !regionsError && regions.length === 0 && pdf && !pdfLoading ? (
        <p data-testid="regions-empty">No regions on this page.</p>
      ) : null}
      {selected ? (
        <aside data-testid="selected-region" aria-label="Selected region">
          <h3>Selected region</h3>
          {page && painted && painted.pageNumber === pageIndex + 1 && painted.scale === layout?.scale ? (
            <RegionCrop canvas={painted.canvas} bbox={selected.region.bbox} page={page} />
          ) : null}
          <dl>
            <dt>Region</dt>
            <dd data-testid="selected-region-id">{selected.region.id}</dd>
            <dt>Kind</dt>
            <dd>{selected.region.kind ?? "—"}</dd>
            <dt>Bounding box (pt)</dt>
            <dd>[{selected.region.bbox.join(", ")}]</dd>
            <dt>Confidence</dt>
            <dd>{selected.region.confidence ?? "—"}</dd>
            <dt>Extracted text</dt>
            <dd>{selected.region.raw_text || selected.region.normalized_text || "No readable text"}</dd>
            {selected.region.effective_text && selected.region.effective_text !== selected.region.normalized_text ? (
              <>
                <dt>Reviewed text</dt>
                <dd>{selected.region.effective_text}</dd>
              </>
            ) : null}
          </dl>
          <button onClick={() => handleSelect(null)} data-testid="selected-clear">
            Clear selection
          </button>
        </aside>
      ) : null}
      <p data-testid="pdf-count-note">
        PDF pages: {numPages || "…"}; processed pages: {pages.length}
      </p>
    </section>
      )}
    </PageRegions>
  );
}


function RegionCrop({
  canvas, bbox, page,
}: {
  canvas: HTMLCanvasElement;
  bbox: ViewerRegion["bbox"];
  page: ViewerPage;
}): React.JSX.Element | null {
  const crop = useRef<HTMLCanvasElement | null>(null);
  const [left, top, right, bottom] = bbox;
  const valid = isValidBbox(bbox) && right <= page.width_pt && bottom <= page.height_pt;

  useEffect(() => {
    const output = crop.current;
    if (!valid || !output) return;
    const context = output.getContext("2d");
    if (!context) return;
    const scaleX = canvas.width / page.width_pt;
    const scaleY = canvas.height / page.height_pt;
    const width = (right - left) * scaleX;
    const height = (bottom - top) * scaleY;
    output.width = Math.max(1, Math.round(width));
    output.height = Math.max(1, Math.round(height));
    context.drawImage(
      canvas, left * scaleX, top * scaleY, width, height, 0, 0, output.width, output.height,
    );
  }, [canvas, left, top, right, bottom, page.width_pt, page.height_pt, valid]);

  if (!valid) return null;
  return <canvas ref={crop} role="img" aria-label="Original source region" style={{ maxWidth: "100%" }} />;
}


interface PageRegionState {
  regions: ViewerRegion[];
  regionsLoading: boolean;
  regionsError: ApiError | null;
}

function PageRegions({ pageId, workspaceId, children }: {
  pageId: string | null;
  workspaceId: string;
  children: (state: PageRegionState) => ReactNode;
}) {
  const [state, setState] = useState<PageRegionState>({
    regions: [], regionsLoading: pageId !== null, regionsError: null,
  });
  useEffect(() => {
    if (!pageId) return;
    const controller = new AbortController();
    apiFetch<{ items: ViewerRegion[] }>(`/pages/${pageId}/regions?workspace_id=${workspaceId}`,
      { signal: controller.signal })
      .then((body) => {
        if (!controller.signal.aborted) setState({
          regions: body.items, regionsLoading: false, regionsError: null,
        });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setState({
          regions: [], regionsLoading: false, regionsError: error as ApiError,
        });
      });
    return () => controller.abort();
  }, [pageId, workspaceId]);
  return children(state);
}
