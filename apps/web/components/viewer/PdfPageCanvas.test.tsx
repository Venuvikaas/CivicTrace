import { act, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, test, vi } from "vitest";
import { PdfPageCanvas } from "./PdfPageCanvas";

vi.mock("./pdfjs", () => ({
  loadPdfjs: vi.fn(async () => ({})),
  isPdfBytes: () => true,
}));

/** Mirrors PDF.js: viewBox is the unrotated 612x792 box; quarter turns swap. */
function viewportFor({ scale, rotation }: { scale: number; rotation?: number }): {
  width: number;
  height: number;
} {
  const rot = (((rotation ?? 0) % 360) + 360) % 360;
  const swap = rot === 90 || rot === 270;
  return { width: (swap ? 792 : 612) * scale, height: (swap ? 612 : 792) * scale };
}

function fakePdf() {
  return {
    getPage: vi.fn(async (n: number) => ({
      pageNumber: n,
      getViewport: viewportFor,
      render: vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() })),
      cleanup: vi.fn(),
    })),
  };
}

function stub2dContext(): () => void {
  const ctx = { save: () => {}, restore: () => {} };
  const spy = vi
    .spyOn(window.HTMLCanvasElement.prototype, "getContext")
    .mockImplementation((() => ctx) as never);
  return () => spy.mockRestore();
}

interface Deferred {
  promise: Promise<void>;
  resolve: () => void;
  reject: (e: unknown) => void;
}

function makeDeferred(): Deferred {
  let resolve!: () => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<void>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

interface RenderCall {
  page: number;
  canvas: HTMLCanvasElement;
  cancel: ReturnType<typeof vi.fn>;
  resolve: () => void;
  reject: (e: unknown) => void;
}

/** A PDF whose page.render() calls are pending until the test settles them. */
function interleavedPdf(): { pdf: { getPage: ReturnType<typeof vi.fn> }; calls: RenderCall[] } {
  const calls: RenderCall[] = [];
  const pdf = {
    getPage: vi.fn(async (n: number) => ({
      pageNumber: n,
      getViewport: viewportFor,
      render: vi.fn(({ canvas }: { canvas: HTMLCanvasElement }) => {
        const deferred = makeDeferred();
        let cancelled = false;
        // Cancelling marks the task; like PDF.js, the paint must not happen
        // once the render has been superseded.
        const cancel = vi.fn(() => {
          cancelled = true;
        });
        void deferred.promise
          .then(() => {
            if (!cancelled) canvas.dataset.painted = String(n);
          })
          .catch(() => {});
        calls.push({
          page: n,
          canvas,
          cancel,
          resolve: deferred.resolve,
          reject: deferred.reject,
        });
        return { promise: deferred.promise, cancel };
      }),
      cleanup: vi.fn(),
    })),
  };
  return { pdf, calls };
}

describe("PdfPageCanvas", () => {
  test("surfaces an error when canvas 2D is unavailable", async () => {
    render(
      <PdfPageCanvas
        pdf={fakePdf() as never}
        pageNumber={1}
        scale={0.5}
        displayWidth={306}
        displayHeight={396}
      />,
    );
    expect(await screen.findByTestId("pdf-page-error")).toBeDefined();
  });

  test("sizes the canvas to the display box", async () => {
    const restore = stub2dContext();
    try {
      render(
        <PdfPageCanvas
          pdf={fakePdf() as never}
          pageNumber={2}
          scale={0.5}
          displayWidth={306}
          displayHeight={396}
        />,
      );
      const canvas = (await screen.findByTestId("pdf-canvas")) as HTMLCanvasElement;
      expect(canvas.width).toBe(306);
      expect(canvas.height).toBe(396);
      expect(canvas.style.width).toBe("306px");
    } finally {
      restore();
    }
  });

  test("cancels a superseded render so a stale page cannot paint over the newer one", async () => {
    const restore = stub2dContext();
    try {
      const { pdf, calls } = interleavedPdf();
      const props = {
        pdf: pdf as never,
        scale: 0.5,
        displayWidth: 306,
        displayHeight: 396,
      };
      const { rerender } = render(<PdfPageCanvas {...props} pageNumber={1} />);

      // A starts and stays pending.
      await waitFor(() => expect(calls).toHaveLength(1));

      // B starts; A must have been cancelled because it is superseded.
      rerender(<PdfPageCanvas {...props} pageNumber={2} />);
      await waitFor(() => expect(calls).toHaveLength(2));
      expect(calls[0].cancel).toHaveBeenCalledTimes(1);

      // B completes first and owns the shared canvas.
      await act(async () => {
        calls[1].resolve();
        await Promise.resolve();
      });
      expect(calls[0].canvas.dataset.painted).toBe("2");

      // A then settles late with the expected cancellation rejection. It must
      // neither repaint the canvas nor surface a user-visible error.
      await act(async () => {
        calls[0].reject(
          Object.assign(new Error("Rendering cancelled"), { name: "RenderingCancelledException" }),
        );
        await Promise.resolve();
      });
      expect(calls[0].canvas.dataset.painted).toBe("2");
      expect(screen.queryByTestId("pdf-page-error")).toBeNull();
    } finally {
      restore();
    }
  });

  test("renders a 90° page with swapped viewport dimensions", async () => {
    const restore = stub2dContext();
    try {
      const getViewport = vi.fn(viewportFor);
      const renderFn = vi.fn(() => ({ promise: Promise.resolve(), cancel: vi.fn() }));
      const pdf = {
        getPage: vi.fn(async (n: number) => ({
          pageNumber: n,
          getViewport,
          render: renderFn,
          cleanup: vi.fn(),
        })),
      };
      const { rerender } = render(
        <PdfPageCanvas
          pdf={pdf as never}
          pageNumber={1}
          scale={0.5}
          displayWidth={306}
          displayHeight={396}
          rotationDeg={0}
        />,
      );
      const canvas = (await screen.findByTestId("pdf-canvas")) as HTMLCanvasElement;
      await waitFor(() => expect(getViewport).toHaveBeenLastCalledWith(expect.objectContaining({ rotation: 0 })));
      expect([canvas.width, canvas.height]).toEqual([306, 396]);

      // Canonical 90° page: backend dims are swapped (792x612 pt), so PDF.js
      // must return — and paint — the swapped viewport.
      rerender(
        <PdfPageCanvas
          pdf={pdf as never}
          pageNumber={2}
          scale={0.5}
          displayWidth={396}
          displayHeight={306}
          rotationDeg={90}
        />,
      );
      await waitFor(() => expect(getViewport).toHaveBeenLastCalledWith(expect.objectContaining({ rotation: 90 })));
      expect([canvas.width, canvas.height]).toEqual([396, 306]);
    } finally {
      restore();
    }
  });
});
