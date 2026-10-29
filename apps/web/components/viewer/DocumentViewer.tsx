"use client";

/* Composed document-review viewer (T2).
 *
 * Owns page state, region fetching, and selection state; PDF parsing and
 * painting live in usePdfDocument/PdfPageCanvas, coordinate math in
 * coordinates.ts. The selected region is surfaced through `onRegionSelect`
 * (and the metadata panel) for later T3 evidence-linking work — no
 * linking UI is built here.
 */

import { useCallback, useEffect, useState } from "react";
import { ApiError, apiFetch } from "../../lib/api";
import { ApiErrorView, LoadingState } from "../../lib/api-state";
import { PdfPageCanvas } from "./PdfPageCanvas";
import { RegionOverlay } from "./RegionOverlay";
import { displayLayoutForWidth } from "./coordinates";
import { usePdfDocument } from "./usePdfDocument";
import type { SelectedRegion, ViewerPage, ViewerRegion } from "./types";

interface DocumentViewerProps {
  versionId: string;
  workspaceId: string;
  onRegionSelect?: (selection: SelectedRegion | null) => void;
}

const FALLBACK_WIDTH_PX = 640;

export function DocumentViewer({
  versionId,
  workspaceId,
  onRegionSelect,
}: DocumentViewerProps): React.JSX.Element {
  const [pages, setPages] = useState<ViewerPage[]>([]);
  const [pagesLoading, setPagesLoading] = useState(true);
  const [pagesError, setPagesError] = useState<ApiError | null>(null);
  const [pdfData, setPdfData] = useState<ArrayBuffer | null>(null);
  const [pdfError, setPdfError] = useState<ApiError | null>(null);
  const [pageIndex, setPageIndex] = useState(0);
  const [regions, setRegions] = useState<ViewerRegion[]>([]);
  const [regionsLoading, setRegionsLoading] = useState(false);
  const [regionsError, setRegionsError] = useState<ApiError | null>(null);
  const [selected, setSelected] = useState<SelectedRegion | null>(null);
  const [zoom, setZoom] = useState(1);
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
    setPages([]);
    setPagesError(null);
    setPdfData(null);
    setPdfError(null);
    setPageIndex(0);
    setRegions([]);
    setRegionsError(null);
    setSelected(null);
    onRegionSelect?.(null);
    setPagesLoading(true);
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

  // Regions belong to the current page only; cleared on every page change.
  useEffect(() => {
    let cancelled = false;
    setRegions([]);
    setRegionsError(null);
    if (!page) return;
    setRegionsLoading(true);
    apiFetch<{ items: ViewerRegion[] }>(`/pages/${page.id}/regions?workspace_id=${workspaceId}`)
      .then((body) => {
        if (!cancelled) setRegions(body.items);
      })
      .catch((e) => {
        if (!cancelled) setRegionsError(e as ApiError);
      })
      .finally(() => {
        if (!cancelled) setRegionsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [page, workspaceId]);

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
          <dl>
            <dt>Region</dt>
            <dd data-testid="selected-region-id">{selected.region.id}</dd>
            <dt>Kind</dt>
            <dd>{selected.region.kind ?? "—"}</dd>
            <dt>Bounding box (pt)</dt>
            <dd>[{selected.region.bbox.join(", ")}]</dd>
            <dt>Confidence</dt>
            <dd>{selected.region.confidence ?? "—"}</dd>
            <dt>Text</dt>
            <dd>{selected.region.effective_text || selected.region.normalized_text || "—"}</dd>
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
  );
}
