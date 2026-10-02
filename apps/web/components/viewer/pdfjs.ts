/* Lazy PDF.js loader (T2).
 *
 * The library is imported dynamically so server components and unit tests
 * never pull it in at module scope. The worker resolves to the bundled
 * `pdf.worker.min.mjs` asset; if the bundler cannot emit that URL we fall
 * back to PDF.js' built-in main-thread fake worker rather than failing.
 */

type PdfjsLib = typeof import("pdfjs-dist");

let cached: PdfjsLib | null = null;

export async function loadPdfjs(): Promise<PdfjsLib> {
  if (cached) return cached;
  const lib = (await import("pdfjs-dist")) as PdfjsLib;
  try {
    if (!lib.GlobalWorkerOptions.workerSrc) {
      lib.GlobalWorkerOptions.workerSrc = new URL(
        "pdfjs-dist/build/pdf.worker.min.mjs",
        import.meta.url,
      ).toString();
    }
  } catch {
    /* Bundler could not emit the worker URL: PDF.js falls back to its
     * main-thread fake worker. Parsing still works; it is just slower. */
  }
  cached = lib;
  return lib;
}

/** True when the bytes look like a PDF (magic `%PDF-`). */
export function isPdfBytes(data: ArrayBuffer): boolean {
  if (data.byteLength < 5) return false;
  const head = new Uint8Array(data.slice(0, 5));
  return (
    head[0] === 0x25 && // %
    head[1] === 0x50 && // P
    head[2] === 0x44 && // D
    head[3] === 0x46 && // F
    head[4] === 0x2d // -
  );
}
