"use client";

/* T5 AI proposal workspace (frontend vertical slice).
 *
 * AI is proposal-only: the reviewer requests a proposal, inspects it with
 * its backend-supplied provenance, and explicitly accepts or dismisses it.
 * Acceptance runs the existing backend accept command (which may create
 * domain records server-side); the client never mutates claim/evidence/
 * review state itself and never assumes success before the response.
 *
 * Real contracts used (apps/api/routers_ai.py — no invented endpoints):
 * - GET /ai/operations -> registry items (operation, modalities,
 *   egress_class, fallback, acceptance, model_allowlist, ...)
 * - GET /cases/{id}/ai/proposals -> proposal DTOs with provenance
 * - POST /cases/{id}/ai/propose {operation, payload?, model?}
 * - POST /ai/proposals/{id}/accept {reason (required), extra?}
 * - POST /ai/proposals/{id}/dismiss {reason?}
 * NOTE: the accept/dismiss routes live under /ai/proposals/{id}, not under
 * /cases/{id}/ai. The backend decides availability per request
 * (model_unavailable, invalid_input, ...); the UI renders exactly what the
 * API returns and never invents availability, provider, or model state.
 */

import { useCallback, useEffect, useRef, useState } from "react";import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

interface OperationItem {
  operation: string;
  modalities?: string[];
  max_evidence?: number;
  egress_class?: string;
  timeout_ms?: number;
  retries?: number;
  fallback?: string;
  eval_task?: string;
  acceptance?: string;
  model_allowlist?: string[];
  [key: string]: unknown;
}

interface ProposalDto {
  id: string;
  operation: string;
  model?: string | null;
  model_revision?: string | null;
  runtime?: string | null;
  schema_version?: string | null;
  prompt_version?: string | null;
  candidate_ids?: unknown;
  routes?: unknown;
  output?: unknown;
  uncertainty?: string | null;
  abstention_reason?: string | null;
  tokens?: number | null;
  cost_estimate?: unknown;
  latency_ms?: number | null;
  status: string;
  failure_reasons?: string[] | null;
  reviewer?: string | null;
  contract?: Record<string, unknown>;
}

function shortId(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id;
}

function renderScalar(value: unknown): string {
  if (value === null || value === undefined) return "not supplied";
  if (typeof value === "string") return value === "" ? "not supplied" : value;
  return String(value);
}

export default function AIPage() {
  const { workspaceId: ws, caseId } = useCase();
  const [operations, setOperations] = useState<OperationItem[]>([]);
  const [opsLoading, setOpsLoading] = useState(true);
  const [opsError, setOpsError] = useState<ApiError | null>(null);
  const [proposals, setProposals] = useState<ProposalDto[]>([]);
  const [proposalsLoading, setProposalsLoading] = useState(true);
  const [proposalsError, setProposalsError] = useState<ApiError | null>(null);

  // Proposal request form.
  const [operation, setOperation] = useState("");
  const [model, setModel] = useState("");
  const [payloadText, setPayloadText] = useState("{}");
  const [proposeMessage, setProposeMessage] = useState("");
  const [proposeError, setProposeError] = useState<ApiError | null>(null);
  const [proposing, setProposing] = useState(false);
  const proposingRef = useRef(false);
  const requestSeq = useRef(0);
  // Dedicated sequence + identity for the case-scoped proposal list (MED-3).
  // Shared requestSeq must not be reused here: a proposals refresh must
  // never invalidate an unrelated in-flight operations request.
  const proposalsSeq = useRef(0);
  const caseIdRef = useRef(caseId);

  const selectedOperation = operations.find((op) => op.operation === operation) ?? null;

  const refreshProposals = useCallback(async () => {
    // Tie the response to the case that initiated it (MED-3): a slow
    // response for a previous case is dropped, along with its loading and
    // error state, so it can never overwrite the current case.
    const myCase = caseId;
    const my = (proposalsSeq.current += 1);
    setProposalsLoading(true);
    setProposalsError(null);
    try {
      const body = await apiFetch<{ items: ProposalDto[] }>(
        `/cases/${caseId}/ai/proposals?workspace_id=${ws}`,
      );
      if (my !== proposalsSeq.current || myCase !== caseIdRef.current) return;
      setProposals(body.items);
    } catch (e) {
      if (my !== proposalsSeq.current || myCase !== caseIdRef.current) return;
      setProposalsError(e as ApiError);
    } finally {
      if (my === proposalsSeq.current && myCase === caseIdRef.current) setProposalsLoading(false);
    }
  }, [ws, caseId]);

  const refreshOperations = useCallback(async () => {
    const my = (requestSeq.current += 1);
    setOpsLoading(true);
    setOpsError(null);
    try {
      const body = await apiFetch<{ items: OperationItem[] }>(
        `/ai/operations?workspace_id=${ws}`,
      );
      if (my !== requestSeq.current) return;
      setOperations(body.items);
      setOperation((prev) =>
        prev && body.items.some((op) => op.operation === prev)
          ? prev
          : (body.items[0]?.operation ?? ""),
      );
    } catch (e) {
      if (my !== requestSeq.current) return;
      setOpsError(e as ApiError);
    } finally {
      if (my === requestSeq.current) setOpsLoading(false);
    }
  }, [ws]);

  useEffect(() => {
    // Publish the active case identity before loading, and clear the
    // previous case's list immediately so stale rows are never shown as
    // current while the new case loads.
    caseIdRef.current = caseId;
    setProposals([]);
    void refreshOperations();
    void refreshProposals();
  }, [refreshOperations, refreshProposals]);

  async function propose(): Promise<void> {
    if (!operation || proposingRef.current) return;
    // Validate BEFORE claiming the submit guard: a parse failure must never
    // brick the form (MED-1). Only a request that will actually be sent may
    // hold proposingRef.
    let payload: Record<string, unknown> = {};
    try {
      const parsed: unknown = JSON.parse(payloadText);
      if (parsed !== null && typeof parsed !== "object") {
        throw new Error("payload must be a JSON object");
      }
      payload = (parsed ?? {}) as Record<string, unknown>;
    } catch (e) {
      setProposeError(
        new ApiError({
          status: 0,
          code: "invalid_payload",
          detail: `payload is not valid JSON: ${e instanceof Error ? e.message : "parse error"}`,
          isNetworkError: false,
        }),
      );
      return;
    }
    proposingRef.current = true;
    setProposing(true);
    setProposeError(null);
    setProposeMessage("");
    try {
      const body = await apiFetch<ProposalDto>(
        `/cases/${caseId}/ai/propose?workspace_id=${ws}`,
        {
          method: "POST",
          body: {
            operation,
            payload,
            ...(model ? { model } : {}),
          },
        },
      );
      setProposeMessage(`proposal ${shortId(body.id)} recorded with status ${body.status}`);
      await refreshProposals();
    } catch (e) {
      setProposeError(e as ApiError);
    } finally {
      setProposing(false);
      proposingRef.current = false;
    }
  }

  return (
    <main>
      <h1>AI proposals</h1>
      <p data-testid="ai-invariant">AI proposes; deterministic software enforces; authorized humans decide.</p>

      <section aria-label="Operation availability">
        <h2>Operations</h2>
        {opsLoading ? <LoadingState message="Loading AI operations…" /> : null}
        {opsError ? <ApiErrorView error={opsError} /> : null}
        {!opsLoading && !opsError && operations.length === 0 ? (
          <p data-testid="ai-ops-empty">
            The backend reported no AI operations — AI unavailable, manual workflow remains available.
          </p>
        ) : null}
        <ul>
          {operations.map((op) => (
            <li key={op.operation} data-testid={`ai-operation-${op.operation}`}>
              <strong>{op.operation}</strong>
              {op.modalities ? ` · modalities: ${op.modalities.join(", ")}` : ""}
              {op.egress_class ? ` · egress: ${op.egress_class}` : ""}
              {typeof op.max_evidence === "number" ? ` · evidence budget: ${op.max_evidence}` : ""}
              {op.fallback ? ` · fallback: ${op.fallback}` : ""}
              {op.acceptance ? ` · acceptance: ${op.acceptance}` : ""}
              {op.model_allowlist ? ` · models: ${op.model_allowlist.join(", ")}` : ""}
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Request proposal">
        <h2>Request proposal</h2>
        <label>
          Operation{" "}
          <select
            aria-label="ai operation"
            value={operation}
            onChange={(e) => {
              setOperation(e.target.value);
              setModel("");
            }}
            data-testid="ai-operation-select"
          >
            {operations.map((op) => (
              <option key={op.operation} value={op.operation}>
                {op.operation}
              </option>
            ))}
          </select>
        </label>{" "}
        <label>
          Model{" "}
          <select
            aria-label="ai model"
            value={model}
            onChange={(e) => setModel(e.target.value)}
            data-testid="ai-model-select"
          >
            <option value="">backend default</option>
            {(selectedOperation?.model_allowlist ?? []).map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </label>
        <br />
        <label>
          Payload (JSON object){" "}
          <textarea
            aria-label="ai payload"
            value={payloadText}
            onChange={(e) => setPayloadText(e.target.value)}
            data-testid="ai-payload"
            rows={3}
          />
        </label>
        <br />
        <button onClick={() => void propose()} disabled={proposing || !operation} data-testid="ai-propose">
          Request proposal
        </button>
        {proposing ? <p data-testid="ai-proposing">Requesting proposal…</p> : null}
        {proposeMessage ? <p data-testid="ai-propose-message">{proposeMessage}</p> : null}
        {proposeError ? <ApiErrorView error={proposeError} /> : null}
      </section>

      <section aria-label="Proposals">
        <h2>Proposals</h2>
        <button onClick={() => void refreshProposals()} data-testid="ai-refresh">
          Refresh
        </button>
        {proposalsLoading ? <LoadingState message="Loading proposals…" /> : null}
        {proposalsError ? <ApiErrorView error={proposalsError} /> : null}
        {!proposalsLoading && !proposalsError && proposals.length === 0 ? (
          <p data-testid="ai-proposals-empty">No AI proposals in this case yet.</p>
        ) : null}
        <ul>
          {proposals.map((p) => (
            <ProposalRow key={p.id} proposal={p} ws={ws} caseId={caseId} onMutated={refreshProposals} />
          ))}
        </ul>
      </section>
    </main>
  );
}

function ProposalRow({
  proposal,
  ws,
  caseId,
  onMutated,
}: {
  proposal: ProposalDto;
  ws: string;
  caseId: string;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [reason, setReason] = useState("");
  const [extraText, setExtraText] = useState("{}");
  const [busy, setBusy] = useState(false);
  // Synchronous guard: React state updates do not flush between two clicks
  // in the same tick, so `busy` alone cannot stop a same-tick double submit.
  const busyRef = useRef(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const actionable = proposal.status === "proposed";

  async function act(kind: "accept" | "dismiss"): Promise<void> {
    if (busyRef.current) return;
    // Validate BEFORE claiming the submit guard: a parse failure must never
    // brick the row (MED-2). Only a request that will actually be sent may
    // hold busyRef.
    let extra: Record<string, unknown> = {};
    if (kind === "accept") {
      try {
        const parsed: unknown = JSON.parse(extraText);
        if (parsed !== null && typeof parsed !== "object") {
          throw new Error("extra must be a JSON object");
        }
        extra = (parsed ?? {}) as Record<string, unknown>;
      } catch (e) {
        setError(
          new ApiError({
            status: 0,
            code: "invalid_extra",
            detail: `extra is not valid JSON: ${e instanceof Error ? e.message : "parse error"}`,
            isNetworkError: false,
          }),
        );
        return;
      }
    }
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      // Real backend routes (routers_ai.py): accept/dismiss live under
      // /ai/proposals/{id}. A failure here must never look successful.
      const body = await apiFetch<{ status: string }>(
        `/ai/proposals/${proposal.id}/${kind}?workspace_id=${ws}&case_id=${caseId}`,
        {
          method: "POST",
          body: kind === "accept" ? { reason, extra } : { reason },
        },
      );
      setReason("");
      await onMutated();
      // Set after the authoritative refresh so the outcome survives it.
      setMessage(`${kind === "accept" ? "accepted" : "dismissed"} (status ${body.status})`);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
      busyRef.current = false;
    }
  }

  return (
    <li data-testid={`ai-proposal-${proposal.id}`} aria-label={`AI proposal ${proposal.id}`}>
      <p>
        <strong data-testid={`ai-proposal-status-${proposal.id}`}>{proposal.status}</strong> · operation:{" "}
        <span data-testid={`ai-proposal-operation-${proposal.id}`}>{proposal.operation}</span>
      </p>
      <dl data-testid={`ai-proposal-provenance-${proposal.id}`}>
        <dt>Model</dt>
        <dd>{renderScalar(proposal.model)}</dd>
        <dt>Model revision</dt>
        <dd>{renderScalar(proposal.model_revision)}</dd>
        <dt>Runtime</dt>
        <dd>{renderScalar(proposal.runtime)}</dd>
        <dt>Schema version</dt>
        <dd>{renderScalar(proposal.schema_version)}</dd>
        <dt>Prompt version</dt>
        <dd>{renderScalar(proposal.prompt_version)}</dd>
        <dt>Uncertainty</dt>
        <dd data-testid={`ai-proposal-uncertainty-${proposal.id}`}>
          {renderScalar(proposal.uncertainty)}
          {proposal.abstention_reason ? `, abstained: ${proposal.abstention_reason}` : ""}
        </dd>
        <dt>Reviewer</dt>
        <dd>{renderScalar(proposal.reviewer)}</dd>
        <dt>Tokens</dt>
        <dd>{proposal.tokens ?? "not supplied"}</dd>
        <dt>Latency</dt>
        <dd>{proposal.latency_ms ?? "not supplied"}</dd>
      </dl>
      {proposal.failure_reasons && proposal.failure_reasons.length > 0 ? (
        <p data-testid={`ai-proposal-failures-${proposal.id}`}>
          failed: {proposal.failure_reasons.join(", ")} — this proposal produced no usable output
        </p>
      ) : null}
      {proposal.output !== undefined && proposal.output !== null ? (
        <details>
          <summary>Output</summary>
          <pre data-testid={`ai-proposal-output-${proposal.id}`}>
            {JSON.stringify(proposal.output, null, 2)}
          </pre>
        </details>
      ) : null}
      {actionable ? (
        <div>
          <label>
            Review reason{" "}
            <input
              aria-label={`review reason for ${proposal.id}`}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              data-testid={`ai-reason-${proposal.id}`}
            />
          </label>{" "}
          <label>
            Extra (JSON object, accept only){" "}
            <input
              aria-label={`extra for ${proposal.id}`}
              value={extraText}
              onChange={(e) => setExtraText(e.target.value)}
              data-testid={`ai-extra-${proposal.id}`}
            />
          </label>{" "}
          <button onClick={() => void act("accept")} disabled={busy} data-testid={`ai-accept-${proposal.id}`}>
            Accept
          </button>{" "}
          <button onClick={() => void act("dismiss")} disabled={busy} data-testid={`ai-dismiss-${proposal.id}`}>
            Dismiss
          </button>
        </div>
      ) : null}
      {message ? <p data-testid={`ai-message-${proposal.id}`}>{message}</p> : null}
      {error ? <ApiErrorView error={error} /> : null}
    </li>
  );
}
