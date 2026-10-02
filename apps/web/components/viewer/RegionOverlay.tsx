"use client";

/* Region overlay (T2): backend bboxes drawn over the displayed page.
 * Coordinates come verbatim from the API (PDF points, top-left origin);
 * placement multiplies by the shared uniform scale. Only the regions
 * fetched for the current page are rendered. Selection is a button per
 * box (keyboard accessible); the selected box gets an obvious outline.
 */

import { bboxToOverlay, isValidBbox } from "./coordinates";
import type { ViewerRegion } from "./types";

interface RegionOverlayProps {
  regions: ViewerRegion[];
  scale: number;
  selectedId: string | null;
  onSelect: (region: ViewerRegion | null) => void;
}

export function RegionOverlay({
  regions,
  scale,
  selectedId,
  onSelect,
}: RegionOverlayProps): React.JSX.Element {
  return (
    <div
      data-testid="region-overlay"
      style={{ position: "absolute", inset: 0 }}
      onClick={() => onSelect(null)}
    >
      {regions.map((region) => {
        if (!isValidBbox(region.bbox)) return null;
        const box = bboxToOverlay(region.bbox, scale);
        const selected = region.id === selectedId;
        return (
          <button
            key={region.id}
            type="button"
            data-testid={`region-box-${region.id}`}
            data-selected={selected ? "true" : undefined}
            aria-pressed={selected}
            aria-label={`region ${region.id}${selected ? " (selected)" : ""}`}
            title={region.effective_text ?? region.normalized_text ?? region.id}
            onClick={(e) => {
              e.stopPropagation();
              onSelect(selected ? null : region);
            }}
            style={{
              position: "absolute",
              left: box.left,
              top: box.top,
              width: box.width,
              height: box.height,
              padding: 0,
              cursor: "pointer",
              background: selected ? "rgba(37, 99, 235, 0.28)" : "rgba(37, 99, 235, 0.10)",
              border: selected ? "2px solid #1d4ed8" : "1px solid rgba(29, 78, 216, 0.7)",
              boxSizing: "border-box",
            }}
          />
        );
      })}
    </div>
  );
}
