"use client";

/* Page-state separation (T2): document loading vs. page rendering.
 * Resets whenever the source bytes change (i.e. on source-version change).
 */

import { useEffect, useRef, useState } from "react";
import { isPdfBytes, loadPdfjs } from "./pdfjs";
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from "pdfjs-dist";

export interface PdfDocumentState {
  pdf: PDFDocumentProxy | null;
  numPages: number;
  loading: boolean;
  error: string | null;
}

export function usePdfDocument(data: ArrayBuffer | null): PdfDocumentState {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const liveRef = useRef<PDFDocumentLoadingTask | null>(null);

  useEffect(() => {
    let cancelled = false;
    liveRef.current?.destroy().catch(() => {});
    liveRef.current = null;
    setPdf(null);
    setError(null);
    if (!data) return;
    if (!isPdfBytes(data)) {
      setError("The original file is not a PDF document.");
      return;
    }
    setLoading(true);
    loadPdfjs()
      .then((lib) => {
        const task = lib.getDocument({ data: data.slice(0) });
        liveRef.current = task;
        return task.promise;
      })
      .then((doc) => {
        if (cancelled) return;
        setPdf(doc);
      })
      .catch((e: unknown) => {
        if (!cancelled) setError(e instanceof Error ? e.message : "Failed to open the PDF document.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [data]);

  useEffect(() => {
    return () => {
      liveRef.current?.destroy().catch(() => {});
      liveRef.current = null;
    };
  }, []);

  return { pdf, numPages: pdf?.numPages ?? 0, loading, error };
}
