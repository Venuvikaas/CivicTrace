import { describe, expect, test } from "vitest";
import {
  bboxToOverlay,
  displayLayoutForWidth,
  isValidBbox,
  normalizeRotationDeg,
} from "./coordinates";
import { isPdfBytes } from "./pdfjs";

describe("displayLayoutForWidth", () => {
  test("uniform scale preserves the backend aspect ratio", () => {
    const layout = displayLayoutForWidth({ width_pt: 612, height_pt: 792 }, 306);
    expect(layout.scale).toBeCloseTo(0.5);
    expect(layout.displayWidth).toBeCloseTo(306);
    expect(layout.displayHeight).toBeCloseTo(396);
    // Same factor on both axes: aspect ratio is unchanged.
    expect(layout.displayWidth / layout.displayHeight).toBeCloseTo(612 / 792);
  });
});

describe("normalizeRotationDeg", () => {
  test("resolves equivalent encodings to the same quarter turn", () => {
    expect(normalizeRotationDeg(0)).toBe(0);
    expect(normalizeRotationDeg(90)).toBe(90);
    expect(normalizeRotationDeg(180)).toBe(180);
    expect(normalizeRotationDeg(270)).toBe(270);
    expect(normalizeRotationDeg(-90)).toBe(270);
    expect(normalizeRotationDeg(450)).toBe(90);
    expect(normalizeRotationDeg(360)).toBe(0);
    expect(normalizeRotationDeg(Number.NaN)).toBe(0);
  });
});

describe("bboxToOverlay", () => {
  test("backend points map linearly to CSS pixels", () => {
    const box = bboxToOverlay([72, 72, 300, 120], 0.5);
    expect(box).toEqual({ left: 36, top: 36, width: 114, height: 24 });
  });

  test("degenerate boxes clamp to zero size, never negative", () => {
    expect(bboxToOverlay([10, 10, 10, 20], 2).width).toBe(0);
  });

  test("a 90° page keeps canonical bboxes in the swapped post-rotation frame", () => {
    // Backend stores post-rotation dims (792x612) for a rotated 612x792 page.
    const layout = displayLayoutForWidth({ width_pt: 792, height_pt: 612 }, 792);
    expect(layout.scale).toBeCloseTo(1);
    expect(layout.displayWidth).toBeCloseTo(792);
    expect(layout.displayHeight).toBeCloseTo(612);
    // The overlay is a pure uniform scale of the canonical (already rotated)
    // bbox — no extra rotation or axis flip is applied.
    expect(bboxToOverlay([72, 72, 300, 120], layout.scale)).toEqual({
      left: 72,
      top: 72,
      width: 228,
      height: 48,
    });
  });
});

describe("isValidBbox", () => {
  test("accepts well-ordered finite boxes only", () => {
    expect(isValidBbox([72, 72, 300, 120])).toBe(true);
    expect(isValidBbox([300, 72, 72, 120])).toBe(false);
    expect(isValidBbox([72, 72, 300, NaN])).toBe(false);
    expect(isValidBbox([72, 72, 300])).toBe(false);
    expect(isValidBbox("72,72,300,120")).toBe(false);
  });
});

describe("isPdfBytes", () => {
  test("detects the %PDF- magic", () => {
    const pdf = new TextEncoder().encode("%PDF-1.4 hello").buffer as ArrayBuffer;
    const png = new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d]).buffer as ArrayBuffer;
    expect(isPdfBytes(pdf)).toBe(true);
    expect(isPdfBytes(png)).toBe(false);
    expect(isPdfBytes(new ArrayBuffer(2))).toBe(false);
  });
});
