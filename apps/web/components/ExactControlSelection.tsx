"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { ApiErrorView } from "../lib/api-state";
import type { VerificationTarget } from "./EvidenceValueVerification";
import { Button, FIELD_CONTROL_CLASS, Field } from "./ui/ledger";

const DIMENSIONS = ["line_item", "milestone", "project", "clause", "period_start", "period_end"] as const;
type Decision = { id: string; claim_id: string; input_role: string; status: string; selected: string; scope: string };

type Props = {
  workspaceId: string; caseId: string; claimId: string; claimVersionId: string;
  inputRole: "permitted" | "invoiced";
  currentVersion: boolean; assertion?: Record<string, unknown>;
  citation: VerificationTarget & { verification_id?: string };
  available: boolean; disabled: boolean; onChanged: () => void;
};

export function ExactControlSelection(props: Props) {
  const { workspaceId, caseId, claimId, claimVersionId, citation, inputRole } = props;
  return <ControlForm key={JSON.stringify([workspaceId, caseId, claimId, claimVersionId,
    citation.source_version_id, citation.target_type, citation.target_id, inputRole])} {...props} />;
}

function ControlForm({ workspaceId, caseId, claimId, claimVersionId, inputRole, currentVersion, assertion, citation, available, disabled, onChanged }: Props) {
  const [selected, setSelected] = useState("");
  const [dimensions, setDimensions] = useState<Record<string, string>>({});
  const [scope, setScope] = useState("");
  const [reason, setReason] = useState("");
  const [items, setItems] = useState<Decision[]>([]);
  const [result, setResult] = useState<{ id: string; status: string } | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const active = useRef(true);
  const controller = useRef<AbortController | null>(null);
  const targetKey = `${citation.target_type}:${citation.target_id}`;
  const query = new URLSearchParams({ workspace_id: workspaceId, case_id: caseId });
  const listPath = `/cases/${encodeURIComponent(caseId)}/controlling-decisions?workspace_id=${encodeURIComponent(workspaceId)}`;

  useEffect(() => {
    active.current = true;
    return () => { active.current = false; controller.current?.abort(); };
  }, []);
  useEffect(() => {
    let live = true;
    const readController = new AbortController();
    apiFetch<{ items: Decision[] }>(listPath, { signal: readController.signal }).then((body) => {
      if (live) setItems(body.items.filter((item) => item.claim_id === claimId && item.input_role === inputRole));
    }).catch((e: ApiError) => { if (live) setError(e); });
    return () => { live = false; readController.abort(); };
  }, [listPath, claimId, inputRole, attempt]);

  async function save() {
    if (busy || !available || !currentVersion || selected !== targetKey || !reason.trim() || !dimensions.line_item?.trim()) return;
    setBusy(true); setError(null); setResult(null);
    const writeController = new AbortController();
    controller.current = writeController;
    try {
      const response = await apiFetch<{ id: string; status: string }>(`/controlling-decisions?${query}`, {
        method: "POST", signal: writeController.signal,
        body: {
          claim_id: claimId, claim_version_id: claimVersionId, input_role: inputRole,
          scope_label: scope, dimensions: Object.fromEntries(Object.entries(dimensions).filter(([, value]) => value.trim()).map(([key, value]) => [key, value.trim()])),
          candidate_version_ids: [citation.source_version_id], selected_version_id: citation.source_version_id,
          selected_target: { source_version_id: citation.source_version_id, target_type: citation.target_type, target_id: citation.target_id,
            ...(citation.verification_id ? { verification_id: citation.verification_id } : {}) },
          reason,
        },
      });
      if (!active.current) return;
      setResult(response); setAttempt((value) => value + 1); onChanged();
    } catch (e) { if (active.current) setError(e as ApiError); }
    finally { if (active.current) setBusy(false); controller.current = null; }
  }

  return <div className="space-y-3 border-t border-rule/70 pt-4" aria-label={`${inputRole} exact controlling source selection`}>
    <p className="ledger-kicker">Controlling {inputRole} input</p>
    <p className="text-xs leading-5 text-ink-soft">Select this exact target and explicitly declare applicability. The server validates the current claim assertion, processing, scope and amendment relationships; a selection is not authority.</p>
    <p className="break-all text-xs">Claim version: {claimVersionId} · input role: {inputRole}</p>
    <pre className="whitespace-pre-wrap break-all text-xs">Current assertion: {JSON.stringify(assertion ?? {}, null, 2)}</pre>
    {!currentVersion ? <p className="text-xs">Control blocked: select the current claim version.</p> : null}
    {!available ? <p className="text-xs">Control blocked until P1 value-verification availability is established.</p> : null}
    <fieldset className="space-y-3" disabled={disabled || busy || !available || !currentVersion}>
      <Field label="Exact controlling target" htmlFor={`${inputRole}-control-target`}>
        <select id={`${inputRole}-control-target`} aria-label={`${inputRole} exact controlling target`} value={selected} className={FIELD_CONTROL_CLASS} onChange={(event) => { setSelected(event.target.value); setResult(null); }}>
          <option value="">Select explicitly…</option>
          <option value={targetKey}>{citation.source_version_id} · {targetKey}</option>
        </select>
      </Field>
      {DIMENSIONS.map((dimension) => <Field key={dimension} label={dimension} htmlFor={`${inputRole}-control-${dimension}`}>
        <input id={`${inputRole}-control-${dimension}`} aria-label={`${inputRole} control ${dimension}`} className={FIELD_CONTROL_CLASS}
          type={dimension.startsWith("period_") ? "date" : "text"} value={dimensions[dimension] ?? ""}
          onChange={(event) => { setDimensions((prev) => ({ ...prev, [dimension]: event.target.value })); setResult(null); }} />
      </Field>)}
      <Field label="Scope label" htmlFor={`${inputRole}-control-scope`}><input id={`${inputRole}-control-scope`} aria-label={`${inputRole} control scope label`} className={FIELD_CONTROL_CLASS} value={scope} onChange={(event) => setScope(event.target.value)} /></Field>
      <Field label="Control reason" htmlFor={`${inputRole}-control-reason`}><input id={`${inputRole}-control-reason`} aria-label={`${inputRole} control reason`} className={FIELD_CONTROL_CLASS} value={reason} onChange={(event) => setReason(event.target.value)} /></Field>
      <Button variant="secondary" aria-label={`${inputRole} record controlling selection`} disabled={selected !== targetKey || !reason.trim() || !dimensions.line_item?.trim()} onClick={() => void save()}>Record controlling selection</Button>
    </fieldset>
    {result ? <p role="status">Server control decision {result.id}: {result.status}. Computation gates remain server-owned.</p> : null}
    {error ? <ApiErrorView error={error} /> : null}
    <p className="text-xs text-ink-soft">Recorded control history (binding details unavailable in this list; confirmed labels may be legacy and do not establish current authority):</p>
    <ul className="space-y-1 break-all text-xs text-ink-soft">{items.map((item) => <li key={item.id}>{item.id} · {item.input_role} · recorded {item.status} · {item.selected} · {item.scope}</li>)}</ul>
  </div>;
}
