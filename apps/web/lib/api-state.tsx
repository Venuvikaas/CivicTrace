"use client";

/* Shared loading/error UX (T1 foundation).
 *
 * 403 renders an explicit access-denied state (never an empty list or a
 * bare status code). Authorization failures are never retried silently
 * and never converted into empty data.
 */

import { ApiError, isForbidden, isUnauthorized } from "./api";

export function LoadingState({ message = "Loading…" }: { message?: string }): React.JSX.Element {
  return <p data-testid="loading-state">{message}</p>;
}

export function AccessDenied({ error }: { error?: ApiError | null }): React.JSX.Element {
  return (
    <section data-testid="access-denied" aria-label="Access denied">
      <h2>Access denied</h2>
      <p>
        {error?.detail && error.detail !== "Access denied: the current principal lacks access."
          ? error.detail
          : "The current principal lacks access to this workspace or case."}
      </p>
      {error?.correlationId ? (
        <p>
          Reference: <code>{error.correlationId}</code>
        </p>
      ) : null}
    </section>
  );
}

export function UnauthorizedPrompt({ error }: { error?: ApiError | null }): React.JSX.Element {
  return (
    <section data-testid="unauthorized" aria-label="Sign in required">
      <h2>Sign in required</h2>
      <p>{error?.detail ?? "Authentication is required."}</p>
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
      <section data-testid="network-error" aria-label="Network error">
        <h2>Network error</h2>
        <p>{error.detail}</p>
        {onRetry ? <button onClick={onRetry}>Retry</button> : null}
      </section>
    );
  }
  return (
    <section data-testid="api-error" aria-label="Request failed">
      <h2>Request failed</h2>
      <p>
        {error.code ? `${error.code}: ` : ""}
        {error.detail}
      </p>
      {error.correlationId ? (
        <p>
          Reference: <code>{error.correlationId}</code>
        </p>
      ) : null}
      {onRetry ? <button onClick={onRetry}>Retry</button> : null}
    </section>
  );
}
