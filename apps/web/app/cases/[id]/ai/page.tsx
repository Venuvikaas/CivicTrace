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

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Badge,
  Button,
  FIELD_CONTROL_CLASS,
  Field,
  LedgerPanel,
  PageHeader,
  PanelHeader,
  type BadgeTone,
} from "../../../../components/ui/ledger";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

const PROPOSAL_STATUS_TONES: Record<string, BadgeTone> = {
  proposed: "accent",
  accepted: "success",
  rejected: "neutral",
  failed: "danger",
};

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
  const { workspaceId, caseId } = useCase();
  return <AIWorkspace key={`${workspaceId}:${caseId}`} ws={workspaceId} caseId={caseId} />;
}

function AIWorkspace({ ws, caseId }: { ws: string; caseId: string }) {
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

  const loadProposals = useCallback(() => {
    const myCase = caseId;
    const my = ++proposalsSeq.current;
    return apiFetch<{ items: ProposalDto[] }>(
      `/cases/${caseId}/ai/proposals?workspace_id=${ws}`,
    ).then((body) => {
      if (my !== proposalsSeq.current || myCase !== caseIdRef.current) return;
      setProposals(body.items);
    }).catch((e) => {
      if (my !== proposalsSeq.current || myCase !== caseIdRef.current) return;
      setProposalsError(e as ApiError);
    }).finally(() => {
      if (my === proposalsSeq.current && myCase === caseIdRef.current) setProposalsLoading(false);
    });
  }, [ws, caseId]);

  // Event refreshes reset their loading/error state; initial mounting already
  // starts empty/loading and only subscribes to the asynchronous response.
  const refreshProposals = useCallback(() => {
    setProposalsLoading(true);
    setProposalsError(null);
    return loadProposals();
  }, [loadProposals]);

  const loadOperations = useCallback(() => {
    const my = ++requestSeq.current;
    return apiFetch<{ items: OperationItem[] }>(`/ai/operations?workspace_id=${ws}`)
      .then((body) => {
        if (my !== requestSeq.current) return;
        setOperations(body.items);
        setOperation((prev) => prev && body.items.some((op) => op.operation === prev)
          ? prev : (body.items[0]?.operation ?? ""));
      }).catch((e) => {
        if (my === requestSeq.current) setOpsError(e as ApiError);
      }).finally(() => {
        if (my === requestSeq.current) setOpsLoading(false);
      });
  }, [ws]);

  useEffect(() => {
    void loadOperations();
    void loadProposals();
    return () => {
      requestSeq.current += 1;
      proposalsSeq.current += 1;
    };
  }, [loadOperations, loadProposals]);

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
    <div className="space-y-8">
      <PageHeader
        eyebrow="Case workspace / AI"
        title="AI proposals"
        description="Request a scoped proposal, inspect the backend-supplied provenance, and decide whether it enters the review record."
        actions={<Badge tone="accent">Proposal only</Badge>}
      />

      <p
        data-testid="ai-invariant"
        className="border-y border-rule/70 py-3 text-sm leading-6 text-ink-soft"
      >
        AI proposes; deterministic software enforces; authorized humans decide. A proposal is never
        authoritative until the backend accept command succeeds.
      </p>

      <LedgerPanel aria-label="Operation availability">
        <PanelHeader
          eyebrow="01 / Registry"
          title="Operation registry"
          description="Availability and metadata come directly from the backend operation registry. No provider or model state is inferred."
          actions={
            <Badge tone="neutral">
              {opsLoading ? "loading" : `${operations.length} operation(s)`}
            </Badge>
          }
        />
        <div className="p-5 sm:p-6">
          {opsLoading ? <LoadingState message="Loading AI operations…" /> : null}
          {opsError ? <ApiErrorView error={opsError} /> : null}
          {!opsLoading && !opsError && operations.length === 0 ? (
            <p
              data-testid="ai-ops-empty"
              className="border border-dashed border-rule px-5 py-8 text-center text-sm leading-6 text-ink-soft"
            >
              The backend reported no AI operations — AI unavailable, manual workflow remains
              available.
            </p>
          ) : null}
          {operations.length > 0 ? (
            <ul className="grid gap-3 md:grid-cols-2">
              {operations.map((op) => (
                <li
                  key={op.operation}
                  data-testid={`ai-operation-${op.operation}`}
                  className="border border-rule bg-paper/55 p-4 shadow-ledger"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <p className="break-all font-mono text-[0.68rem] font-semibold tracking-[0.04em] text-ink">
                      {op.operation}
                    </p>
                    {op.egress_class ? <Badge tone="neutral">{op.egress_class} egress</Badge> : null}
                  </div>
                  <p className="mt-3 font-mono text-[0.58rem] leading-5 text-ink-soft">
                    {op.modalities ? `modalities: ${op.modalities.join(", ")}` : ""}
                    {op.egress_class ? ` · egress: ${op.egress_class}` : ""}
                    {typeof op.max_evidence === "number"
                      ? ` · evidence budget: ${op.max_evidence}`
                      : ""}
                    {op.fallback ? ` · fallback: ${op.fallback}` : ""}
                    {op.acceptance ? ` · acceptance: ${op.acceptance}` : ""}
                    {op.model_allowlist ? ` · models: ${op.model_allowlist.join(", ")}` : ""}
                  </p>
                </li>
              ))}
            </ul>
          ) : null}
        </div>
      </LedgerPanel>

      <LedgerPanel aria-label="Request proposal">
        <PanelHeader
          eyebrow="02 / Request"
          title="Request proposal"
          description="Only registered operations can be requested. The backend validates the payload and returns its own status."
        />
        <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-[minmax(0,1.1fr)_minmax(17rem,0.9fr)]">
          <div className="grid gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Operation" htmlFor="ai-operation-select-input">
                <select
                  id="ai-operation-select-input"
                  aria-label="ai operation"
                  value={operation}
                  onChange={(e) => {
                    setOperation(e.target.value);
                    setModel("");
                  }}
                  data-testid="ai-operation-select"
                  className={FIELD_CONTROL_CLASS}
                >
                  {operations.map((op) => (
                    <option key={op.operation} value={op.operation}>
                      {op.operation}
                    </option>
                  ))}
                </select>
              </Field>
              <Field label="Model" htmlFor="ai-model-select-input">
                <select
                  id="ai-model-select-input"
                  aria-label="ai model"
                  value={model}
                  onChange={(e) => setModel(e.target.value)}
                  data-testid="ai-model-select"
                  className={FIELD_CONTROL_CLASS}
                >
                  <option value="">backend default</option>
                  {(selectedOperation?.model_allowlist ?? []).map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </Field>
            </div>
            <Field
              label="Payload (JSON object)"
              htmlFor="ai-payload-input"
              hint="The payload is sent unchanged after JSON validation."
            >
              <textarea
                id="ai-payload-input"
                aria-label="ai payload"
                value={payloadText}
                onChange={(e) => setPayloadText(e.target.value)}
                data-testid="ai-payload"
                rows={5}
                className={FIELD_CONTROL_CLASS}
              />
            </Field>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                onClick={() => void propose()}
                disabled={proposing || !operation}
                data-testid="ai-propose"
              >
                Request proposal
              </Button>
              {proposing ? (
                <p
                  data-testid="ai-proposing"
                  className="font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft"
                >
                  Requesting proposal…
                </p>
              ) : null}
            </div>
            {proposeMessage ? (
              <p
                data-testid="ai-propose-message"
                className="border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
              >
                {proposeMessage}
              </p>
            ) : null}
            {proposeError ? <ApiErrorView error={proposeError} /> : null}
          </div>

          <aside className="border-t border-rule/70 pt-5 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <p className="ledger-kicker">Selected operation</p>
            {selectedOperation ? (
              <div className="mt-3">
                <p className="break-all font-display text-xl leading-7 text-ink">
                  {selectedOperation.operation}
                </p>
                <dl className="mt-3 space-y-2 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
                  {selectedOperation.egress_class ? (
                    <div className="flex justify-between gap-3">
                      <dt>Egress</dt>
                      <dd className="text-right normal-case tracking-normal text-ink">
                        {selectedOperation.egress_class}
                      </dd>
                    </div>
                  ) : null}
                  {selectedOperation.fallback ? (
                    <div className="flex justify-between gap-3">
                      <dt>Fallback</dt>
                      <dd className="text-right normal-case tracking-normal text-ink">
                        {selectedOperation.fallback}
                      </dd>
                    </div>
                  ) : null}
                  {selectedOperation.eval_task ? (
                    <div className="flex justify-between gap-3">
                      <dt>Evaluation</dt>
                      <dd className="text-right normal-case tracking-normal text-ink">
                        {selectedOperation.eval_task}
                      </dd>
                    </div>
                  ) : null}
                  {selectedOperation.model_allowlist ? (
                    <div className="flex justify-between gap-3">
                      <dt>Models</dt>
                      <dd className="text-right normal-case tracking-normal text-ink">
                        {selectedOperation.model_allowlist.join(", ")}
                      </dd>
                    </div>
                  ) : null}
                </dl>
              </div>
            ) : (
              <p className="mt-3 text-sm leading-6 text-ink-soft">
                Select an operation to inspect its registered metadata.
              </p>
            )}
            <p className="mt-5 border-l-2 border-stamp/50 pl-3 text-xs leading-5 text-ink-soft">
              If AI is unavailable, the manual evidence and review workflows remain available.
            </p>
          </aside>
        </div>
      </LedgerPanel>

      <LedgerPanel aria-label="Proposals">
        <PanelHeader
          eyebrow="03 / Proposals"
          title="Case proposals"
          description="Proposal provenance, uncertainty, and failure reasons are displayed exactly as returned."
          actions={
            <Button
              variant="secondary"
              onClick={() => void refreshProposals()}
              data-testid="ai-refresh"
            >
              Refresh
            </Button>
          }
        />
        <div className="p-5 sm:p-6">
          {proposalsLoading ? <LoadingState message="Loading proposals…" /> : null}
          {proposalsError ? <ApiErrorView error={proposalsError} /> : null}
          {!proposalsLoading && !proposalsError && proposals.length === 0 ? (
            <p
              data-testid="ai-proposals-empty"
              className="border border-dashed border-rule px-5 py-10 text-center text-sm leading-6 text-ink-soft"
            >
              No AI proposals in this case yet.
            </p>
          ) : null}
          {proposals.length > 0 ? (
            <ul className="grid gap-4">
              {proposals.map((p) => (
                <ProposalRow
                  key={p.id}
                  proposal={p}
                  ws={ws}
                  caseId={caseId}
                  onMutated={refreshProposals}
                />
              ))}
            </ul>
          ) : null}
        </div>
      </LedgerPanel>
    </div>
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
    <li
      data-testid={`ai-proposal-${proposal.id}`}
      aria-label={`AI proposal ${proposal.id}`}
      className="border border-rule bg-paper/55 shadow-ledger"
    >
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-rule/70 px-4 py-4 sm:px-5">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge
              data-testid={`ai-proposal-status-${proposal.id}`}
              tone={PROPOSAL_STATUS_TONES[proposal.status] ?? "neutral"}
            >
              {proposal.status}
            </Badge>
            {proposal.uncertainty ? (
              <Badge tone={proposal.uncertainty === "low" ? "success" : "warning"}>
                uncertainty: {proposal.uncertainty}
              </Badge>
            ) : null}
          </div>
          <p className="mt-2 break-all font-display text-xl leading-7 text-ink">
            <span data-testid={`ai-proposal-operation-${proposal.id}`}>
              {proposal.operation}
            </span>
          </p>
          <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
            proposal {shortId(proposal.id)}
          </p>
        </div>
        <Badge tone="neutral">AI proposal</Badge>
      </div>

      <div className="grid gap-5 p-4 sm:p-5 lg:grid-cols-[minmax(0,1.1fr)_minmax(16rem,0.9fr)]">
        <div className="min-w-0">
          <p className="ledger-kicker">Provenance</p>
          <dl
            data-testid={`ai-proposal-provenance-${proposal.id}`}
            className="mt-3 grid gap-x-4 gap-y-3 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft sm:grid-cols-2"
          >
            <div>
              <dt>Model</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(proposal.model)}
              </dd>
            </div>
            <div>
              <dt>Model revision</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(proposal.model_revision)}
              </dd>
            </div>
            <div>
              <dt>Runtime</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(proposal.runtime)}
              </dd>
            </div>
            <div>
              <dt>Schema version</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(proposal.schema_version)}
              </dd>
            </div>
            <div>
              <dt>Prompt version</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(proposal.prompt_version)}
              </dd>
            </div>
            <div>
              <dt>Reviewer</dt>
              <dd className="mt-1 normal-case tracking-normal text-ink">
                {renderScalar(proposal.reviewer)}
              </dd>
            </div>
            <div>
              <dt>Tokens</dt>
              <dd className="mt-1 normal-case tracking-normal text-ink">
                {proposal.tokens ?? "not supplied"}
              </dd>
            </div>
            <div>
              <dt>Latency</dt>
              <dd className="mt-1 normal-case tracking-normal text-ink">
                {proposal.latency_ms ?? "not supplied"}
              </dd>
            </div>
          </dl>

          <p className="mt-4 ledger-kicker">Uncertainty</p>
          <p
            data-testid={`ai-proposal-uncertainty-${proposal.id}`}
            className="mt-2 text-sm leading-6 text-ink"
          >
            {renderScalar(proposal.uncertainty)}
            {proposal.abstention_reason ? `, abstained: ${proposal.abstention_reason}` : ""}
          </p>

          {proposal.abstention_reason === "insufficient_evidence" ? (
            <p className="mt-2 text-sm text-ink-soft">Not found, check the source.</p>
          ) : null}
          {proposal.failure_reasons?.includes("scan_assisted_only") ? (
            <p className="mt-4 border-l-2 border-stamp/50 pl-3 text-sm leading-6 text-ink">
              This selection needs scan review. Open the source to compare its marked
              region with the extracted text.
              {" "}
              <a className="underline" href={`/cases/${caseId}/sources`}>
                Open case sources
              </a>
            </p>
          ) : null}
          {proposal.failure_reasons?.includes("scan_classification_required") ? (
            <p className="mt-4 border-l-2 border-stamp/50 pl-3 text-sm leading-6 text-ink">
              Reprocess the PDF to determine whether it needs scan review.
            </p>
          ) : null}
          {proposal.failure_reasons && proposal.failure_reasons.length > 0 ? (
            <p
              data-testid={`ai-proposal-failures-${proposal.id}`}
              className="mt-4 border-l-2 border-danger/60 pl-3 text-sm leading-6 text-danger"
            >
              failed: {proposal.failure_reasons.join(", ")} — this proposal produced no usable
              output
            </p>
          ) : null}
        </div>

        <aside className="min-w-0 border-t border-rule/70 pt-5 lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0">
          <p className="ledger-kicker">Raw output</p>
          {proposal.output !== undefined && proposal.output !== null ? (
            <details className="mt-3 border border-rule bg-paper/50">
              <summary className="cursor-pointer px-4 py-3 font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft">
                Inspect output
              </summary>
              <pre
                data-testid={`ai-proposal-output-${proposal.id}`}
                className="max-h-72 overflow-auto border-t border-rule/70 p-4 text-xs leading-5 text-ink"
              >
                {JSON.stringify(proposal.output, null, 2)}
              </pre>
            </details>
          ) : (
            <p className="mt-3 text-sm leading-6 text-ink-soft">No output was supplied.</p>
          )}

          {actionable ? (
            <div className="mt-5 border-t border-rule/70 pt-4">
              <p className="text-sm leading-6 text-ink-soft">
                Accepting submits the existing backend command. Any domain records it creates are
                authorized server-side.
              </p>
              <div className="mt-4 grid gap-4">
                <Field label="Review reason" htmlFor={`ai-reason-input-${proposal.id}`}>
                  <input
                    id={`ai-reason-input-${proposal.id}`}
                    aria-label={`review reason for ${proposal.id}`}
                    value={reason}
                    onChange={(e) => setReason(e.target.value)}
                    data-testid={`ai-reason-${proposal.id}`}
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
                <Field
                  label="Extra (JSON object, accept only)"
                  htmlFor={`ai-extra-input-${proposal.id}`}
                >
                  <input
                    id={`ai-extra-input-${proposal.id}`}
                    aria-label={`extra for ${proposal.id}`}
                    value={extraText}
                    onChange={(e) => setExtraText(e.target.value)}
                    data-testid={`ai-extra-${proposal.id}`}
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button
                  onClick={() => void act("accept")}
                  disabled={busy}
                  data-testid={`ai-accept-${proposal.id}`}
                >
                  Accept
                </Button>
                <Button
                  variant="secondary"
                  onClick={() => void act("dismiss")}
                  disabled={busy}
                  data-testid={`ai-dismiss-${proposal.id}`}
                >
                  Dismiss
                </Button>
              </div>
            </div>
          ) : null}

          {message ? (
            <p
              data-testid={`ai-message-${proposal.id}`}
              className="mt-4 border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
            >
              {message}
            </p>
          ) : null}
          {error ? (
            <div className="mt-4">
              <ApiErrorView error={error} />
            </div>
          ) : null}
        </aside>
      </div>
    </li>
  );
}
