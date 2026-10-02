"use client";

/* T6 export / redaction workspace (frontend vertical slice).
 *
 * Reviewer-facing export flow over the real Phase 11 endpoints. The backend
 * owns every rule: claim eligibility, disclosure approval, readiness gates
 * at build time, redaction approval, signing, and verification. This UI only
 * renders backend-reported state and issues explicit human-initiated
 * commands. It never recreates readiness logic, never implies that
 * verification proves the truth of a claim, and never fabricates missing
 * package fields.
 *
 * Real contracts used (apps/api/routers_export.py — no invented endpoints):
 * - GET /cases/{id}/redactions, POST /cases/{id}/redactions/detect,
 *   POST /cases/{id}/redactions/custom {target_type, target_id, literal},
 *   POST /redactions/{id}/approve (approve-only; no reject endpoint exists)
 * - POST /claims/{id}/exports/request {supersedes_package_id?} -> package DTO
 * - GET /cases/{id}/exports -> package DTOs
 *   {id, claim_id, profile, status, error_code, requested_by, approved_by,
 *    snapshot_digest, manifest_digest, package_hash, signature,
 *    supersedes_package_id}
 * - POST /exports/{id}/approve {reason (required)}
 * - POST /exports/{id}/build -> DTO (status ready/failed + error_code)
 * - GET /exports/{id}/download -> zip bytes (ready packages only)
 * - POST /exports/verify (raw zip bytes) -> {ok, checks, errors, warnings,
 *   disclaimer: "verification attests integrity, never claim truth"}
 * Supporting read-only signals (labelled as such, never treated as the
 * export verdict): GET /claims/{id}, GET /claims/{id}/readiness/full,
 * GET /claims/{id}/disputes, GET /claims/{id}/alternatives.
 * Retraction is intentionally NOT wired: packages with status retracted or
 * superseded are displayed, but no retract action is offered in this slice.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

/** Backend package states (domain/export_pkg.py EXPORT_STATES). */
const PACKAGE_STATUSES = ["requested", "building", "failed", "ready", "superseded", "retracted"] as const;

interface ClaimDto {
  id: string;
  title: string;
  state: string;
  version_no: number;
}

interface RedactionDto {
  id: string;
  target_type: string;
  target_id: string;
  pattern: string;
  status: string;
  approved_by?: string | null;
}

interface PackageDto {
  id: string;
  claim_id: string;
  profile: string;
  status: string;
  error_code?: string | null;
  requested_by?: string | null;
  approved_by?: string | null;
  snapshot_digest?: string | null;
  manifest_digest?: string | null;
  package_hash?: string | null;
  signature?: Record<string, unknown> | null;
  supersedes_package_id?: string | null;
}

interface VerifyCheck {
  name: string;
  pass: boolean;
  detail?: string;
}

interface VerifyResult {
  ok: boolean;
  checks: VerifyCheck[];
  errors: string[];
  warnings: string[];
  disclaimer: string;
}

interface DisputeDto {
  id: string;
  statement: string;
  status: string;
}

interface AlternativeDto {
  id: string;
  text: string;
  status: string;
}

function shortId(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id;
}

function renderScalar(value: unknown): string {
  if (value === null || value === undefined) return "not supplied";
  if (typeof value === "string") return value === "" ? "not supplied" : value;
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export default function ExportPage() {
  const { workspaceId: ws, caseId } = useCase();

  // Claim context for the readiness panel.
  const [claimInput, setClaimInput] = useState("");
  const [claimId, setClaimId] = useState("");
  const [claim, setClaim] = useState<ClaimDto | null>(null);
  const [gates, setGates] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
  const [openDisputes, setOpenDisputes] = useState<DisputeDto[]>([]);
  const [undecidedAlternatives, setUndecidedAlternatives] = useState<AlternativeDto[]>([]);
  const [contextLoading, setContextLoading] = useState(false);
  const [contextError, setContextError] = useState<ApiError | null>(null);

  // Case-scoped lists.
  const [redactions, setRedactions] = useState<RedactionDto[]>([]);
  const [redactionsLoading, setRedactionsLoading] = useState(true);
  const [redactionsError, setRedactionsError] = useState<ApiError | null>(null);
  const [packages, setPackages] = useState<PackageDto[]>([]);
  const [packagesLoading, setPackagesLoading] = useState(true);
  const [packagesError, setPackagesError] = useState<ApiError | null>(null);

  // Request form.
  const [supersedes, setSupersedes] = useState("");
  const [requestMessage, setRequestMessage] = useState("");
  const [requestError, setRequestError] = useState<ApiError | null>(null);
  const [requesting, setRequesting] = useState(false);
  const requestingRef = useRef(false);

  // Redaction detect/custom forms.
  const [detectMessage, setDetectMessage] = useState("");
  const [detectError, setDetectError] = useState<ApiError | null>(null);
  const [detecting, setDetecting] = useState(false);
  const detectingRef = useRef(false);
  const [customTargetType, setCustomTargetType] = useState("region");
  const [customTargetId, setCustomTargetId] = useState("");
  const [customLiteral, setCustomLiteral] = useState("");
  const [customMessage, setCustomMessage] = useState("");
  const [customError, setCustomError] = useState<ApiError | null>(null);
  const [customBusy, setCustomBusy] = useState(false);
  const customBusyRef = useRef(false);

  const caseIdRef = useRef(caseId);
  // Independent sequences per stream: packages, redactions, and claim
  // context refresh concurrently (especially on mount), so sharing one
  // counter would make the first response to resolve look stale and drop
  // it. Each stream guards only against its own superseding requests.
  const packagesSeq = useRef(0);
  const redactionsSeq = useRef(0);
  const contextSeq = useRef(0);

  const refreshPackages = useCallback(async () => {
    const myCase = caseId;
    const my = (packagesSeq.current += 1);
    setPackagesLoading(true);
    setPackagesError(null);
    try {
      const body = await apiFetch<{ items: PackageDto[] }>(
        `/cases/${caseId}/exports?workspace_id=${ws}`,
      );
      if (my !== packagesSeq.current || myCase !== caseIdRef.current) return;
      setPackages(body.items);
    } catch (e) {
      if (my !== packagesSeq.current || myCase !== caseIdRef.current) return;
      setPackagesError(e as ApiError);
    } finally {
      if (my === packagesSeq.current && myCase === caseIdRef.current) setPackagesLoading(false);
    }
  }, [ws, caseId]);

  const refreshRedactions = useCallback(async () => {
    const myCase = caseId;
    const my = (redactionsSeq.current += 1);
    setRedactionsLoading(true);
    setRedactionsError(null);
    try {
      const body = await apiFetch<{ items: RedactionDto[] }>(
        `/cases/${caseId}/redactions?workspace_id=${ws}`,
      );
      if (my !== redactionsSeq.current || myCase !== caseIdRef.current) return;
      setRedactions(body.items);
    } catch (e) {
      if (my !== redactionsSeq.current || myCase !== caseIdRef.current) return;
      setRedactionsError(e as ApiError);
    } finally {
      if (my === redactionsSeq.current && myCase === caseIdRef.current) setRedactionsLoading(false);
    }
  }, [ws, caseId]);

  const loadClaimContext = useCallback(
    async (id: string) => {
      const myCase = caseId;
      const my = (contextSeq.current += 1);
      setContextLoading(true);
      setContextError(null);
      try {
        const [detail, full, dsps, alts] = await Promise.all([
          apiFetch<ClaimDto>(`/claims/${id}?workspace_id=${ws}`),
          apiFetch<{ unmet_gates: string[]; ready: boolean }>(
            `/claims/${id}/readiness/full?workspace_id=${ws}&case_id=${caseId}`,
          ),
          apiFetch<{ items: DisputeDto[] }>(
            `/claims/${id}/disputes?workspace_id=${ws}&case_id=${caseId}`,
          ),
          apiFetch<{ items: AlternativeDto[] }>(
            `/claims/${id}/alternatives?workspace_id=${ws}&case_id=${caseId}`,
          ),
        ]);
        if (my !== contextSeq.current || myCase !== caseIdRef.current) return;
        setClaim(detail);
        setGates(full.unmet_gates);
        setReady(full.ready);
        setOpenDisputes(dsps.items.filter((d) => d.status === "open"));
        setUndecidedAlternatives(alts.items.filter((a) => a.status === "proposed" || a.status === "under_review"));
      } catch (e) {
        if (my !== contextSeq.current || myCase !== caseIdRef.current) return;
        setContextError(e as ApiError);
        setClaim(null);
      } finally {
        if (my === contextSeq.current && myCase === caseIdRef.current) setContextLoading(false);
      }
    },
    [ws, caseId],
  );

  useEffect(() => {
    caseIdRef.current = caseId;
    setPackages([]);
    setRedactions([]);
    setClaim(null);
    setClaimId("");
    setClaimInput("");
    void refreshPackages();
    void refreshRedactions();
  }, [refreshPackages, refreshRedactions]);

  function openClaim(id: string): void {
    const trimmed = id.trim();
    if (!trimmed) return;
    setClaimId(trimmed);
    void loadClaimContext(trimmed);
  }

  async function requestExport(): Promise<void> {
    if (!claimId || requestingRef.current) return;
    requestingRef.current = true;
    setRequesting(true);
    setRequestError(null);
    setRequestMessage("");
    try {
      const body = await apiFetch<PackageDto>(
        `/claims/${claimId}/exports/request?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { supersedes_package_id: supersedes } },
      );
      setRequestMessage(`requested export ${shortId(body.id)} (profile ${body.profile}, status ${body.status})`);
      await refreshPackages();
    } catch (e) {
      setRequestError(e as ApiError);
    } finally {
      setRequesting(false);
      requestingRef.current = false;
    }
  }

  async function detectRedactions(): Promise<void> {
    if (detectingRef.current) return;
    detectingRef.current = true;
    setDetecting(true);
    setDetectError(null);
    setDetectMessage("");
    try {
      const body = await apiFetch<{ items: { id: string }[] }>(
        `/cases/${caseId}/redactions/detect?workspace_id=${ws}`,
        { method: "POST" },
      );
      setDetectMessage(`detector proposed ${body.items.length} redaction(s)`);
      await refreshRedactions();
    } catch (e) {
      setDetectError(e as ApiError);
    } finally {
      setDetecting(false);
      detectingRef.current = false;
    }
  }

  async function proposeCustom(): Promise<void> {
    if (customBusyRef.current) return;
    customBusyRef.current = true;
    setCustomBusy(true);
    setCustomError(null);
    setCustomMessage("");
    try {
      const body = await apiFetch<{ id: string; status: string }>(
        `/cases/${caseId}/redactions/custom?workspace_id=${ws}`,
        {
          method: "POST",
          body: { target_type: customTargetType, target_id: customTargetId, literal: customLiteral },
        },
      );
      setCustomTargetId("");
      setCustomLiteral("");
      setCustomMessage(`proposed redaction ${shortId(body.id)} (${body.status})`);
      await refreshRedactions();
    } catch (e) {
      setCustomError(e as ApiError);
    } finally {
      setCustomBusy(false);
      customBusyRef.current = false;
    }
  }

  const proposedRedactions = redactions.filter((r) => r.status === "proposed");

  return (
    <main>
      <h1>Export package</h1>
      <p data-testid="export-invariant">
        Export is consequential: approval, disclosure, and integrity are decided by the backend.
        Verification below attests package integrity only — never the truth of any claim.
      </p>

      <section aria-label="Claim context">
        <h2>Claim context</h2>
        <input
          aria-label="claim id"
          placeholder="claim id"
          value={claimInput}
          onChange={(e) => setClaimInput(e.target.value)}
          data-testid="export-claim-id"
        />{" "}
        <button onClick={() => openClaim(claimInput)} data-testid="export-load-claim">
          Load claim
        </button>
        {contextLoading ? <LoadingState message="Loading claim context…" /> : null}
        {contextError ? <ApiErrorView error={contextError} /> : null}
        {claim ? (
          <div data-testid="export-claim">
            <p data-testid="export-claim-title">{claim.title}</p>
            <p data-testid="export-claim-meta">
              state: {claim.state} · version {claim.version_no}
            </p>
          </div>
        ) : null}
      </section>

      {claim ? (
        <section aria-label="Export readiness">
          <h2>Export readiness</h2>
          <p data-testid="export-ready-state">
            {ready ? "ready for challenge review" : "blocked — see supporting signals below"}
          </p>
          <p>
            These signals come from existing backend endpoints. They are <em>not</em> the export
            verdict: only the request/build responses decide whether export proceeds.
          </p>
          {gates.length > 0 ? (
            <div>
              <h3>Readiness gates (backend-reported)</h3>
              <ul>
                {gates.map((g) => (
                  <li key={g} data-testid="export-gate">
                    {g}
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p data-testid="export-gates-clear">No unmet readiness gates reported.</p>
          )}
          <p data-testid="export-open-disputes">
            Open disputes: {openDisputes.length}
            {openDisputes.map((d) => ` — ${d.statement}`).join("")}
          </p>
          <p data-testid="export-undecided-alternatives">
            Undecided alternatives: {undecidedAlternatives.length}
          </p>
          <p data-testid="export-proposed-redactions">
            Proposed (unapproved) redactions in this case: {proposedRedactions.length}
          </p>
        </section>
      ) : null}

      <section aria-label="Redactions">
        <h2>Redactions</h2>
        {redactionsLoading ? <LoadingState message="Loading redactions…" /> : null}
        {redactionsError ? <ApiErrorView error={redactionsError} /> : null}
        <button onClick={() => void detectRedactions()} disabled={detecting} data-testid="redaction-detect">
          Run detector
        </button>
        {detectMessage ? <p data-testid="redaction-detect-message">{detectMessage}</p> : null}
        {detectError ? <ApiErrorView error={detectError} /> : null}
        {!redactionsLoading && !redactionsError && redactions.length === 0 ? (
          <p data-testid="redactions-empty">No redaction proposals in this case.</p>
        ) : null}
        <ul>
          {redactions.map((r) => (
            <RedactionRow
              key={r.id}
              redaction={r}
              ws={ws}
              caseId={caseId}
              onMutated={refreshRedactions}
            />
          ))}
        </ul>
        <h3>Propose custom redaction</h3>
        <label>
          Target type{" "}
          <input
            aria-label="custom redaction target type"
            value={customTargetType}
            onChange={(e) => setCustomTargetType(e.target.value)}
            data-testid="redaction-target-type"
          />
        </label>{" "}
        <label>
          Target id{" "}
          <input
            aria-label="custom redaction target id"
            value={customTargetId}
            onChange={(e) => setCustomTargetId(e.target.value)}
            data-testid="redaction-target-id"
          />
        </label>{" "}
        <label>
          Literal{" "}
          <input
            aria-label="custom redaction literal"
            value={customLiteral}
            onChange={(e) => setCustomLiteral(e.target.value)}
            data-testid="redaction-literal"
          />
        </label>{" "}
        <button onClick={() => void proposeCustom()} disabled={customBusy} data-testid="redaction-custom-add">
          Propose redaction
        </button>
        {customMessage ? <p data-testid="redaction-custom-message">{customMessage}</p> : null}
        {customError ? <ApiErrorView error={customError} /> : null}
      </section>

      <section aria-label="Export packages">
        <h2>Export packages</h2>
        <label>
          Supersedes package (optional){" "}
          <input
            aria-label="supersedes package id"
            placeholder="package id"
            value={supersedes}
            onChange={(e) => setSupersedes(e.target.value)}
            data-testid="export-supersedes"
          />
        </label>{" "}
        <button onClick={() => void requestExport()} disabled={requesting || !claimId} data-testid="export-request">
          Request export
        </button>
        {requestMessage ? <p data-testid="export-message">{requestMessage}</p> : null}
        {requestError ? <ApiErrorView error={requestError} /> : null}
        {packagesLoading ? <LoadingState message="Loading export packages…" /> : null}
        {packagesError ? <ApiErrorView error={packagesError} /> : null}
        {!packagesLoading && !packagesError && packages.length === 0 ? (
          <p data-testid="packages-empty">No export packages in this case yet.</p>
        ) : null}
        <ul>
          {packages.map((pkg) => (
            <PackageRow
              key={pkg.id}
              pkg={pkg}
              ws={ws}
              caseId={caseId}
              onMutated={refreshPackages}
            />
          ))}
        </ul>
      </section>
    </main>
  );
}

function RedactionRow({
  redaction,
  ws,
  caseId,
  onMutated,
}: {
  redaction: RedactionDto;
  ws: string;
  caseId: string;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);

  async function approve(): Promise<void> {
    if (busyRef.current) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      // No reject endpoint exists: proposals are approved, or left proposed.
      const body = await apiFetch<{ id: string; status: string }>(
        `/redactions/${redaction.id}/approve?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST" },
      );
      await onMutated();
      setMessage(`redaction ${body.status}`);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
      busyRef.current = false;
    }
  }

  return (
    <li data-testid={`redaction-${redaction.id}`}>
      <p data-testid={`redaction-status-${redaction.id}`}>
        {redaction.status}: {redaction.target_type}:{shortId(redaction.target_id)} · pattern: {redaction.pattern}
        {redaction.approved_by ? ` · approved by ${redaction.approved_by}` : ""}
      </p>
      {redaction.status === "proposed" ? (
        <button onClick={() => void approve()} disabled={busy} data-testid={`redaction-approve-${redaction.id}`}>
          Approve redaction
        </button>
      ) : null}
      {message ? <p data-testid={`redaction-message-${redaction.id}`}>{message}</p> : null}
      {error ? <ApiErrorView error={error} /> : null}
    </li>
  );
}

function PackageRow({
  pkg,
  ws,
  caseId,
  onMutated,
}: {
  pkg: PackageDto;
  ws: string;
  caseId: string;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [approveReason, setApproveReason] = useState("");
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [verification, setVerification] = useState<VerifyResult | null>(null);
  const [verifying, setVerifying] = useState(false);

  async function guard<T>(work: () => Promise<T>): Promise<T | null> {
    if (busyRef.current) return null;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      return await work();
    } catch (e) {
      setError(e as ApiError);
      return null;
    } finally {
      setBusy(false);
      busyRef.current = false;
    }
  }

  async function approve(): Promise<void> {
    const body = await guard(() =>
      apiFetch<PackageDto>(`/exports/${pkg.id}/approve?workspace_id=${ws}&case_id=${caseId}`, {
        method: "POST",
        body: { reason: approveReason },
      }),
    );
    if (!body) return;
    setApproveReason("");
    await onMutated();
    // Set after the authoritative refresh so the outcome survives it.
    setMessage(`package ${body.status}`);
  }

  async function build(): Promise<void> {
    const body = await guard(() =>
      apiFetch<PackageDto>(`/exports/${pkg.id}/build?workspace_id=${ws}&case_id=${caseId}`, {
        method: "POST",
      }),
    );
    if (!body) return;
    await onMutated();
    // The server's package status is the verdict — never claim more.
    setMessage(
      body.status === "ready"
        ? `build ${body.status}`
        : `build ${body.status}${body.error_code ? ` (${body.error_code})` : ""}`,
    );
  }

  async function downloadAndVerify(): Promise<void> {
    const bytes = await guard(() =>
      apiFetch<ArrayBuffer>(`/exports/${pkg.id}/download?workspace_id=${ws}&case_id=${caseId}`, {
        raw: "arrayBuffer",
      }),
    );
    if (!bytes) return;
    // Authorized download through the backend flow only: the bytes come from
    // the backend response, never from an embedded storage URL. The file-save
    // trigger is best-effort (absent in non-browser environments); the
    // authoritative verification below always runs against these bytes.
    let objectUrl: string | null = null;
    try {
      const blob = new Blob([bytes], { type: "application/zip" });
      objectUrl = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = `${pkg.id}.zip`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
    } catch {
      // No file-save trigger available; continue to verification.
    }
    setVerifying(true);
    try {
      const result = await apiFetch<VerifyResult>(`/exports/verify?workspace_id=${ws}`, {
        method: "POST",
        headers: { "Content-Type": "application/zip" },
        body: bytes,
      });
      setVerification(result);
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setVerifying(false);
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    }
  }

  const signature = pkg.signature && typeof pkg.signature === "object" ? pkg.signature : null;

  return (
    <li data-testid={`package-${pkg.id}`} aria-label={`Export package ${pkg.id}`}>
      <p>
        <strong data-testid={`package-status-${pkg.id}`}>{pkg.status}</strong> · profile: {pkg.profile} ·
        claim: {shortId(pkg.claim_id)}
        {pkg.error_code ? (
          <span data-testid={`package-error-${pkg.id}`}> · build error: {pkg.error_code}</span>
        ) : null}
      </p>
      <dl data-testid={`package-provenance-${pkg.id}`}>
        <dt>Requested by</dt>
        <dd>{renderScalar(pkg.requested_by)}</dd>
        <dt>Approved by</dt>
        <dd>{renderScalar(pkg.approved_by)}</dd>
        <dt>Snapshot digest</dt>
        <dd>{renderScalar(pkg.snapshot_digest)}</dd>
        <dt>Manifest digest</dt>
        <dd>{renderScalar(pkg.manifest_digest)}</dd>
        <dt>Package hash</dt>
        <dd>{renderScalar(pkg.package_hash)}</dd>
        <dt>Signature</dt>
        <dd>
          {signature
            ? Object.entries(signature)
                .map(([k, v]) => `${k}: ${renderScalar(v)}`)
                .join(" · ")
            : "not supplied"}
        </dd>
        <dt>Supersedes</dt>
        <dd>{pkg.supersedes_package_id ? shortId(pkg.supersedes_package_id) : "—"}</dd>
      </dl>
      {pkg.status === "requested" ? (
        <div>
          <label>
            Approval reason{" "}
            <input
              aria-label={`approval reason for ${pkg.id}`}
              value={approveReason}
              onChange={(e) => setApproveReason(e.target.value)}
              data-testid={`package-approve-reason-${pkg.id}`}
            />
          </label>{" "}
          <button onClick={() => void approve()} disabled={busy} data-testid={`package-approve-${pkg.id}`}>
            Approve disclosure
          </button>{" "}
          <button onClick={() => void build()} disabled={busy} data-testid={`package-build-${pkg.id}`}>
            Build
          </button>
        </div>
      ) : null}
      {pkg.status === "ready" ? (
        <div>
          <button onClick={() => void downloadAndVerify()} disabled={busy} data-testid={`package-download-${pkg.id}`}>
            Download + verify
          </button>{" "}
          {verifying ? <p data-testid={`package-verifying-${pkg.id}`}>Verifying package…</p> : null}
        </div>
      ) : null}
      {message ? <p data-testid={`package-message-${pkg.id}`}>{message}</p> : null}
      {error ? <ApiErrorView error={error} /> : null}
      {verification ? (
        <div data-testid={`package-verification-${pkg.id}`} aria-label="Package verification result">
          <p data-testid={`package-verdict-${pkg.id}`}>
            {verification.ok
              ? "Integrity holds for this package."
              : `Integrity check failed: ${verification.errors.join("; ")}`}
          </p>
          <ul>
            {verification.checks.map((c) => (
              <li key={c.name} data-testid={`package-check-${pkg.id}-${c.name}`}>
                {c.name}: {c.pass ? "pass" : "FAIL"}
                {c.detail ? ` — ${c.detail}` : ""}
              </li>
            ))}
          </ul>
          {verification.warnings.length > 0 ? <p>warnings: {verification.warnings.join("; ")}</p> : null}
          <p data-testid={`package-disclaimer-${pkg.id}`}>
            {verification.disclaimer} — integrity verification says nothing about whether any claim is true.
          </p>
        </div>
      ) : null}
    </li>
  );
}
