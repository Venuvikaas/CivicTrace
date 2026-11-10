"use client";

import { useEffect, useState } from "react";
import { isPdfBytes, loadPdfjs } from "./pdfjs";
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from "pdfjs-dist";

export interface PdfDocumentState {
  pdf: PDFDocumentProxy | null;
  numPages: number;
  loading: boolean;
  error: string | null;
}

type DocumentResult = Omit<PdfDocumentState, "numPages"> & { data: ArrayBuffer | null };

function initialResult(data: ArrayBuffer | null): DocumentResult {
  const valid = data !== null && isPdfBytes(data);
  return { data, pdf: null, loading: valid,
    error: data && !valid ? "The original file is not a PDF document." : null };
}

export function usePdfDocument(data: ArrayBuffer | null): PdfDocumentState {
  const [result, setResult] = useState(() => initialResult(data));
  // Guarded identity adjustment resets before commit, including A -> B -> A.
  // A previously destroyed PDF proxy must never reappear while a new load waits.
  if (result.data !== data) setResult(initialResult(data));

  useEffect(() => {
    if (!data || !isPdfBytes(data)) return;
    let cancelled = false;
    let task: PDFDocumentLoadingTask | null = null;
    async function open() {
      try {
        const lib = await loadPdfjs();
        if (cancelled) return;
        task = lib.getDocument({ data: data!.slice(0) });
        const pdf = await task.promise;
        if (!cancelled) setResult({ data, pdf, loading: false, error: null });
      } catch (error: unknown) {
        if (!cancelled) setResult({ data, pdf: null, loading: false,
          error: error instanceof Error ? error.message : "Failed to open the PDF document." });
      }
    }
    void open();
    return () => {
      cancelled = true;
      void task?.destroy().catch(() => {});
    };
  }, [data]);

  return { pdf: result.pdf, numPages: result.pdf?.numPages ?? 0,
    loading: result.loading, error: result.error };
}
