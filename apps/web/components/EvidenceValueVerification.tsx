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

type Span = { start: number; end: number };
export type BoundQuantitySpan = Span & { expected_target_digest: string };
type SpanSource = { text: string; target_digest: string; correction_annotation_id?: string };

/** Read DTO from evidence_verification.verification_dto; identity/time are server-owned. */
export type ValueVerification = VerificationTarget & {
  id: string;
  confirmed_value: string;
  original_value?: string;
  span_source_text?: string;
  text_span?: Span & { page_index: number; page_id: string; bbox: number[] };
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
  initialSpan?: BoundQuantitySpan;
  initialCorrectionId?: string;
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

function VerificationForm({ workspaceId, caseId, target, initialValue, initialSpan, initialCorrectionId, label, lowConfidence, disabled, selectedVerificationId, refreshToken, onSelect, onAvailability }: Props) {
  const [items, setItems] = useState<ValueVerification[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [value, setValue] = useState(initialValue);
  const valueEdited = useRef(false);
  const sourceInput = useRef<HTMLTextAreaElement>(null);
  const [spanSource, setSpanSource] = useState<SpanSource | null>(null);
  const [draftSpan, setDraftSpan] = useState<BoundQuantitySpan | null>(initialSpan ?? null);
  const [openCitation, setOpenCitation] = useState("");
  const textSpan = draftSpan?.expected_target_digest === spanSource?.target_digest ? draftSpan : null;
  const staleDraft = draftSpan !== null && textSpan === null;

  function selectQuantity() {
    if (!sourceInput.current || !spanSource) return;
    const extractedText = spanSource.text;
    const { selectionStart, selectionEnd } = sourceInput.current;
    if (selectionStart === selectionEnd) return;
    // DOM selection uses UTF-16 code units. Persist Unicode code-point offsets.
    const selected = extractedText.slice(selectionStart, selectionEnd);
    const quantity = selected.trim();
    if (!quantity) return;
    const leading = selected.length - selected.trimStart().length;
    const start = Array.from(extractedText.slice(0, selectionStart + leading)).length;
    setDraftSpan({
      start, end: start + Array.from(quantity).length,
      expected_target_digest: spanSource.target_digest,
    });
    valueEdited.current = true;
    setCorrectionId(spanSource.correction_annotation_id ?? "");
    setVisual(false);
    setValue(quantity);
  }
  const [reason, setReason] = useState("");
  const [correctionId, setCorrectionId] = useState(initialCorrectionId ?? "");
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
    apiFetch<{ items: ValueVerification[]; span_source?: SpanSource | null }>(listPath, { signal: controller.signal }).then((body) => {
      if (!active) return;
      setSpanSource(body.span_source ?? null);
      // The list must never lend a different target's proof to this input.
      setItems(body.items.filter((item) => item.source_version_id === target.source_version_id &&
        item.target_type === target.target_type && item.target_id === target.target_id));
      callbacks.current.onAvailability?.(true);
    }).catch((e: ApiError) => { if (active) { setItems([]); setError(e); } })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; controller.abort(); };
  }, [listPath, attempt, refreshToken, target.source_version_id, target.target_type, target.target_id]);

  async function create() {
    if (saving || loading || error || staleDraft || !value.trim() || !reason.trim() || (lowConfidence && !visual)) return;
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
          ...(textSpan ? { text_span: textSpan } : {}),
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
          {item.id} · {item.current === true ? "current" : "stale / ineligible"} · {item.confirmed_value}
          {item.text_span ? ` · characters ${item.text_span.start + 1}–${item.text_span.end}` : ""} · visual {String(item.visually_verified)}
        </option>)}
      </select>
    </Field>
    {!loading && !error && items.length === 0 ? <p className="text-xs text-ink-soft">No durable verification records. Legacy flags do not verify this value.</p> : null}
    <ul className="space-y-1 break-words text-xs text-ink-soft">{items.map((item) => <li key={item.id}>
      {item.id}: {item.current === true ? "server-current" : `stale / ineligible: ${item.unmet_reason ?? "current proof unavailable"}`} · reviewer {item.reviewer_id} · {item.created_at} · run {item.processing_run_id ?? "not returned"}
      {item.text_span ? <div>
        <Button variant="quiet" onClick={() => setOpenCitation(openCitation === item.id ? "" : item.id)}>
          {openCitation === item.id ? "Hide" : "Show"} cited text · {item.confirmed_value}
        </Button>
        {openCitation === item.id ? <VerifiedSpan record={item} /> : null}
      </div> : null}
    </li>)}</ul>
    <fieldset disabled={disabled || loading || saving || Boolean(error)} className="space-y-3">
      {spanSource ? <>
        <Field label="Extracted text" htmlFor={`${label}-extracted-text`} hint="Highlight the complete number and unit in this text.">
          <textarea id={`${label}-extracted-text`} aria-label={`${label} extracted text`} ref={sourceInput}
            readOnly rows={3} value={spanSource.text.replace(/\r/g, " ")} className={FIELD_CONTROL_CLASS} />
        </Field>
        <Button variant="quiet" onClick={selectQuantity}>Use highlighted quantity</Button>
      </> : null}
      <Field label="Confirmed value" htmlFor={`${label}-confirmed-value`} hint={textSpan
        ? `Selected characters ${textSpan.start + 1}–${textSpan.end}.`
        : "Highlight a quantity above, or verify the full extraction or accepted correction."}>
        <input id={`${label}-confirmed-value`} aria-label={`${label} confirmed value`} value={value} maxLength={8000}
          onChange={(event) => { valueEdited.current = true; setDraftSpan(null); setValue(event.target.value); setVisual(false); }} className={FIELD_CONTROL_CLASS} />
      </Field>
      <Field label="Verification reason" htmlFor={`${label}-verification-reason`}>
        <input id={`${label}-verification-reason`} aria-label={`${label} verification reason`} value={reason} maxLength={2000}
          onChange={(event) => setReason(event.target.value)} className={FIELD_CONTROL_CLASS} />
      </Field>
      <Field label="Accepted correction ID (optional)" htmlFor={`${label}-correction`}>
        <input id={`${label}-correction`} aria-label={`${label} correction id`} value={correctionId} maxLength={36}
          disabled={textSpan !== null} onChange={(event) => setCorrectionId(event.target.value)} className={FIELD_CONTROL_CLASS} />
      </Field>
      <label className="flex items-center gap-2 text-xs text-ink-soft"><input type="checkbox" checked={visual}
        aria-label={`${label} visually inspected`} onChange={(event) => setVisual(event.target.checked)} />
        I visually inspected this exact value{lowConfidence ? " (required for low confidence)" : ""}
      </label>
      {staleDraft && !loading ? <p role="status">The source changed. Highlight the quantity again or edit the confirmed value.</p> : null}
      <Button variant="secondary" onClick={() => void create()} disabled={staleDraft || !value.trim() || !reason.trim() || (lowConfidence && !visual)}>
        Create value verification
      </Button>
    </fieldset>
    <Button variant="quiet" disabled={loading || saving || disabled} onClick={() => { setMessage(""); setAttempt((prev) => prev + 1); }}>Refresh verification records</Button>
    {message ? <p role="status" className="text-xs text-ink-soft">{message}</p> : null}
  </div>;
}

export function VerifiedSpan({ record }: { record: ValueVerification }) {
  const span = record.text_span;
  const source = record.correction_annotation_id ? record.span_source_text : record.original_value;
  if (!span || source === undefined) return null;
  const text = Array.from(source);
  return <div className="space-y-1">
    <p>Page {span.page_index + 1} · source bounds [{span.bbox.join(", ")}] pt</p>
    <p className="whitespace-pre-wrap">
      {text.slice(0, span.start).join("")}<mark>{text.slice(span.start, span.end).join("")}</mark>{text.slice(span.end).join("")}
    </p>
  </div>;
}
