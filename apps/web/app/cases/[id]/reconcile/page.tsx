"use client";
import { useEffect, useRef, useState } from "react";
import {
  Badge,
  Button,
  FIELD_CONTROL_CLASS,
  Field,
  LedgerPanel,
  PageHeader,
  PanelHeader,
} from "../../../../components/ui/ledger";
import type {
  SourceSummary,
  SourceVersionSummary,
  ViewerPage,
  ViewerRegion,
} from "../../../../components/viewer/types";
import { ApiError, apiFetch, type ApiRequestOptions } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";
import { EvidenceValueVerification, VerifiedSpan, type ValueVerification } from "../../../../components/EvidenceValueVerification";
import { ExactControlSelection } from "../../../../components/ExactControlSelection";
import { DocumentViewer } from "../../../../components/viewer/DocumentViewer";

type Claim = { id: string; title: string; version_no: number };
type ClaimVersion = { id: string; version_no: number; assertion?: Record<string, unknown> };
type Page = Pick<ViewerPage, "id" | "page_index">;
type Table = {
  id: string;
  page_id: string;
  cells: { id: string; row: number; col: number; raw_value: string; normalized_value: string; confidence?: number }[];
};
type Citation = {
  raw: string;
  source_version_id: string;
  target_type: "region" | "table_cell";
  target_id: string;
  verification: string;
  verification_id?: string;
};
type ComputationResult = {
  id: string;
  claim_id: string;
  claim_version_id: string;
  state: string;
  inputs: Record<string, Citation>;
  outputs: { delta?: string; delta_unit?: string; exceeds_tolerance?: boolean };
  tolerance: Record<string, string>;
  assumptions: string[];
  warnings: string[];
  provisional_reasons: string[];
  result_digest: string;
  recorded_state?: string;
  integrity_problems?: string[];
};

const RECIPE_KEY = "quantity_permitted_vs_invoiced";
const TOLERANCE = {
  absolute: "10",
  precedence: "absolute_first",
  rounding: "ROUND_HALF_UP",
} as const;
const ASSUMPTIONS = ["Absolute tolerance 10 in the permitted quantity unit."];

// Bound each request, including a stalled endpoint. Unmount/selection changes abort it too.
async function request<T>(path: string, controller: AbortController, options: ApiRequestOptions = {}) {
  let onAbort: () => void = () => {};
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    onAbort = () => reject(new ApiError({ status: 0, code: "cancelled", detail: "Request cancelled." }));
    controller.signal.addEventListener("abort", onAbort, { once: true });
    timer = setTimeout(() => {
      reject(new ApiError({
        status: 0,
        code: "network_error",
        detail: "The reconciliation API request timed out. Try reloading the page.",
        isNetworkError: true,
      }));
      controller.abort();
    }, 15_000);
  });
  try {
    return await Promise.race([
      apiFetch<T>(path, { ...options, signal: controller.signal }),
      deadline,
    ]);
  } finally {
    clearTimeout(timer);
    controller.signal.removeEventListener("abort", onAbort);
  }
}

function useRead<T>(path: string | null, attempt = 0) {
  const [state, setState] = useState<{
    path: string | null; data: T | null; error: ApiError | null; loading: boolean;
  }>({ path: null, data: null, error: null, loading: false });
  useEffect(() => {
    if (!path) return;
    let active = true;
    const controller = new AbortController();
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Discard prior-path data synchronously before an abortable read; preserve scope-isolation timing.
    setState({ path, data: null, error: null, loading: true });
    request<T>(path, controller).then(
      (data) => { if (active) setState({ path, data, error: null, loading: false }); },
      (error: ApiError) => { if (active) setState({ path, data: null, error, loading: false }); },
    );
    return () => { active = false; controller.abort(); };
  }, [path, attempt]);
  // Never expose the previous selection's data, even before effect cleanup runs.
  return path && state.path === path
    ? state
    : { data: null, error: null, loading: Boolean(path) };
}

function CitationInput({ role, ws, caseId, claimId, claimVersion, currentVersion, sources, value, onChange, disabled, onControlChanged }: {
  role: "permitted" | "invoiced";
  ws: string;
  caseId: string;
  claimId: string;
  claimVersion?: ClaimVersion;
  currentVersion: boolean;
  sources: SourceSummary[];
  value: Citation | null;
  onChange: (value: Citation | null) => void;
  disabled: boolean;
  onControlChanged: () => void;
}) {
  const [sourceId, setSourceId] = useState("");
  const [versionId, setVersionId] = useState("");
  const [pageId, setPageId] = useState("");
  const [targetKey, setTargetKey] = useState("");
  const [verificationAvailable, setVerificationAvailable] = useState(false);
  const [inspectVersion, setInspectVersion] = useState("");
  const query = `workspace_id=${encodeURIComponent(ws)}`;
  const source = sources.find((item) => item.id === sourceId);
  const versions = useRead<{ versions: SourceVersionSummary[] }>(
    source ? `/sources/${encodeURIComponent(source.id)}?${query}` : null,
  );
  const version = versions.data?.versions.find((item) => item.id === versionId);
  const pages = useRead<{ items: Page[] }>(
    version ? `/sources/versions/${encodeURIComponent(version.id)}/pages?${query}` : null,
  );
  const tables = useRead<{ items: Table[] }>(
    version ? `/sources/versions/${encodeURIComponent(version.id)}/tables?${query}` : null,
  );
  const page = pages.data?.items.find((item) => item.id === pageId);
  const regions = useRead<{ items: ViewerRegion[] }>(
    page ? `/pages/${encodeURIComponent(page.id)}/regions?${query}` : null,
  );
  const targets = regions.data && tables.data ? [
    ...regions.data.items.map((region) => ({
      id: region.id,
      type: "region" as const,
      text: region.effective_text || region.normalized_text || region.raw_text || "",
      location: "region",
      low: region.needs_visual_verification === true || (typeof region.confidence === "number" && region.confidence < 0.8),
    })),
    ...tables.data.items.filter((table) => table.page_id === pageId).flatMap((table) =>
      table.cells.map((cell) => ({
        id: cell.id,
        type: "table_cell" as const,
        text: cell.normalized_value || cell.raw_value || "",
        location: `table cell, row ${cell.row + 1}, column ${cell.col + 1}`,
        low: typeof cell.confidence === "number" && cell.confidence < 0.8,
      })),
    ),
  ] : [];
  const target = targets.find((item) => `${item.type}:${item.id}` === targetKey);
  const provenance = source && version && page
    ? `${source.original_filename} · version ${version.version_no} (${version.id}) · page ${page.page_index + 1}`
    : "";
  const loading = versions.loading || pages.loading || tables.loading || regions.loading;

  return (
    <fieldset disabled={disabled} className="space-y-4 border border-rule/80 p-4">
      <legend className="px-2 font-display text-xl capitalize text-ink">{role} quantity</legend>
      <Field label="Source" htmlFor={`${role}-source`}>
        <select id={`${role}-source`} aria-label={`${role} source`} value={sourceId}
          className={FIELD_CONTROL_CLASS} onChange={(event) => {
            setSourceId(event.target.value); setVersionId(""); setPageId(""); setTargetKey(""); onChange(null);
          }}>
          <option value="">Select a case source…</option>
          {sources.map((item) => <option key={item.id} value={item.id}>{item.original_filename}</option>)}
        </select>
      </Field>
      <Field label="Source version" htmlFor={`${role}-version`}>
        <select id={`${role}-version`} aria-label={`${role} source version`} value={versionId}
          disabled={!versions.data} className={FIELD_CONTROL_CLASS} onChange={(event) => {
            setVersionId(event.target.value); setPageId(""); setTargetKey(""); onChange(null);
          }}>
          <option value="">Select a version…</option>
          {versions.data?.versions.map((item) => <option key={item.id} value={item.id}>
            Version {item.version_no} · {item.id} · {item.status} / {item.processing_status}
          </option>)}
        </select>
      </Field>
      <Field label="Page" htmlFor={`${role}-page`}>
        <select id={`${role}-page`} aria-label={`${role} page`} value={pageId}
          disabled={!pages.data || !tables.data} className={FIELD_CONTROL_CLASS} onChange={(event) => {
            setPageId(event.target.value); setTargetKey(""); onChange(null);
          }}>
          <option value="">Select a page…</option>
          {pages.data?.items.map((item) => <option key={item.id} value={item.id}>Page {item.page_index + 1}</option>)}
        </select>
      </Field>
      <Field label="Citation target" htmlFor={`${role}-target`}>
        <select id={`${role}-target`} aria-label={`${role} citation target`} value={targetKey}
          disabled={!regions.data || !tables.data} className={FIELD_CONTROL_CLASS} onChange={(event) => {
            const chosen = targets.find((item) => `${item.type}:${item.id}` === event.target.value);
            setTargetKey(chosen ? event.target.value : "");
            onChange(chosen && version ? {
              raw: chosen.text, source_version_id: version.id, target_type: chosen.type,
              target_id: chosen.id, verification: "extracted_unverified",
            } : null);
          }}>
          <option value="">Select a region or table cell…</option>
          {targets.map((item) => <option key={`${item.type}:${item.id}`} value={`${item.type}:${item.id}`}>
            {provenance} · {item.location} — {item.text || "[no extracted text]"}
          </option>)}
        </select>
      </Field>
      {loading ? <p role="status" className="text-xs text-ink-soft">Loading {role} citation options…</p> : null}
      {[versions.error, pages.error, tables.error, regions.error].map((error, index) =>
        error ? <ApiErrorView key={index} error={error} /> : null,
      )}
      {pages.data?.items.length === 0 ? <p className="text-sm text-ink-soft">No processed pages returned for this version.</p> : null}
      {regions.data && tables.data && targets.length === 0 ? <p className="text-sm text-ink-soft">No citation targets returned for this page.</p> : null}
      {target ? <p className="break-words text-xs leading-5 text-ink-soft">{provenance} · {target.location} · {target.id}<br />{target.text}</p> : null}
      {version ? <Button variant="quiet" onClick={() => setInspectVersion(inspectVersion === version.id ? "" : version.id)}>Inspect {role} source version</Button> : null}
      {version && inspectVersion === version.id ? <div className="overflow-x-auto"><DocumentViewer key={`${version.id}:${pageId}`} versionId={version.id} workspaceId={ws} initialPageIndex={page?.page_index} /></div> : null}
      <Field label="Source-backed quantity and unit" htmlFor={`reconcile-${role}`}
        hint="Editing clears the selected verification. Only an actual target-bound verification record can verify a value.">
        <input id={`reconcile-${role}`} aria-label={role} value={value?.raw ?? ""}
          disabled={!target} className={FIELD_CONTROL_CLASS}
          onChange={(event) => { if (value && target) onChange({ ...value, raw: event.target.value, verification_id: undefined }); }} />
      </Field>
      {target && value ? <EvidenceValueVerification workspaceId={ws} caseId={caseId} target={{ source_version_id: value.source_version_id, target_type: value.target_type, target_id: value.target_id }}
        initialValue={target.text} label={role} lowConfidence={target.low} disabled={disabled} selectedVerificationId={value.verification_id ?? ""} onAvailability={setVerificationAvailable}
        onSelect={(record) => onChange({ ...value, raw: record?.confirmed_value ?? value.raw, verification_id: record?.id })} /> : null}
      {target && value && claimVersion ? <ExactControlSelection
        inputRole={role} workspaceId={ws} caseId={caseId} claimId={claimId} claimVersionId={claimVersion.id}
        currentVersion={currentVersion} assertion={claimVersion.assertion} citation={value}
        available={verificationAvailable} disabled={disabled} onChanged={onControlChanged} /> : null}
    </fieldset>
  );
}

export default function ReconcilePage() {
  const { workspaceId, caseId } = useCase();
  // A scope change discards drafts, saved selections, and in-flight requests synchronously.
  return <CaseReconciliation key={JSON.stringify([workspaceId, caseId])} ws={workspaceId} caseId={caseId} />;
}

function CaseReconciliation({ ws, caseId }: { ws: string; caseId: string }) {
  const query = `workspace_id=${encodeURIComponent(ws)}`;
  const casePath = `/cases/${encodeURIComponent(caseId)}`;
  const claims = useRead<{ items: Claim[] }>(`${casePath}/claims?${query}`);
  const sources = useRead<{ items: SourceSummary[] }>(`${casePath}/sources?${query}`);
  const [savedReadAttempt, setSavedReadAttempt] = useState(0);
  const saved = useRead<{ items: ComputationResult[] }>(`${casePath}/computations?${query}`, savedReadAttempt);
  const [claimId, setClaimId] = useState("");
  const [claimVersionId, setClaimVersionId] = useState("");
  const claim = claims.data?.items.find((item) => item.id === claimId);
  const claimDetail = useRead<{ versions: ClaimVersion[] }>(claim ? `/claims/${encodeURIComponent(claim.id)}?${query}` : null);
  const [permitted, setPermitted] = useState<Citation | null>(null);
  const [invoiced, setInvoiced] = useState<Citation | null>(null);
  const [created, setCreated] = useState<ComputationResult[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [result, setResult] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [running, setRunning] = useState(false);
  const runController = useRef<AbortController | null>(null);
  useEffect(() => () => {
    runController.current?.abort();
    runController.current = null;
  }, []);

  const computations = [...created, ...(saved.data?.items ?? []).slice().reverse()
    .filter((item) => !created.some((newItem) => newItem.id === item.id))];
  const computation = selectedId === null ? computations[0] : computations.find((item) => item.id === selectedId);
  const versionSelected = Boolean(claim && claimDetail.data?.versions.some((item) => item.id === claimVersionId));
  const selectedVersion = claimDetail.data?.versions.find((item) => item.id === claimVersionId);
  const canRun = Boolean(versionSelected && sources.data &&
    permitted?.raw.trim() && permitted.source_version_id && permitted.target_id &&
    invoiced?.raw.trim() && invoiced.source_version_id && invoiced.target_id);

  function resetDraft() {
    setPermitted(null); setInvoiced(null); setSelectedId(""); setResult(""); setError(null);
  }

  async function run() {
    if (!canRun || runController.current || !permitted || !invoiced) return;
    const controller = new AbortController();
    runController.current = controller;
    setRunning(true); setResult("computing…"); setSelectedId(""); setError(null);
    try {
      const body = await request<ComputationResult>(`${casePath}/computations?${query}`, controller, {
        method: "POST",
        body: {
          recipe_key: RECIPE_KEY, claim_id: claimId, claim_version_id: claimVersionId,
          tolerance: TOLERANCE, assumptions: ASSUMPTIONS,
          inputs: { permitted, invoiced },
        },
      });
      if (runController.current !== controller) return;
      setCreated((items) => [body, ...items]);
      setSelectedId(body.id);
      setResult(`${body.state}: delta ${body.outputs.delta} ${body.outputs.delta_unit}, exceeds=${body.outputs.exceeds_tolerance}`);
    } catch (e) {
      if (runController.current !== controller) return;
      const err = e as ApiError;
      setError(err); setResult(`rejected: ${err.code} ${err.detail}`);
    } finally {
      if (runController.current === controller) {
        runController.current = null; setRunning(false);
      }
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader eyebrow="Evidence tools / Reconciliation" title="Reconciliation"
        description="Select authorized source citations, run the deterministic quantity recipe, and inspect saved computations." />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.45fr)_minmax(19rem,1fr)]">
        <div className="space-y-6">
          <LedgerPanel>
            <PanelHeader eyebrow="01 / Inputs" title="Quantity variance inputs"
              description="Explicitly record and select durable value verifications and an exact controlling target. The backend determines all verification and computation states." />
            <div className="space-y-5 p-5 sm:p-6">
              {claims.loading || sources.loading ? <LoadingState message="Loading case claims and sources…" /> : null}
              {[claims.error, sources.error, claimDetail.error].map((err, index) => err ? <ApiErrorView key={index} error={err} /> : null)}
              <div className="grid gap-5 sm:grid-cols-2">
                <Field label="Claim" htmlFor="reconcile-claim-id">
                  <select id="reconcile-claim-id" aria-label="claim id" value={claimId}
                    disabled={running || !claims.data} className={FIELD_CONTROL_CLASS}
                    onChange={(event) => { setClaimId(event.target.value); setClaimVersionId(""); resetDraft(); }}>
                    <option value="">Select a case claim…</option>
                    {claims.data?.items.map((item) => <option key={item.id} value={item.id}>{item.title} · current version {item.version_no}</option>)}
                  </select>
                </Field>
                <Field label="Claim version" htmlFor="reconcile-claim-version-id">
                  <select id="reconcile-claim-version-id" aria-label="claim version id" value={claimVersionId}
                    disabled={running || !claimDetail.data} className={FIELD_CONTROL_CLASS}
                    onChange={(event) => { setClaimVersionId(event.target.value); resetDraft(); }}>
                    <option value="">{claimDetail.loading ? "Loading claim versions…" : "Select a claim version…"}</option>
                    {claimDetail.data?.versions.map((item) => <option key={item.id} value={item.id}>Version {item.version_no} · {item.id}</option>)}
                  </select>
                </Field>
              </div>
              {claims.data?.items.length === 0 ? <p className="text-sm text-ink-soft">No claims returned for this case.</p> : null}
              {sources.data?.items.length === 0 ? <p className="text-sm text-ink-soft">No sources returned for this case.</p> : null}
              <div className="grid gap-5 lg:grid-cols-2">
                {(["permitted", "invoiced"] as const).map((role) => <CitationInput
                  key={`${claimId}:${claimVersionId}:${role}`} role={role} ws={ws} caseId={caseId} claimId={claimId}
                  claimVersion={selectedVersion} currentVersion={selectedVersion?.version_no === claim?.version_no} sources={sources.data?.items ?? []}
                  value={role === "permitted" ? permitted : invoiced}
                  onChange={role === "permitted" ? setPermitted : setInvoiced}
                  onControlChanged={() => { setCreated([]); setSavedReadAttempt((prev) => prev + 1); }}
                  disabled={running || !versionSelected || !sources.data} />)}
              </div>
            </div>
            <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 px-5 py-4 sm:px-6">
              <Button disabled={!canRun || running} onClick={() => void run()}>Run quantity variance</Button>
              <p className="max-w-md text-xs leading-5 text-ink-soft">The backend recipe remains the authority for normalization, arithmetic, rounding, and control checks.</p>
            </div>
            <div className="border-t border-rule/70 px-5 py-4 sm:px-6">
              <p data-testid="reconcile-message" role="status" aria-live="polite"
                className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft">{result}</p>
              {error ? <div className="mt-4"><ApiErrorView error={error} /></div> : null}
            </div>
          </LedgerPanel>

          <LedgerPanel>
            <PanelHeader eyebrow="02 / Deterministic output" title="Computation result"
              description="Saved results are inspected independently of the new-run inputs above. Provisional results are not approval."
              actions={computation ? <Badge tone={computation.state === "provisional" ? "warning" : "neutral"}>{computation.state}</Badge> : undefined} />
            <div className="space-y-5 p-5 sm:p-6">
              {saved.loading ? <LoadingState message="Loading saved computations…" /> : null}
              {saved.error ? <ApiErrorView error={saved.error} onRetry={() => setSavedReadAttempt((attempt) => attempt + 1)} /> : null}
              {saved.data || created.length > 0 ? <Field label="Saved computation" htmlFor="saved-computation">
                <select id="saved-computation" aria-label="saved computation" className={FIELD_CONTROL_CLASS}
                  disabled={running} value={computation?.id ?? ""} onChange={(event) => setSelectedId(event.target.value)}>
                  <option value="">Select a saved result…</option>
                  {computations.map((item) => <option key={item.id} value={item.id}>
                    {claims.data?.items.find((entry) => entry.id === item.claim_id)?.title ?? item.claim_id} · {item.state} · {item.id}
                  </option>)}
                </select>
              </Field> : null}
              {saved.data && computations.length === 0 ? <p className="text-sm text-ink-soft">No saved computations for this case.</p> : null}
              {computation ? <div data-testid="reconcile-output" className="space-y-4">
                {computation.recorded_state && computation.recorded_state !== computation.state ? <p className="text-sm text-ink-soft">Historical recorded state: {computation.recorded_state}. Current server state: {computation.state}; legacy or stale proof cannot establish completeness.</p> : null}
                {Object.values(computation.inputs).some((input) => !input.verification_id) ? <p className="text-xs text-ink-soft">Legacy / unverified inputs: stored verification flags alone are non-authoritative.</p> : null}
                <div className="grid gap-4 sm:grid-cols-2">
                  <div className="border border-rule/80 bg-paper-deep/20 p-4">
                    <p className="ledger-kicker">State</p>
                    <p className="mt-2 break-words font-display text-2xl text-ink">{computation.state}</p>
                  </div>
                  {computation.outputs.delta !== undefined ? <div className="border border-rule/80 bg-paper-deep/20 p-4">
                    <p className="ledger-kicker">Delta</p>
                    <p data-testid="reconcile-delta" className="mt-2 break-words font-display text-2xl text-ink">{computation.outputs.delta} {computation.outputs.delta_unit}</p>
                  </div> : null}
                </div>
                {computation.outputs.exceeds_tolerance !== undefined ? <p className="font-mono text-sm text-ink">exceeds tolerance: {String(computation.outputs.exceeds_tolerance)}</p> : null}
                <div data-testid="reconcile-provisional-reasons">
                  <p className="ledger-kicker">Provisional reasons</p>
                  <ul className="mt-2 space-y-2 text-sm text-ink">{computation.provisional_reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul>
                </div>
                <div data-testid="reconcile-warnings">
                  <p className="ledger-kicker">Warnings</p>
                  <ul className="mt-2 space-y-2 text-sm text-ink">{computation.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>
                </div>
                {Object.entries(computation.inputs).map(([role, input]) => input.verification_id
                  ? <SavedCitation key={`${computation.id}:${role}`} input={input} role={role} workspaceId={ws} caseId={caseId} />
                  : null)}
                <details>
                  <summary className="cursor-pointer text-sm text-ink">Inspect saved inputs, tolerance, assumptions, and digest</summary>
                  <pre data-testid="reconcile-saved-details" className="mt-3 whitespace-pre-wrap break-all text-xs leading-5 text-ink-soft">{JSON.stringify(computation, null, 2)}</pre>
                </details>
              </div> : <p className="text-sm leading-6 text-ink-soft">{error ? "No computation output was returned." : running ? "Computation in progress." : "Select a saved computation or run the recipe to inspect output."}</p>}
            </div>
          </LedgerPanel>
        </div>

        <aside className="space-y-6">
          <LedgerPanel>
            <PanelHeader eyebrow="03 / Recipe context" title="New-run assumptions and tolerance" />
            <dl data-testid="reconcile-tolerance" className="space-y-4 p-5 sm:p-6">
              <div><dt className="ledger-kicker">Recipe key</dt><dd className="mt-1 break-all font-mono text-[0.68rem] text-ink">{RECIPE_KEY}</dd></div>
              <div><dt className="ledger-kicker">Tolerance</dt><dd className="mt-1 text-sm leading-6 text-ink">absolute {TOLERANCE.absolute}</dd></div>
              <div><dt className="ledger-kicker">Precedence</dt><dd className="mt-1 font-mono text-[0.68rem] text-ink">{TOLERANCE.precedence}</dd></div>
              <div><dt className="ledger-kicker">Rounding</dt><dd className="mt-1 font-mono text-[0.68rem] text-ink">{TOLERANCE.rounding}</dd></div>
              <div className="border-t border-rule/70 pt-4">
                <dt className="ledger-kicker">Assumptions</dt>
                <dd data-testid="reconcile-assumptions" className="mt-2"><ul className="space-y-2 text-sm leading-6 text-ink">
                  {ASSUMPTIONS.map((assumption) => <li key={assumption} className="border-l border-rule pl-3">{assumption}</li>)}
                </ul></dd>
              </div>
            </dl>
          </LedgerPanel>
          <LedgerPanel>
            <PanelHeader eyebrow="04 / Provenance" title="New-run citation provenance" />
            <div data-testid="reconcile-provenance" className="space-y-4 p-5 sm:p-6">
              {(["permitted", "invoiced"] as const).map((role) => {
                const input = role === "permitted" ? permitted : invoiced;
                return <div key={role} className="space-y-2 break-words text-xs leading-5 text-ink-soft">
                  <p className="ledger-kicker">{role}</p>
                  {input ? <dl>
                    <dt>Source version</dt><dd>{input.source_version_id}</dd>
                    <dt>Target type / ID</dt><dd>{input.target_type} / {input.target_id}</dd>
                    <dt>Verification proof</dt><dd>{input.verification_id ? `Selected durable record ${input.verification_id}; server revalidates on run` : "extracted_unverified — no durable verification selected"}</dd>
                  </dl> : <p>No citation selected.</p>}
                </div>;
              })}
              <p className="border-t border-rule/70 pt-4 text-xs leading-5 text-ink-soft">Citation selection does not verify an extraction or approve a controlling source. Review and control gates remain with the backend.</p>
            </div>
          </LedgerPanel>
        </aside>
      </div>
    </div>
  );
}

function SavedCitation({ input, role, workspaceId, caseId }: {
  input: Citation;
  role: string;
  workspaceId: string;
  caseId: string;
}) {
  const [open, setOpen] = useState(false);
  const query = new URLSearchParams({
    workspace_id: workspaceId,
    source_version_id: input.source_version_id,
    target_type: input.target_type,
    target_id: input.target_id,
  });
  const path = `/cases/${encodeURIComponent(caseId)}/evidence-verifications?${query}`;
  const proof = useRead<{ items: ValueVerification[] }>(open ? path : null);
  const record = proof.data?.items.find((item) =>
    item.id === input.verification_id &&
    item.source_version_id === input.source_version_id &&
    item.target_type === input.target_type && item.target_id === input.target_id
  );
  return <div className="text-xs text-ink-soft">
    <Button variant="quiet" onClick={() => setOpen(!open)} aria-expanded={open}>
      {open ? "Hide" : "Inspect"} {role} citation
    </Button>
    {open && proof.loading ? <LoadingState message="Loading citation…" /> : null}
    {open && proof.error ? <ApiErrorView error={proof.error} /> : null}
    {open && proof.data && !record ? <p>Citation record unavailable.</p> : null}
    {open && record ? <>
      <p>{record.current ? "Current verification" : "Historical verification"} · {record.source_version_id}</p>
      {record.text_span ? <VerifiedSpan record={record} /> : <p>{record.confirmed_value}</p>}
    </> : null}
  </div>;
}
