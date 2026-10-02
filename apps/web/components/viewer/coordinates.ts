/* Overlay coordinate transforms (T2).
 *
 * Canonical coordinates are PDF points with a top-left origin (ADR 007),
 * which is the same orientation PDF.js renders in: at viewport scale `s`,
 * one PDF point maps to `s` CSS pixels. Overlays therefore need a single
 * uniform linear scale — no axis flip, no per-axis factors. The displayed
 * canvas height derives from the backend page dimensions so the aspect
 * ratio is always preserved.
 */

export interface PageDimensions {
  width_pt: number;
  height_pt: number;
}

/** A PDF `/Rotate` value normalized to a quarter turn (canonical frame). */
export type QuarterTurn = 0 | 90 | 180 | 270;

/**
 * Normalize a stored page rotation into the canonical post-rotation frame
 * (ADR 007). PyMuPDF emits only 0/90/180/270, but negative or accumulated
 * encodings (e.g. -90, 450) must still resolve to the same quarter turn so
 * the rendered viewport and the overlay cannot disagree. Non-quarter values
 * snap to the nearest quarter turn (PDF.js only renders quarter turns).
 */
export function normalizeRotationDeg(deg: number): QuarterTurn {
  if (!Number.isFinite(deg)) return 0;
  const wrapped = ((deg % 360) + 360) % 360;
  return ((Math.round(wrapped / 90) * 90) % 360) as QuarterTurn;
}

export interface DisplayLayout {
  /** Uniform CSS-px-per-point scale applied on both axes. */
  scale: number;
  displayWidth: number;
  displayHeight: number;
}

export interface OverlayBox {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** Fit the page width into `displayWidthPx`, preserving aspect ratio. */
export function displayLayoutForWidth(
  page: PageDimensions,
  displayWidthPx: number,
): DisplayLayout {
  const width = Math.max(1, page.width_pt);
  const height = Math.max(1, page.height_pt);
  const scale = Math.max(0.01, displayWidthPx / width);
  return { scale, displayWidth: width * scale, displayHeight: height * scale };
}

/**
 * Map a backend bbox [x0, y0, x1, y1] to CSS-px overlay geometry.
 *
 * Backend bboxes are already in the page's post-rotation frame (ADR 007),
 * which is the same frame PDF.js renders when given that rotation. Mapping
 * is therefore a pure uniform scale on both axes — never a rotation or axis
 * flip. The uniform `scale` (CSS px per point) preserves the aspect ratio.
 */
export function bboxToOverlay(
  bbox: [number, number, number, number],
  scale: number,
): OverlayBox {
  const [x0, y0, x1, y1] = bbox;
  return {
    left: x0 * scale,
    top: y0 * scale,
    width: Math.max(0, (x1 - x0) * scale),
    height: Math.max(0, (y1 - y0) * scale),
  };
}

/** Guard for malformed boxes: finite numbers with x0 < x1 and y0 < y1. */
export function isValidBbox(bbox: unknown): bbox is [number, number, number, number] {
  if (!Array.isArray(bbox) || bbox.length !== 4) return false;
  const [x0, y0, x1, y1] = bbox;
  for (const v of [x0, y0, x1, y1]) {
    if (typeof v !== "number" || !Number.isFinite(v)) return false;
  }
  return x0 < x1 && y0 < y1;
}
