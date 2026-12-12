"use client";

/* PDF rendering (T2): one backend page record painted onto a canvas.
 *
 * Coordinates (ADR 007): canonical bboxes are PDF points with a top-left
 * origin in the page's *post-rotation* frame, and the backend stores the
 * page's post-rotation dimensions in width_pt/height_pt. We therefore let
 * PDF.js build the viewport at the page's stored `/Rotate` (rotationDeg);
 * the returned viewport is expressed in exactly that canonical frame, so
 * the overlay stays a pure uniform scale and needs no extra transform.
 * The canvas backing store is sized from the viewport PDF.js actually
 * renders — not independently from the display box — so the painted bitmap
 * and the overlay can never disagree about the rendered geometry. The CSS
 * box stays at the backend-derived display size (fit-width).
 *
 * Rotation is normalized to a quarter turn (0/90/180/270). PyMuPDF only
 * ever emits those values; normalizing keeps negative/non-normalized
 * encodings (e.g. -90 -> 270) from silently mapping to the wrong geometry.
 *
 * Render lifecycle (H1): the RenderTask returned by page.render() is
 * retained and cancelled on effect cleanup. A superseded page's render can
 * therefore never finish later and paint over the newer page on this shared
 * canvas. The expected RenderingCancelledException is swallowed rather than
 * surfaced as a user-visible render error.
 */

import { useEffect, useRef, useState } from "react";
import { loadPdfjs } from "./pdfjs";
import { normalizeRotationDeg } from "./coordinates";
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist";

interface PdfPageCanvasProps {
  pdf: PDFDocumentProxy;
  /** 1-based page number. */
  pageNumber: number;
  /** Uniform CSS-px-per-point scale (shared with the overlay). */
  scale: number;
  displayWidth: number;
  displayHeight: number;
  /** Backend-stored page `/Rotate` (canonical post-rotation frame, ADR 007). */
  rotationDeg?: number;
  onRendered?: (canvas: HTMLCanvasElement, pageNumber: number, scale: number) => void;
}

/** PDF.js rejects a cancelled render with this exception name. */
function isRenderCancelled(e: unknown): boolean {
  return (
    !!e && typeof e === "object" && (e as { name?: string }).name === "RenderingCancelledException"
  );
}

export function PdfPageCanvas({
  pdf,
  pageNumber,
  scale,
  displayWidth,
  displayHeight,
  rotationDeg = 0,
  onRendered,
}: PdfPageCanvasProps): React.JSX.Element {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const renderTaskRef = useRef<RenderTask | null>(null);
  const [rendering, setRendering] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    let page: PDFPageProxy | null = null;
    const canvas = canvasRef.current;
    if (!canvas) return;
    if (!canvas.getContext("2d")) {
      setRendering(false);
      setError("Canvas 2D is unavailable in this browser.");
      return;
    }
    setRendering(true);
    setError(null);
    const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;

    const releasePage = (): void => {
      page?.cleanup();
      page = null;
    };

    loadPdfjs()
      .then(() => pdf.getPage(pageNumber))
      .then((loaded) => {
        page = loaded;
        if (cancelled) {
          releasePage();
          return;
        }
        const viewport = loaded.getViewport({
          scale: scale * dpr,
          rotation: normalizeRotationDeg(rotationDeg),
        });
        // Single source of truth for the painted geometry: the viewport
        // PDF.js actually renders. On the canonical (post-rotation) dims
        // this equals displayWidth/displayHeight * dpr.
        canvas.width = Math.round(viewport.width);
        canvas.height = Math.round(viewport.height);
        const task = loaded.render({ canvas, viewport });
        renderTaskRef.current = task;
        return task.promise.then(
          () => {
            releasePage();
            if (!cancelled) onRendered?.(canvas, pageNumber, scale);
          },
          (e: unknown) => {
            releasePage();
            // Cancellation is expected when this render was superseded by a
            // newer page; it must not become a user-visible error.
            if (isRenderCancelled(e)) return;
            throw e;
          },
        );
      })
      .catch((e: unknown) => {
        if (!cancelled && !isRenderCancelled(e)) {
          setError(e instanceof Error ? e.message : "Failed to render the page.");
        }
      })
      .finally(() => {
        if (!cancelled) setRendering(false);
      });

    return () => {
      cancelled = true;
      // Cancel the in-flight render so a stale page cannot paint over the
      // newer page on the shared canvas.
      renderTaskRef.current?.cancel();
      renderTaskRef.current = null;
      releasePage();
    };
  }, [pdf, pageNumber, scale, displayWidth, displayHeight, rotationDeg, onRendered]);

  return (
    <div data-testid="pdf-page" style={{ position: "relative", width: displayWidth, height: displayHeight }}>
      <canvas
        ref={canvasRef}
        data-testid="pdf-canvas"
        style={{ width: displayWidth, height: displayHeight, display: "block" }}
      />
      {rendering ? <p data-testid="pdf-page-loading">Rendering page…</p> : null}
      {error ? (
        <p data-testid="pdf-page-error" role="alert">
          {error}
        </p>
      ) : null}
    </div>
  );
}
