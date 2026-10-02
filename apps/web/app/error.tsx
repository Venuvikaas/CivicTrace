"use client";

export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}): React.JSX.Element {
  return (
    <html lang="en">
      <body>
        <main data-testid="global-error" aria-label="Application error">
          <h1>Something went wrong</h1>
          <p>{error.message || "The application hit an unexpected error."}</p>
          <button onClick={reset}>Try again</button>
        </main>
      </body>
    </html>
  );
}
