"use client";

/* Global AI-availability banner (T5).
 *
 * Driven ONLY by GET /ai/operations — never by hardcoded state. The
 * operations endpoint reports the backend registry (operation, modalities,
 * egress class, fallback, acceptance, model allowlist); it carries no
 * per-operation availability flag, so this banner reports exactly what the
 * API tells it:
 * - the request fails (network/401/403/404/422) -> AI unavailable + reason
 * - the registry is empty -> AI unavailable
 * - the registry loads -> no banner (operations are listed on the AI page)
 * Backend-reported degradation (failed proposals with failure_reasons such
 * as model_unavailable) is surfaced on the AI proposals page, which owns
 * case-scoped proposal state this shell cannot see.
 *
 * The banner never blocks or disables manual functionality; it is an
 * informational strip above the navigation.
 */

import { useEffect, useState } from "react";
import { ApiError, apiFetch } from "./api";
import { useWorkspace } from "./workspace-context";

interface OperationItem {
  operation: string;
  [key: string]: unknown;
}

export function AiAvailabilityBanner(): React.JSX.Element | null {
  const { workspaceId } = useWorkspace();
  return workspaceId ? <WorkspaceAiBanner key={workspaceId} workspaceId={workspaceId} /> : null;
}

function WorkspaceAiBanner({ workspaceId }: { workspaceId: string }) {
  const [unavailable, setUnavailable] = useState(false);
  const [reason, setReason] = useState("");

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ items: OperationItem[] }>(`/ai/operations?workspace_id=${workspaceId}`)
      .then((body) => {
        if (cancelled) return;
        if (!body.items || body.items.length === 0) {
          setUnavailable(true);
          setReason("the backend reported no AI operations");
        }
      })
      .catch((e) => {
        if (cancelled) return;
        const err = e as ApiError;
        setUnavailable(true);
        setReason(err.detail || `request failed (status ${err.status})`);
      });
    return () => {
      cancelled = true;
    };
  }, [workspaceId]);

  if (!workspaceId || !unavailable) return null;
  return (
    <p
      data-testid="ai-unavailable-banner"
      role="status"
      className="border-t border-stamp/25 bg-stamp/10 px-4 py-2 text-center font-mono text-[0.62rem] leading-5 tracking-[0.04em] text-stamp"
    >
      AI unavailable — manual workflow remains available
      {reason ? ` (${reason})` : ""}
    </p>
  );
}
