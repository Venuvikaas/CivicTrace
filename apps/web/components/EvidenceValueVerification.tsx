"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../lib/api";
import { ApiErrorView } from "../lib/api-state";
import { Button, FIELD_CONTROL_CLASS, Field } from "./ui/ledger";

export type VerificationTarget = {
  source_version_id: string;
  target_type: "region" | "table_cell";
  target_id: string;
};

/** Read DTO from evidence_verification.verification_dto; identity/time are server-owned. */
export type ValueVerification = VerificationTarget & {
  id: string;
  confirmed_value: string;
  visually_verified: boolean;
  reviewer_id: string;
  created_at: string;
  processing_run_id?: string;
  correction_annotation_id?: string;
  current: boolean;
  unmet_reason?: string;
};

type Props = {
  workspaceId: string;
  caseId: string;
  target: VerificationTarget;
  initialValue: string;
  label: string;
  lowConfidence?: boolean;
  disabled?: boolean;
  selectedVerificationId?: string;
  refreshToken?: number;
  onSelect: (record: ValueVerification | null) => void;
  onAvailability?: (available: boolean) => void;
};

export function EvidenceValueVerification(props: Props) {
  return <VerificationForm key={JSON.stringify([props.workspaceId, props.caseId, props.target.source_version_id, props.target.target_type, props.target.target_id])} {...props} />;
}

function VerificationForm({ workspaceId, caseId, target, initialValue, label, lowConfidence, disabled, selectedVerificationId, refreshToken, onSelect, onAvailability }: Props) {
  const [items, setItems] = useState<ValueVerification[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [value, setValue] = useState(initialValue);
  const valueEdited = useRef(false);
  const [reason, setReason] = useState("");
  const [correctionId, setCorrectionId] = useState("");
  const [visual, setVisual] = useState(false);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState("");
  const [attempt, setAttempt] = useState(0);
  const alive = useRef(true);
  const callbacks = useRef({ onSelect, onAvailability });
  useEffect(() => {
    callbacks.current = { onSelect, onAvailability };
  }, [onSelect, onAvailability]);
  const writeController = useRef<AbortController | null>(null);
  const path = `/cases/${encodeURIComponent(caseId)}/evidence-verifications`;
  const query = new URLSearchParams({ workspace_id: workspaceId });
  const listQuery = new URLSearchParams({ workspace_id: workspaceId, source_version_id: target.source_version_id, target_type: target.target_type, target_id: target.target_id });
  const listPath = `${path}?${listQuery}`;

  useEffect(() => { if (!valueEdited.current) setValue(initialValue); }, [initialValue]);

  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; writeController.current?.abort(); };
  }, []);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Clear selected proof/availability synchronously before the abortable refresh; never defer an authority reset.
    setLoading(true);
    setError(null);
    setSelectedId("");
    callbacks.current.onSelect(null);
    callbacks.current.onAvailability?.(false);
    apiFetch<{ items: ValueVerification[] }>(listPath, { signal: controller.signal }).then((body) => {
      if (!active) return;
      // The list must never lend a different target's proof to this input.
      setItems(body.items.filter((item) => item.source_version_id === target.source_version_id &&
        item.target_type === target.target_type && item.target_id === target.target_id));
      callbacks.current.onAvailability?.(true);
    }).catch((e: ApiError) => { if (active) { setItems([]); setError(e); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [listPath, attempt, refreshToken, target.source_version_id, target.target_type, target.target_id]);

  async function create() {
    if (saving || loading || error || !value.trim() || !reason.trim() || (lowConfidence && !visual)) return;
    const controller = new AbortController();
    writeController.current = controller;
    setSaving(true); setError(null); setMessage("");
    try {
      const record = await apiFetch<ValueVerification>(`${path}?${query}`, {
        method: "POST", signal: controller.signal,
        body: {
          source_version_id: target.source_version_id, target_type: target.target_type, target_id: target.target_id,
          confirmed_value: value, reason, visually_verified: visual,
          ...(correctionId.trim() ? { correction_annotation_id: correctionId.trim() } : {}),
        },
      });
      if (!alive.current) return;
      setMessage(`Server recorded verification ${record.id}; select a current record to use it.`);
      setAttempt((prev) => prev + 1);
    } catch (e) {
      if (alive.current) {
        setError(e as ApiError); setSelectedId(""); callbacks.current.onSelect(null);
        callbacks.current.onAvailability?.(false);
      }
    } finally {
      if (alive.current) setSaving(false);
      writeController.current = null;
    }
  }

  return <div aria-label={`${label} value verification`} className="space-y-3 border-t border-rule/70 pt-4">
    <p className="ledger-kicker">Value verification</p>
    <p className="text-xs leading-5 text-ink-soft">Inspect the exact source first. Creation records a human decision; selection uses its durable ID. Reviewer and time are assigned by the server.</p>
    {loading ? <p role="status">Loading value verifications…</p> : null}
    {error ? <><ApiErrorView error={error} /><p className="text-xs text-ink-soft">Authority actions are blocked until verification can be checked. Source browsing remains available. P1 schema may be unavailable.</p></> : null}
    <Field label="Existing verification" htmlFor={`${label}-verification`}>
      <select id={`${label}-verification`} aria-label={`${label} verification`} className={FIELD_CONTROL_CLASS}
        value={selectedVerificationId ?? selectedId} disabled={disabled || loading || saving || Boolean(error)} onChange={(event) => {
          const record = items.find((item) => item.id === event.target.value && item.current === true && (!lowConfidence || item.visually_verified === true));
          setSelectedId(record?.id ?? ""); callbacks.current.onSelect(record ?? null);
        }}>
        <option value="">No durable verification selected — provisional</option>
        {items.map((item) => <option key={item.id} value={item.id} disabled={item.current !== true || (lowConfidence && !item.visually_verified)}>
          {item.id} · {item.current === true ? "current" : "stale / ineligible"} · {item.confirmed_value} · visual {String(item.visually_verified)}
        </option>)}
      </select>
    </Field>
    {!loading && !error && items.length === 0 ? <p className="text-xs text-ink-soft">No durable verification records. Legacy flags do not verify this value.</p> : null}
    <ul className="space-y-1 break-words text-xs text-ink-soft">{items.map((item) => <li key={item.id}>
      {item.id}: {item.current === true ? "server-current" : `stale / ineligible: ${item.unmet_reason ?? "current proof unavailable"}`} · reviewer {item.reviewer_id} · {item.created_at} · run {item.processing_run_id ?? "not returned"}
    </li>)}</ul>
    <fieldset disabled={disabled || loading || saving || Boolean(error)} className="space-y-3">
      <Field label="Confirmed value" htmlFor={`${label}-confirmed-value`} hint="Must match extraction or the current accepted correction on this exact region.">
        <input id={`${label}-confirmed-value`} aria-label={`${label} confirmed value`} value={value} maxLength={8000}
          onChange={(event) => { valueEdited.current = true; setValue(event.target.value); }} className={FIELD_CONTROL_CLASS} />
      </Field>
      <Field label="Verification reason" htmlFor={`${label}-verification-reason`}>
        <input id={`${label}-verification-reason`} aria-label={`${label} verification reason`} value={reason} maxLength={2000}
          onChange={(event) => setReason(event.target.value)} className={FIELD_CONTROL_CLASS} />
      </Field>
      <Field label="Accepted correction ID (optional)" htmlFor={`${label}-correction`}>
        <input id={`${label}-correction`} aria-label={`${label} correction id`} value={correctionId} maxLength={36}
          onChange={(event) => setCorrectionId(event.target.value)} className={FIELD_CONTROL_CLASS} />
      </Field>
      <label className="flex items-center gap-2 text-xs text-ink-soft"><input type="checkbox" checked={visual}
        aria-label={`${label} visually inspected`} onChange={(event) => setVisual(event.target.checked)} />
        I visually inspected this exact value{lowConfidence ? " (required for low confidence)" : ""}
      </label>
      <Button variant="secondary" onClick={() => void create()} disabled={!value.trim() || !reason.trim() || (lowConfidence && !visual)}>
        Create value verification
      </Button>
    </fieldset>
    <Button variant="quiet" disabled={loading || saving || disabled} onClick={() => { setMessage(""); setAttempt((prev) => prev + 1); }}>Refresh verification records</Button>
    {message ? <p role="status" className="text-xs text-ink-soft">{message}</p> : null}
  </div>;
}
