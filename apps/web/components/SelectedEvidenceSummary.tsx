"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { ApiErrorView } from "../lib/api-state";
import { Badge, Button, Field, FIELD_CONTROL_CLASS } from "./ui/ledger";

const OPERATION = "selected_evidence_summary";
const MAX_LINKS = 20;
const FAILURES: Record<string, string> = {
  model_unavailable: "The local model is unavailable. Check that the verified files are installed.",
  model_integrity_failed: "The model files failed their integrity check.",
  model_busy: "The local model is already generating a summary. Try again when it finishes.",
  model_timeout: "The local model took too long. Try selecting fewer passages.",
  model_cancelled: "Summary request cancelled.",
  model_runtime_failed: "The local runtime could not finish. Check the setup guide.",
  unsupported_claim: "A generated statement had no valid citation.",
  invalid_input: "Choose available extracted evidence for this claim version.",
  citation_mismatch: "A statement named a different source from its citation.",
  status_overstated: "A generated statement presented a tentative action as final.",
  schema_failure: "The model returned an invalid summary.",
  corrected_evidence_unsupported: "Review the accepted correction directly before summarizing this evidence.",
  evidence_changed: "Selected evidence changed during generation. Select it again.",
  too_much_evidence: "The selected evidence is too long. Select fewer passages.",
};

interface LocalModel { model: string; ready: boolean; reason?: string }
interface SummaryProposal {
  id: string;
  model: string;
  model_revision: string;
  runtime: string;
  status: string;
  latency_ms: number;
  failure_reasons: string[];
  citations: Record<string, { link_id: string }>;
  output: {
    abstain?: boolean;
    sentences?: { text: string; citations: string[] }[];
    limitations?: string;
  };
}

interface SummaryProps {
  workspaceId: string;
  caseId: string;
  claimVersionId: string;
  evidence: { id: string; label: string }[];
}

export function SelectedEvidenceSummary({ workspaceId, caseId, claimVersionId, evidence }: SummaryProps) {
  const [local, setLocal] = useState<LocalModel | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [proposal, setProposal] = useState<SummaryProposal | null>(null);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [running, setRunning] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [reason, setReason] = useState("");
  const request = useRef<AbortController | null>(null);
  const chosen = evidence.filter((link) => selected.includes(link.id)).map((link) => link.id);
  const scope = new URLSearchParams({ workspace_id: workspaceId, case_id: caseId });
  const workspace = new URLSearchParams({ workspace_id: workspaceId });
  const registry = `/ai/operations?${workspace}`;

  useEffect(() => {
    const controller = new AbortController();
    void apiFetch<{ items: { operation: string; local_model?: LocalModel }[] }>(
      registry, { signal: controller.signal },
    ).then(({ items }) => {
      if (!controller.signal.aborted) {
        setLocal(items.find((item) => item.operation === OPERATION)?.local_model ?? null);
      }
    }).catch((err: ApiError) => {
      if (!controller.signal.aborted) setError(err);
    });
    return () => {
      controller.abort();
      request.current?.abort();
    };
  }, [registry]);

  async function generate(): Promise<void> {
    if (!local?.ready || !chosen.length || request.current || reviewing) return;
    const controller = new AbortController();
    request.current = controller;
    setRunning(true);
    setNotice("");
    setError(null);
    setProposal(null);
    setReason("");
    try {
      const result = await apiFetch<SummaryProposal>(`/cases/${caseId}/ai/propose?${workspace}`, {
        method: "POST",
        signal: controller.signal,
        body: {
          model: local.model, operation: OPERATION,
          payload: { claim_version_id: claimVersionId, link_ids: chosen },
        },
      });
      if (!controller.signal.aborted) setProposal(result);
    } catch (err) {
      if (!controller.signal.aborted) setError(err as ApiError);
    } finally {
      if (request.current === controller) {
        request.current = null;
        setRunning(false);
      }
    }
  }

  function cancel(): void {
    request.current?.abort();
    setNotice("Summary request cancelled.");
  }

  async function review(action: "accept" | "dismiss"): Promise<void> {
    if (!proposal || reviewing || !reason.trim()) return;
    setReviewing(true);
    setError(null);
    try {
      const result = await apiFetch<{ status: string }>(
        `/ai/proposals/${proposal.id}/${action}?${scope}`,
        {
          method: "POST",
          body: { reason: reason.trim(), ...(action === "accept" ? {
            extra: { claim_version_id: claimVersionId },
          } : {}) },
        },
      );
      setProposal((current) => current?.id === proposal.id ? { ...current, status: result.status } : current);
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setReviewing(false);
    }
  }

  return (
    <section aria-label="Local evidence summary" className="mt-6 grid gap-4 border-t border-rule pt-5">
      <h3 className="font-display text-xl">Local evidence summary</h3>
      {local?.ready ? (
        <>
          <fieldset disabled={running || reviewing} className="grid gap-2">
            <legend className="mb-2 text-sm">Select evidence to summarize</legend>
            {evidence.map(({ id, label }) => (
              <label key={id} className="flex items-start gap-2 text-sm">
                <input
                  type="checkbox" checked={selected.includes(id)}
                  disabled={chosen.length >= MAX_LINKS && !selected.includes(id)}
                  onChange={(event) => {
                    const checked = event.target.checked;
                    setSelected((ids) => checked ? [...ids, id] : ids.filter((item) => item !== id));
                  }}
                />
                {label}
              </label>
            ))}
          </fieldset>
          <div className="flex flex-wrap items-center gap-3">
            <Button disabled={!chosen.length || running || reviewing} onClick={() => void generate()}>
              Generate local summary
            </Button>
            {running ? <><span role="status">Generating summary…</span><Button variant="secondary" onClick={cancel}>Cancel</Button></> : null}
          </div>
        </>
      ) : local ? <p role="status">{FAILURES[local.reason ?? "model_unavailable"]}</p> : null}
      {notice ? <p role="status">{notice}</p> : null}
      {error ? <ApiErrorView error={error} /> : null}
      {proposal ? (
        <div className="grid gap-3" aria-label="Summary proposal">
          <div className="flex flex-wrap gap-2">
            <Badge tone={["failed", "expired"].includes(proposal.status) ? "danger" : "neutral"}>{proposal.status}</Badge>
            <span className="text-xs text-ink-soft">{proposal.model} · {proposal.runtime} · {proposal.latency_ms} ms</span>
          </div>
          {["failed", "expired"].includes(proposal.status) ? (
            <ul aria-label="Summary failure reasons">
              {proposal.failure_reasons.map((failure) => <li key={failure}>{FAILURES[failure.split(":")[0]] ?? failure}</li>)}
            </ul>
          ) : proposal.output.abstain ? <p>The model found insufficient evidence to summarize.</p> : (
            <>
              <ul className="grid gap-2">
                {proposal.output.sentences?.map((sentence, index) => (
                  <li key={index}>
                    {sentence.text}{" "}
                    {sentence.citations.map((handle, citation) => {
                      const reference = proposal.citations[handle];
                      return reference ? (
                        <a key={`${handle}:${citation}`} className="mr-2 underline"
                          href={`#evidence-link-${reference.link_id}`}>
                          Source {String(Object.keys(proposal.citations).indexOf(handle) + 1).padStart(2, "0")}
                        </a>
                      ) : null;
                    })}
                  </li>
                ))}
              </ul>
              <p className="text-sm text-ink-soft">{proposal.output.limitations}</p>
              <p className="break-all text-xs text-ink-soft">Model revision {proposal.model_revision}</p>
            </>
          )}
          {proposal.status === "proposed" ? (
            <>
              <Field label="Summary review reason" htmlFor="summary-review-reason">
                <input id="summary-review-reason" className={FIELD_CONTROL_CLASS} value={reason}
                  onChange={(event) => setReason(event.target.value)} />
              </Field>
              <div className="flex flex-wrap gap-2">
                {proposal.output.abstain ? null : (
                  <Button disabled={reviewing || !reason.trim()} onClick={() => void review("accept")}>Accept summary</Button>
                )}
                <Button variant="secondary" disabled={reviewing || !reason.trim()} onClick={() => void review("dismiss")}>Dismiss summary</Button>
              </div>
            </>
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
