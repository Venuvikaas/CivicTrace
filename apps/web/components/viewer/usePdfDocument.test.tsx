import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import type { PDFDocumentLoadingTask, PDFDocumentProxy } from "pdfjs-dist";
import { usePdfDocument } from "./usePdfDocument";

const runtime = vi.hoisted(() => ({ load: vi.fn() }));
vi.mock("./pdfjs", async (importOriginal) => {
  const actual = await importOriginal();
  return { ...(actual as typeof import("./pdfjs")), loadPdfjs: runtime.load };
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}
const bytes = () => new TextEncoder().encode("%PDF-1.7 synthetic").buffer;
const document = (numPages: number) => ({ numPages }) as PDFDocumentProxy;

beforeEach(() => runtime.load.mockReset());
afterEach(() => vi.restoreAllMocks());

test("invalid or absent bytes never load the PDF runtime and cannot remain busy", () => {
  const { result, rerender } = renderHook(({ data }) => usePdfDocument(data), {
    initialProps: { data: null as ArrayBuffer | null },
  });
  expect(result.current).toEqual({ pdf: null, numPages: 0, loading: false, error: null });
  rerender({ data: new ArrayBuffer(10) });
  expect(result.current.loading).toBe(false);
  expect(result.current.error).toContain("not a PDF");
  expect(runtime.load).not.toHaveBeenCalled();
});

test("a lazy import resolving after unmount cannot create an orphan PDF task", async () => {
  const library = deferred<{ getDocument: ReturnType<typeof vi.fn> }>();
  const getDocument = vi.fn();
  runtime.load.mockReturnValue(library.promise);
  const { unmount } = renderHook(() => usePdfDocument(bytes()));
  unmount();
  await act(async () => library.resolve({ getDocument }));
  expect(getDocument).not.toHaveBeenCalled();
});

test("switching A to B to A never resurfaces a destroyed proxy or a late B result", async () => {
  const tasks = [deferred<PDFDocumentProxy>(), deferred<PDFDocumentProxy>(), deferred<PDFDocumentProxy>()];
  const destroy = tasks.map(() => vi.fn().mockResolvedValue(undefined));
  const getDocument = vi.fn();
  tasks.forEach((task, i) => getDocument.mockReturnValueOnce({
    promise: task.promise, destroy: destroy[i],
  } as unknown as PDFDocumentLoadingTask));
  runtime.load.mockResolvedValue({ getDocument });
  const a = bytes(), b = bytes();
  const { result, rerender, unmount } = renderHook(({ data }) => usePdfDocument(data), {
    initialProps: { data: a },
  });
  await act(async () => {});
  const first = document(2);
  await act(async () => tasks[0].resolve(first));
  expect(result.current.pdf).toBe(first);
  rerender({ data: b });
  await act(async () => {});
  expect(destroy[0]).toHaveBeenCalledTimes(1);
  expect(result.current.pdf).toBeNull();
  expect(result.current.loading).toBe(true);
  rerender({ data: a });
  await act(async () => {});
  expect(destroy[1]).toHaveBeenCalledTimes(1);
  expect(result.current.pdf).toBeNull();
  await act(async () => tasks[1].resolve(document(99)));
  expect(result.current.pdf).toBeNull();
  const replacement = document(3);
  await act(async () => tasks[2].resolve(replacement));
  expect(result.current.pdf).toBe(replacement);
  unmount();
  expect(destroy[2]).toHaveBeenCalledTimes(1);
});

test("removing bytes cancels a pending document and immediately clears loading", async () => {
  const pending = deferred<PDFDocumentProxy>();
  const destroy = vi.fn().mockResolvedValue(undefined);
  const getDocument = vi.fn().mockReturnValue({ promise: pending.promise, destroy });
  runtime.load.mockResolvedValue({ getDocument });
  const { result, rerender } = renderHook(({ data }) => usePdfDocument(data), {
    initialProps: { data: bytes() as ArrayBuffer | null },
  });
  await act(async () => {});
  expect(result.current.loading).toBe(true);
  rerender({ data: null });
  expect(result.current).toEqual({ pdf: null, numPages: 0, loading: false, error: null });
  expect(destroy).toHaveBeenCalledTimes(1);
  await act(async () => pending.resolve(document(99)));
  expect(result.current.pdf).toBeNull();
});
