"use client";

/* Shared loading/error UX (T1 foundation).
 *
 * 403 renders an explicit access-denied state (never an empty list or a
 * bare status code). Authorization failures are never retried silently
 * and never converted into empty data.
 */

import { Button } from "../components/ui/ledger";
import Link from "next/link";
import { ApiError, isForbidden, isUnauthorized } from "./api";

export function LoadingState({ message = "Loading…" }: { message?: string }): React.JSX.Element {
  return (
    <div
      data-testid="loading-state"
      role="status"
      aria-live="polite"
      className="rounded-sm border border-rule bg-paper/60 p-6 shadow-ledger"
    >
      <div className="flex items-center gap-3">
        <span aria-hidden="true" className="h-2.5 w-2.5 animate-pulse rounded-full bg-accent" />
        <p className="font-mono text-[0.68rem] uppercase tracking-[0.16em] text-ink-soft">{message}</p>
      </div>
      <div aria-hidden="true" className="mt-5 space-y-2">
        <div className="h-2 w-2/3 animate-pulse rounded bg-rule/70" />
        <div className="h-2 w-1/2 animate-pulse rounded bg-rule/50" />
      </div>
    </div>
  );
}

export function AccessDenied({ error }: { error?: ApiError | null }): React.JSX.Element {
  return (
    <section
      data-testid="access-denied"
      aria-label="Access denied"
      className="rounded-sm border border-danger/30 bg-danger/5 p-6 shadow-ledger sm:p-8"
    >
      <p className="ledger-kicker text-danger">403 / Access denied</p>
      <h2 className="mt-2 font-display text-3xl text-ink">Access denied</h2>
      <p className="mt-3 max-w-xl text-sm leading-6 text-ink-soft">
        {error?.detail && error.detail !== "Access denied: the current principal lacks access."
          ? error.detail
          : "The current principal lacks access to this workspace or case."}
      </p>
      {error?.correlationId ? (
        <p className="mt-4 font-mono text-[0.65rem] uppercase tracking-[0.12em] text-ink-soft">
          Reference: <code className="text-ink">{error.correlationId}</code>
        </p>
      ) : null}
    </section>
  );
}

export function UnauthorizedPrompt({ error }: { error?: ApiError | null }): React.JSX.Element {
  return (
    <section
      data-testid="unauthorized"
      aria-label="Sign in required"
      className="rounded-sm border border-accent/30 bg-accent/5 p-6 shadow-ledger sm:p-8"
    >
      <p className="ledger-kicker text-accent">401 / Sign in required</p>
      <h2 className="mt-2 font-display text-3xl text-ink">Sign in required</h2>
      <p className="mt-3 max-w-xl text-sm leading-6 text-ink-soft">
        {error?.detail ?? "Authentication is required."}
      </p>
      <Link href="/login" className="mt-4 inline-block text-sm font-semibold text-accent underline underline-offset-4">Sign in</Link>
    </section>
  );
}

export function ApiErrorView({
  error,
  onRetry,
}: {
  error: ApiError;
  onRetry?: () => void;
}): React.JSX.Element {
  if (isForbidden(error)) return <AccessDenied error={error} />;
  if (isUnauthorized(error)) return <UnauthorizedPrompt error={error} />;
  if (error.isNetworkError) {
    return (
      <section
        data-testid="network-error"
        aria-label="Network error"
        className="rounded-sm border border-stamp/30 bg-stamp/5 p-6 shadow-ledger sm:p-8"
      >
        <p className="ledger-kicker text-stamp">Connection / Network error</p>
        <h2 className="mt-2 font-display text-3xl text-ink">Network error</h2>
        <p className="mt-3 max-w-xl text-sm leading-6 text-ink-soft">{error.detail}</p>
        <p className="mt-3 text-sm text-ink-soft">
          Check that FastAPI is running and the API proxy URL is correct. From the repository
          root run <code>.venv-local\Scripts\python.exe scripts/local_dev.py doctor</code>.
        </p>
        {onRetry ? (
          <Button variant="secondary" onClick={onRetry} className="mt-5">
            Retry
          </Button>
        ) : null}
      </section>
    );
  }
  return (
    <section
      data-testid="api-error"
      aria-label="Request failed"
      className="rounded-sm border border-danger/30 bg-danger/5 p-6 shadow-ledger sm:p-8"
    >
      <p className="ledger-kicker text-danger">Request / Failed</p>
      <h2 className="mt-2 font-display text-3xl text-ink">Request failed</h2>
      <p className="mt-3 max-w-xl text-sm leading-6 text-ink-soft">
        {error.code ? `${error.code}: ` : ""}
        {error.detail}
      </p>
      {error.status >= 500 ? (
        <p data-testid="api-startup-help" className="mt-3 text-sm text-ink-soft">
          The API or its proxy is unavailable or unhealthy. Check the API terminal and run
          <code> .venv-local\Scripts\python.exe scripts/local_dev.py doctor</code> from the repository root.
          Health details: <Link prefetch={false} href="/api/v1/health/ready" className="underline">API readiness</Link>.
        </p>
      ) : null}
      {error.correlationId ? (
        <p className="mt-4 font-mono text-[0.65rem] uppercase tracking-[0.12em] text-ink-soft">
          Reference: <code className="text-ink">{error.correlationId}</code>
        </p>
      ) : null}
      {onRetry ? (
        <Button variant="secondary" onClick={onRetry} className="mt-5">
          Retry
        </Button>
      ) : null}
    </section>
  );
}
