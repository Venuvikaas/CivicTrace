/* Viewer data contracts (T2). Shapes mirror the backend routers
 * (routers_corpus.py sources/versions/original, routers_processing.py
 * pages/regions). No invented fields.
 */

export interface ViewerPage {
  id: string;
  page_index: number;
  label: string;
  width_pt: number;
  height_pt: number;
  rotation_deg: number;
  readability: string;
  run_id: string;
}

export interface ViewerRegion {
  id: string;
  /** Present on single-region reads; list items carry no page id. */
  page_id?: string;
  kind?: string;
  /** [x0, y0, x1, y1] in PDF points, top-left origin (ADR 007). */
  bbox: [number, number, number, number];
  reading_order?: number;
  raw_text?: string;
  normalized_text?: string;
  effective_text?: string;
  confidence?: number;
  needs_visual_verification?: boolean;
  run_id?: string;
}

export interface SourceSummary {
  id: string;
  source_type: string;
  access_basis: string;
  original_filename: string;
}

export interface SourceVersionSummary {
  id: string;
  version_no: number;
  status: string;
  processing_status: string;
}

/** Selection payload reserved for T3 evidence-linking consumers. */
export interface SelectedRegion {
  region: ViewerRegion;
  /** Zero-based index of the page the region was selected on. */
  pageIndex: number;
  /** Backend page record id. */
  pageId: string;
  /** Owning source version id. */
  versionId: string;
}
