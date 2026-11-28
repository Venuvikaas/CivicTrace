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
 *   POST /cases/{id}/redactions/custom {target_type, target_id, literal, reason},
 *   POST /redactions/{id}/approve {reason} (approve-only)
 * - GET /claims/{id}/disclosure-inventory?workspace_id&case_id (v2 fields)
 * - POST /claims/{id}/exports/request {supersedes_package_id?} -> package DTO
 * - GET /cases/{id}/exports -> package DTOs
 *   {id, claim_id, profile, status, error_code, requested_by, approved_by,
 *    snapshot_digest, manifest_digest, package_hash, signature,
 *    supersedes_package_id, disclosure_current, disclosure_problems}
 * - POST /exports/{id}/approve {reason (required)}
 * - POST /exports/{id}/build -> DTO (status ready/failed + error_code)
 * - GET /exports/{id}/download -> zip bytes (current signed v2 disclosure only)
 * - POST /exports/verify (raw zip bytes) -> {ok, status, trusted, signer, checks, errors, warnings,
 *   disclaimer: "verification attests integrity, never claim truth"}
 * Supporting read-only signals (labelled as such, never treated as the
 * export verdict): GET /claims/{id}, GET /claims/{id}/readiness/full,
 * GET /claims/{id}/disputes, GET /claims/{id}/alternatives.
 * Retraction is intentionally NOT wired: packages with status retracted or
 * superseded are displayed, but no retract action is offered in this slice.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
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

const PACKAGE_STATUS_TONES: Record<string, BadgeTone> = {
  requested: "accent",
  building: "accent",
  failed: "danger",
  ready: "success",
  superseded: "neutral",
  retracted: "danger",
};

const REDACTION_STATUS_TONES: Record<string, BadgeTone> = {
  proposed: "warning",
  approved: "success",
};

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
  current?: boolean;
  unmet_reason?: string | null;
}

interface DisclosureField {
  field_id: string;
  path: string;
  value: unknown;
  redactable: boolean;
  content_digest: string;
}

interface DisclosureInventory {
  schema: "disclosure-inventory-v2";
  policy: "whole-field-redaction-v2";
  fields: DisclosureField[];
  excluded: string[];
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
  disclosure_current?: boolean;
  disclosure_problems?: string[];
}

interface VerifyCheck {
  name: string;
  pass: boolean;
  detail?: string;
}

interface VerifyResult {
  ok: boolean;
  status: "cryptographically_consistent" | "trusted_signer" | "invalid";
  trusted: boolean;
  signer: { signer_id: string; key_id: string; fingerprint: string } | null;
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

const RECIPIENT_MAX_BYTES = 16 * 1024 * 1024;

function isVerifyResult(value: unknown): value is VerifyResult {
  if (!value || typeof value !== "object") return false;
  const result = value as VerifyResult;
  return typeof result.ok === "boolean" && typeof result.trusted === "boolean"
    && ["cryptographically_consistent", "trusted_signer", "invalid"].includes(result.status)
    && Array.isArray(result.checks) && result.checks.every((check) => check
      && typeof check.name === "string" && typeof check.pass === "boolean"
      && (check.detail === undefined || typeof check.detail === "string"))
    && Array.isArray(result.errors) && result.errors.every((error) => typeof error === "string")
    && Array.isArray(result.warnings) && result.warnings.every((warning) => typeof warning === "string")
    && typeof result.disclaimer === "string"
    && (result.signer === null || (typeof result.signer === "object" && result.signer !== null
      && [result.signer.signer_id, result.signer.key_id, result.signer.fingerprint]
        .every((field) => typeof field === "string")));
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
  const [inventory, setInventory] = useState<DisclosureInventory | null>(null);
  const [inventoryLoading, setInventoryLoading] = useState(false);
  const [inventoryError, setInventoryError] = useState<ApiError | null>(null);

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
  const [customReason, setCustomReason] = useState("");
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
  const inventorySeq = useRef(0);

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

  const loadInventory = useCallback(async (id: string) => {
    const myCase = caseId;
    const my = (inventorySeq.current += 1);
    setInventory(null);
    setInventoryLoading(true);
    setInventoryError(null);
    setCustomTargetId("");
    setCustomLiteral("");
    setCustomReason("");
    setCustomError(null);
    try {
      const body = await apiFetch<DisclosureInventory>(
        `/claims/${id}/disclosure-inventory?workspace_id=${ws}&case_id=${caseId}`,
      );
      if (my !== inventorySeq.current || myCase !== caseIdRef.current) return;
      if (!body || body.schema !== "disclosure-inventory-v2" || body.policy !== "whole-field-redaction-v2"
        || !Array.isArray(body.fields) || !Array.isArray(body.excluded)
        || !body.excluded.every((item) => typeof item === "string")
        || !body.fields.every((field) => field && typeof field.field_id === "string" && field.field_id
          && typeof field.path === "string" && typeof field.redactable === "boolean"
          && typeof field.content_digest === "string" && field.content_digest && "value" in field)
        || new Set(body.fields.map((field) => field.field_id)).size !== body.fields.length) {
        throw new ApiError({ status: 422, code: "unsupported_disclosure_inventory",
          detail: "A supported v2 disclosure inventory is required for exact field redaction." });
      }
      setInventory(body);
    } catch (e) {
      if (my !== inventorySeq.current || myCase !== caseIdRef.current) return;
      setInventoryError(e as ApiError);
    } finally {
      if (my === inventorySeq.current && myCase === caseIdRef.current) setInventoryLoading(false);
    }
  }, [ws, caseId]);

  useEffect(() => {
    caseIdRef.current = caseId;
    contextSeq.current += 1;
    inventorySeq.current += 1;
    // Intentional synchronous scope reset: never retain prior-case disclosure
    // data/selection while sequence-guarded requests load the new case.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setPackages([]);
    setRedactions([]);
    setClaim(null);
    setClaimId("");
    setClaimInput("");
    setInventory(null);
    setInventoryError(null);
    setInventoryLoading(false);
    setContextError(null);
    setContextLoading(false);
    setCustomTargetId("");
    setCustomLiteral("");
    setCustomReason("");
    setCustomMessage("");
    setCustomError(null);
    void refreshPackages();
    void refreshRedactions();
  }, [caseId, refreshPackages, refreshRedactions]);

  function openClaim(id: string): void {
    const trimmed = id.trim();
    if (!trimmed) return;
    setClaimId(trimmed);
    setClaim(null);
    setCustomMessage("");
    void loadClaimContext(trimmed);
    void loadInventory(trimmed);
  }

  async function refreshDisclosure(): Promise<void> {
    await Promise.all([refreshRedactions(), refreshPackages()]);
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
      await refreshDisclosure();
    } catch (e) {
      setDetectError(e as ApiError);
    } finally {
      setDetecting(false);
      detectingRef.current = false;
    }
  }

  async function proposeCustom(): Promise<void> {
    if (customBusyRef.current || !canProposeCustom) return;
    customBusyRef.current = true;
    setCustomBusy(true);
    setCustomError(null);
    setCustomMessage("");
    try {
      const body = await apiFetch<{ id: string; status: string }>(
        `/cases/${caseId}/redactions/custom?workspace_id=${ws}`,
        {
          method: "POST",
          body: { target_type: customTargetType, target_id: customTargetId.trim(), literal: customLiteral, reason: customReason.trim() },
        },
      );
      setCustomTargetId("");
      setCustomLiteral("");
      setCustomReason("");
      setCustomMessage(`proposed redaction ${shortId(body.id)} (${body.status})`);
      await refreshDisclosure();
    } catch (e) {
      setCustomError(e as ApiError);
    } finally {
      setCustomBusy(false);
      customBusyRef.current = false;
    }
  }

  const proposedRedactions = redactions.filter((r) => r.status === "proposed");
  const staleRedactions = redactions.filter((r) => r.status === "approved" && r.current !== true);
  const selectedField = inventory?.fields.find((field) => field.field_id === customTargetId);
  const canProposeCustom = ["region", "table_cell", "field"].includes(customTargetType)
    && Boolean(customTargetId.trim() && customLiteral.trim() && customReason.trim())
    && (customTargetType !== "field" || (!inventoryLoading && !inventoryError && selectedField?.redactable === true));

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Case workspace / Export"
        title="Export package"
        description="Review redactions, request and approve disclosure, build the package, and verify integrity through the backend workflow."
        actions={<Badge tone="accent">Integrity only</Badge>}
      />

      <p
        data-testid="export-invariant"
        className="border-y border-rule/70 py-3 text-sm leading-6 text-ink-soft"
      >
        Export is consequential: approval, disclosure, and integrity are decided by the backend.
        Verification attests package integrity only — never the truth of any claim.
      </p>

      <section data-testid="export-audit-limitations" className="border border-stamp/40 bg-stamp/10 p-4 text-sm leading-6">
        <strong>Disclosure and signer trust.</strong> Pending or stale redactions and stale current
        review block disclosure. Historical packages without current v2 disclosure metadata cannot
        be downloaded. Cryptographic consistency alone does not establish signer identity;
        signer trust is configured externally by the operator, never from package keys or UI flags.
        {" "}<Link href={`/cases/${caseId}/sources`} className="underline">Browse sources</Link>
        {" "}for manual inspection, including when the disclosure schema is unavailable.
      </section>

      <LedgerPanel aria-label="Claim context">
        <PanelHeader
          eyebrow="01 / Claim context"
          title="Load the claim"
          description="Readiness and supporting signals are read-only. Only the backend request and build responses decide whether export proceeds."
        />
        <div className="p-5 sm:p-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
            <Field label="Claim ID" htmlFor="export-claim-id-input" className="w-full sm:max-w-md">
              <input
                id="export-claim-id-input"
                aria-label="claim id"
                placeholder="claim id"
                value={claimInput}
                onChange={(e) => setClaimInput(e.target.value)}
                data-testid="export-claim-id"
                className={FIELD_CONTROL_CLASS}
              />
            </Field>
            <Button onClick={() => openClaim(claimInput)} data-testid="export-load-claim">
              Load claim
            </Button>
          </div>
          {contextLoading ? (
            <div className="mt-5">
              <LoadingState message="Loading claim context…" />
            </div>
          ) : null}
          {contextError ? (
            <div className="mt-5">
              <ApiErrorView error={contextError} />
            </div>
          ) : null}
          {inventoryError ? (
            <div data-testid="export-inventory-unavailable" className="mt-5">
              <ApiErrorView error={inventoryError} />
              <p className="mt-2 text-sm leading-6 text-ink-soft">
                Exact field redaction is unavailable. A missing secure-disclosure schema
                requires operator migration; source and manual browsing remain available.
              </p>
            </div>
          ) : null}
          {claim ? (
            <div data-testid="export-claim" className="mt-6 border-t border-rule/70 pt-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <p
                    data-testid="export-claim-title"
                    className="break-words font-display text-2xl leading-8 text-ink"
                  >
                    {claim.title}
                  </p>
                  <p
                    data-testid="export-claim-meta"
                    className="mt-2 font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft"
                  >
                    state: {claim.state} · version {claim.version_no}
                  </p>
                </div>
                <Badge tone={ready ? "success" : "warning"}>
                  {ready ? "signals clear" : "signals present"}
                </Badge>
              </div>
            </div>
          ) : null}
        </div>
      </LedgerPanel>

      {claim ? (
        <LedgerPanel aria-label="Export readiness">
          <PanelHeader
            eyebrow="02 / Readiness"
            title="Export readiness"
            description="These are supporting signals from existing endpoints, not the export verdict. The request and build responses remain authoritative."
            actions={
              <Badge
                data-testid="export-ready-state"
                tone={ready ? "success" : "warning"}
              >
                {ready ? "ready for challenge review" : "blocked — see supporting signals below"}
              </Badge>
            }
          />
          <div className="grid gap-4 p-5 sm:grid-cols-2 sm:p-6 lg:grid-cols-4">
            <div className="border border-rule bg-paper/50 p-4">
              <p className="ledger-kicker">Readiness gates</p>
              {gates.length > 0 ? (
                <ul className="mt-3 space-y-2">
                  {gates.map((g) => (
                    <li
                      key={g}
                      data-testid="export-gate"
                      className="text-sm leading-6 text-ink"
                    >
                      {g}
                    </li>
                  ))}
                </ul>
              ) : (
                <p
                  data-testid="export-gates-clear"
                  className="mt-3 text-sm leading-6 text-ink-soft"
                >
                  No unmet readiness gates reported.
                </p>
              )}
            </div>
            <div className="border border-rule bg-paper/50 p-4">
              <p className="ledger-kicker">Disputes</p>
              <p data-testid="export-open-disputes" className="mt-3 text-sm leading-6 text-ink">
                Open disputes: {openDisputes.length}
              </p>
              {openDisputes.length > 0 ? (
                <ul className="mt-2 space-y-1 text-sm leading-6 text-ink-soft">
                  {openDisputes.map((d) => (
                    <li key={d.id}>— {d.statement}</li>
                  ))}
                </ul>
              ) : null}
            </div>
            <div className="border border-rule bg-paper/50 p-4">
              <p className="ledger-kicker">Alternatives</p>
              <p
                data-testid="export-undecided-alternatives"
                className="mt-3 text-sm leading-6 text-ink"
              >
                Undecided alternatives: {undecidedAlternatives.length}
              </p>
            </div>
            <div className="border border-rule bg-paper/50 p-4">
              <p className="ledger-kicker">Redactions</p>
              <p
                data-testid="export-proposed-redactions"
                className="mt-3 text-sm leading-6 text-ink"
              >
                Proposed (unapproved) redactions in this case: {proposedRedactions.length}
              </p>
              <p data-testid="export-stale-redactions" className="mt-2 text-sm leading-6 text-stamp">
                Approved but not current: {staleRedactions.length}
              </p>
            </div>
          </div>
        </LedgerPanel>
      ) : null}

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(19rem,0.82fr)_minmax(0,1.18fr)]">
        <LedgerPanel aria-label="Redactions">
          <PanelHeader
            eyebrow="03 / Redactions"
            title="Redaction review"
            description="Proposals can be approved or left proposed. No reject endpoint is available in this workflow."
            actions={
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={proposedRedactions.length > 0 ? "warning" : "neutral"}>
                  {proposedRedactions.length} proposed
                </Badge>
                <Button
                  variant="secondary"
                  onClick={() => void detectRedactions()}
                  disabled={detecting}
                  data-testid="redaction-detect"
                >
                  Run detector
                </Button>
              </div>
            }
          />
          <div className="p-5 sm:p-6">
            {redactionsLoading ? <LoadingState message="Loading redactions…" /> : null}
            {redactionsError ? <ApiErrorView error={redactionsError} /> : null}
            {detectMessage ? (
              <p
                data-testid="redaction-detect-message"
                className="mb-4 border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
              >
                {detectMessage}
              </p>
            ) : null}
            {detectError ? (
              <div className="mb-4">
                <ApiErrorView error={detectError} />
              </div>
            ) : null}
            {!redactionsLoading && !redactionsError && redactions.length === 0 ? (
              <p
                data-testid="redactions-empty"
                className="border border-dashed border-rule px-5 py-8 text-center text-sm leading-6 text-ink-soft"
              >
                No redaction proposals in this case.
              </p>
            ) : null}
            {redactions.length > 0 ? (
              <ul className="grid gap-3">
                {redactions.map((r) => (
                  <RedactionRow
                    key={r.id}
                    redaction={r}
                    ws={ws}
                    caseId={caseId}
                    onMutated={refreshDisclosure}
                  />
                ))}
              </ul>
            ) : null}

            <div className="mt-6 border-t border-rule/70 pt-5">
              <p className="ledger-kicker">Propose custom redaction</p>
              <div className="mt-3 grid gap-4">
                <Field label="Target type" htmlFor="redaction-target-type-input">
                  <select
                    id="redaction-target-type-input"
                    aria-label="custom redaction target type"
                    value={customTargetType}
                    onChange={(e) => {
                      setCustomTargetType(e.target.value);
                      setCustomTargetId("");
                      setCustomLiteral("");
                      setCustomReason("");
                    }}
                    data-testid="redaction-target-type"
                    className={FIELD_CONTROL_CLASS}
                  >
                    <option value="region">Text region</option>
                    <option value="table_cell">Table cell</option>
                    <option value="field">Disclosure inventory field</option>
                  </select>
                </Field>
                <p className="text-xs leading-5 text-ink-soft">
                  Images and unsupported target types are blocked. Originals remain unchanged;
                  matching narrative fields are removed in full from the disclosure package.
                </p>
                {customTargetType === "field" ? (
                  <div data-testid="export-disclosure-inventory" className="space-y-3 border border-rule p-3">
                    <p className="text-sm leading-6 text-ink-soft">
                      Load a claim to inspect its actual scoped text, file metadata and reviewer
                      reasons. Selecting a field records nothing; use Propose redaction explicitly.
                    </p>
                    {inventoryLoading ? <LoadingState message="Loading disclosure inventory…" /> : null}
                    {inventory ? (
                      <>
                        <p className="break-words font-mono text-xs text-ink-soft">{inventory.schema} · {inventory.policy}</p>
                        <Field label="Exact disclosure field" htmlFor="redaction-inventory-field-input">
                          <select
                            id="redaction-inventory-field-input"
                            data-testid="redaction-inventory-field"
                            value={customTargetId}
                            onChange={(e) => {
                              setCustomTargetId(e.target.value);
                              setCustomLiteral("");
                              setCustomReason("");
                            }}
                            className={FIELD_CONTROL_CLASS}
                          >
                            <option value="">Select a field…</option>
                            {inventory.fields.map((field) => (
                              <option key={field.field_id} value={field.field_id} disabled={!field.redactable}>
                                {field.path}{field.redactable ? "" : " — operational, cannot redact"}
                              </option>
                            ))}
                          </select>
                        </Field>
                        {selectedField ? (
                          <dl data-testid="redaction-selected-field" className="space-y-2 break-words text-sm leading-6">
                            <div><dt>Path</dt><dd>{selectedField.path}</dd></div>
                            <div><dt>Current value</dt><dd className="whitespace-pre-wrap">{typeof selectedField.value === "string" && selectedField.value !== "" ? selectedField.value : JSON.stringify(selectedField.value)}</dd></div>
                            <div><dt>Content digest</dt><dd className="break-all font-mono text-xs">{selectedField.content_digest}</dd></div>
                          </dl>
                        ) : null}
                        <p data-testid="export-inventory-excluded" className="text-xs leading-5 text-ink-soft">
                          Excluded from disclosure: {inventory.excluded.join(", ") || "none reported"}.
                          Protected operational values block disclosure instead of being rewritten.
                        </p>
                      </>
                    ) : null}
                  </div>
                ) : null}
                <Field label="Target ID" htmlFor="redaction-target-id-input">
                  <input
                    id="redaction-target-id-input"
                    aria-label="custom redaction target id"
                    value={customTargetId}
                    onChange={(e) => setCustomTargetId(e.target.value)}
                    readOnly={customTargetType === "field"}
                    data-testid="redaction-target-id"
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
                <Field label="Redaction reason (required)" htmlFor="redaction-custom-reason-input">
                  <input
                    id="redaction-custom-reason-input"
                    value={customReason}
                    onChange={(e) => setCustomReason(e.target.value)}
                    data-testid="redaction-custom-reason"
                    className={FIELD_CONTROL_CLASS}
                    required
                  />
                </Field>
                <Field label="Literal" htmlFor="redaction-literal-input">
                  <input
                    id="redaction-literal-input"
                    aria-label="custom redaction literal"
                    value={customLiteral}
                    onChange={(e) => setCustomLiteral(e.target.value)}
                    data-testid="redaction-literal"
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
                <div>
                  <Button
                    variant="secondary"
                    onClick={() => void proposeCustom()}
                    disabled={customBusy || !canProposeCustom}
                    data-testid="redaction-custom-add"
                  >
                    Propose redaction
                  </Button>
                </div>
              </div>
              {customMessage ? (
                <p
                  data-testid="redaction-custom-message"
                  className="mt-3 text-sm leading-6 text-ink-soft"
                >
                  {customMessage}
                </p>
              ) : null}
              {customError ? (
                <div className="mt-4">
                  <ApiErrorView error={customError} />
                </div>
              ) : null}
            </div>
          </div>
        </LedgerPanel>

        <LedgerPanel aria-label="Export packages">
          <PanelHeader
            eyebrow="04 / Packages"
            title="Export packages"
            description="Disclosure approval and building are separate, server-owned steps. Package fields are shown as returned."
            actions={<Badge tone="neutral">{packages.length} package(s)</Badge>}
          />
          <div className="border-b border-rule/70 p-5 sm:p-6">
            <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
              <Field
                label="Supersedes package (optional)"
                htmlFor="export-supersedes-input"
                className="w-full"
                hint="Leave blank unless this request explicitly supersedes an existing package."
              >
                <input
                  id="export-supersedes-input"
                  aria-label="supersedes package id"
                  placeholder="package id"
                  value={supersedes}
                  onChange={(e) => setSupersedes(e.target.value)}
                  data-testid="export-supersedes"
                  className={FIELD_CONTROL_CLASS}
                />
              </Field>
              <Button
                onClick={() => void requestExport()}
                disabled={requesting || !claimId}
                data-testid="export-request"
              >
                Request export
              </Button>
            </div>
            {requestMessage ? (
              <p
                data-testid="export-message"
                className="mt-4 border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
              >
                {requestMessage}
              </p>
            ) : null}
            {requestError ? (
              <div className="mt-4">
                <ApiErrorView error={requestError} />
              </div>
            ) : null}
          </div>

          <div className="p-5 sm:p-6">
            {packagesLoading ? <LoadingState message="Loading export packages…" /> : null}
            {packagesError ? <ApiErrorView error={packagesError} /> : null}
            {!packagesLoading && !packagesError && packages.length === 0 ? (
              <p
                data-testid="packages-empty"
                className="border border-dashed border-rule px-5 py-10 text-center text-sm leading-6 text-ink-soft"
              >
                No export packages in this case yet.
              </p>
            ) : null}
            {packages.length > 0 ? (
              <ul className="grid gap-4">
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
            ) : null}
          </div>
        </LedgerPanel>
      </div>
      <RecipientVerifier key={JSON.stringify([ws, caseId])} ws={ws} />
    </div>
  );
}

function RecipientVerifier({ ws }: { ws: string }): React.JSX.Element {
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [verification, setVerification] = useState<VerifyResult | null>(null);
  const fileRef = useRef<File | null>(null);
  const sequence = useRef(0);
  const busyRef = useRef(false);
  const request = useRef<AbortController | null>(null);

  // The parent keys this panel by workspace AND case. Scope changes discard
  // the selection/result and invalidate both pending file reads and requests.
  useEffect(() => () => {
    sequence.current += 1;
    fileRef.current = null;
    request.current?.abort();
  }, []);

  function selectFile(next: File | null): void {
    sequence.current += 1;
    request.current?.abort();
    request.current = null;
    busyRef.current = false;
    setBusy(false);
    setVerification(null);
    setError(null);
    setFile(null);
    fileRef.current = null;
    if (!next) return;
    if (!next.name.toLowerCase().endsWith(".zip")
      || !["", "application/zip", "application/x-zip-compressed", "application/octet-stream"].includes(next.type.toLowerCase())) {
      setError(new ApiError({ status: 422, code: "recipient_file_unsupported", detail: "Choose a ZIP (.zip) package. Archive validity is checked by the server." }));
    } else if (next.size > RECIPIENT_MAX_BYTES) {
      setError(new ApiError({ status: 413, code: "recipient_file_too_large", detail: "The selected ZIP exceeds the 16 MiB client limit. Server limits also apply." }));
    } else if (next.size === 0) {
      setError(new ApiError({ status: 422, code: "recipient_file_empty", detail: "Choose a nonempty ZIP package." }));
    } else {
      fileRef.current = next;
      setFile(next);
    }
  }

  async function verifyFile(): Promise<void> {
    const selected = fileRef.current;
    if (!selected || busyRef.current) return;
    const mine = ++sequence.current;
    const controller = new AbortController();
    request.current = controller;
    const current = () => sequence.current === mine && fileRef.current === selected && !controller.signal.aborted;
    busyRef.current = true;
    setBusy(true);
    setVerification(null);
    setError(null);
    try {
      let bytes: ArrayBuffer;
      try {
        bytes = await selected.arrayBuffer();
        if (!(bytes instanceof ArrayBuffer) || bytes.byteLength !== selected.size
          || bytes.byteLength === 0 || bytes.byteLength > RECIPIENT_MAX_BYTES) throw new Error("invalid read");
      } catch {
        throw new ApiError({ status: 422, code: "recipient_file_read_failed", detail: "The ZIP file could not be read. Choose the file again." });
      }
      if (!current()) return;
      const result = await apiFetch<unknown>(`/exports/verify?workspace_id=${encodeURIComponent(ws)}`, {
        method: "POST",
        headers: { "Content-Type": "application/zip" },
        body: bytes,
        signal: controller.signal,
      });
      if (!current()) return;
      if (!isVerifyResult(result)) {
        throw new ApiError({ status: 422, code: "invalid_verifier_response", detail: "The server did not return a supported package verification result." });
      }
      setVerification(result);
    } catch (e) {
      if (current()) setError(e instanceof ApiError ? e : new ApiError({
        status: 422, code: "recipient_verification_failed", detail: "Package verification could not be completed.",
      }));
    } finally {
      if (current()) {
        busyRef.current = false;
        setBusy(false);
      }
      if (request.current === controller) request.current = null;
    }
  }

  return (
    <LedgerPanel aria-label="Recipient package verification" data-testid="recipient-verifier">
      <PanelHeader
        eyebrow="05 / Recipient integrity"
        title="Verify a received package"
        description="Check a ZIP independently of current case-package freshness. Verification does not restore review freshness or approve disclosure."
        actions={<Badge tone="neutral">Integrity only</Badge>}
      />
      <div className="space-y-4 p-5 sm:p-6">
        <Field label="Received package ZIP" htmlFor="recipient-file-input" hint="Maximum 16 MiB. The server validates the archive and enforces its own limits.">
          <input
            id="recipient-file-input"
            type="file"
            accept=".zip,application/zip,application/x-zip-compressed"
            data-testid="recipient-file"
            aria-describedby="recipient-file-input-hint"
            className={FIELD_CONTROL_CLASS}
            onChange={(event) => selectFile(event.currentTarget.files?.[0] ?? null)}
          />
        </Field>
        {file ? <p data-testid="recipient-file-info" className="break-words text-sm text-ink-soft">{file.name} · {file.size} bytes</p> : null}
        <p className="text-sm leading-6 text-ink-soft">Selecting a file sends nothing. Only the explicit verify action sends its bytes to the verifier; it does not approve or add evidence to this case.</p>
        <Button onClick={() => void verifyFile()} disabled={!file || busy} data-testid="recipient-verify">
          Verify uploaded package
        </Button>
        {busy ? <div data-testid="recipient-verifying"><LoadingState message="Verifying uploaded package…" /></div> : null}
        {error ? <div data-testid="recipient-error"><ApiErrorView error={error} /></div> : null}
      </div>
      {verification ? <VerificationResult verification={verification} /> : null}
    </LedgerPanel>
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
  const [reason, setReason] = useState("");
  const stale = redaction.status === "approved" && redaction.current !== true;

  async function approve(): Promise<void> {
    if (busyRef.current || !reason.trim()) return;
    busyRef.current = true;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      // No reject endpoint exists: proposals are approved, or left proposed.
      const body = await apiFetch<{ id: string; status: string }>(
        `/redactions/${redaction.id}/approve?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { reason: reason.trim() } },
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
    <li
      data-testid={`redaction-${redaction.id}`}
      className="border border-rule bg-paper/55 p-4 shadow-ledger"
    >
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div data-testid={`redaction-status-${redaction.id}`} className="min-w-0">
          <Badge tone={stale ? "warning" : REDACTION_STATUS_TONES[redaction.status] ?? "neutral"}>
            {redaction.status}{redaction.status === "proposed" ? " — pending review" : stale ? " — stale / not current" : ""}
          </Badge>
          <p className="mt-2 break-words text-sm leading-6 text-ink">
            {redaction.target_type}:{redaction.target_type === "field" ? redaction.target_id : shortId(redaction.target_id)} · pattern: {redaction.pattern}
          </p>
          {redaction.approved_by ? (
            <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
              approved by {redaction.approved_by}
            </p>
          ) : null}
          {redaction.status === "approved" ? (
            <p data-testid={`redaction-current-${redaction.id}`} className="mt-2 text-sm leading-6 text-ink-soft">
              {stale ? `Disclosure blocked: ${redaction.unmet_reason || "current binding not supplied"}` : "Current redaction approval"}
            </p>
          ) : null}
        </div>
        {redaction.status === "proposed" ? (
          <div className="w-full space-y-3">
            <Field label="Reviewer reason (required)" htmlFor={`redaction-approve-reason-input-${redaction.id}`}>
              <input
                id={`redaction-approve-reason-input-${redaction.id}`}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                data-testid={`redaction-approve-reason-${redaction.id}`}
                className={FIELD_CONTROL_CLASS}
                required
              />
            </Field>
            <Button
              variant="secondary"
              onClick={() => void approve()}
              disabled={busy || !reason.trim()}
              data-testid={`redaction-approve-${redaction.id}`}
            >
              Approve redaction
            </Button>
          </div>
        ) : null}
      </div>
      {message ? (
        <p
          data-testid={`redaction-message-${redaction.id}`}
          className="mt-3 text-sm leading-6 text-ink-soft"
        >
          {message}
        </p>
      ) : null}
      {error ? (
        <div className="mt-3">
          <ApiErrorView error={error} />
        </div>
      ) : null}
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
    if (!approveReason.trim()) return;
    const body = await guard(() =>
      apiFetch<PackageDto>(`/exports/${pkg.id}/approve?workspace_id=${ws}&case_id=${caseId}`, {
        method: "POST",
        body: { reason: approveReason.trim() },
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
    if (!canDownload) return;
    await guard(async () => {
      setVerification(null);
      const bytes = await apiFetch<ArrayBuffer>(`/exports/${pkg.id}/download?workspace_id=${ws}&case_id=${caseId}`, {
        raw: "arrayBuffer",
      });
      // Only authorized backend bytes are saved and verified. Keep the command
      // guard held through verification so repeat clicks cannot overlap results.
      let objectUrl: string | null = null;
      try {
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
        const result = await apiFetch<VerifyResult>(`/exports/verify?workspace_id=${ws}`, {
          method: "POST",
          headers: { "Content-Type": "application/zip" },
          body: bytes,
        });
        setVerification(result);
      } finally {
        setVerifying(false);
        if (objectUrl) URL.revokeObjectURL(objectUrl);
      }
    });
  }

  const signature = pkg.signature && typeof pkg.signature === "object" ? pkg.signature : null;
  const signer = signature?.signer && typeof signature.signer === "object"
    ? signature.signer as Record<string, unknown> : null;
  // This checks the advertised envelope version, not cryptographic validity.
  // Only the server can authorize disclosure and verify the returned bytes.
  const signedV2 = signature?.schema === "civictrace-disclosure-signature-v2" && signature.alg === "Ed25519"
    && [signature.value, signature.manifest_digest, signer?.signer_id, signer?.key_id, signer?.fingerprint, signer?.public_key_hex]
      .every((value) => typeof value === "string" && value.length > 0);
  const currentDisclosure = pkg.disclosure_current === true && Array.isArray(pkg.disclosure_problems)
    && pkg.disclosure_problems.length === 0;
  const canDownload = pkg.status === "ready" && currentDisclosure && signedV2;
  const disclosureBlocked = !currentDisclosure || (pkg.status === "ready" && !signedV2);

  return (
    <li
      data-testid={`package-${pkg.id}`}
      aria-label={`Export package ${pkg.id}`}
      className="border border-rule bg-paper/55 shadow-ledger"
    >
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-rule/70 px-4 py-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Badge
              data-testid={`package-status-${pkg.id}`}
              tone={pkg.status === "ready" && disclosureBlocked ? "warning" : PACKAGE_STATUS_TONES[pkg.status] ?? "neutral"}
            >
              {pkg.status}
            </Badge>
            <Badge tone="neutral">{pkg.profile}</Badge>
          </div>
          <p className="mt-2 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
            claim: {shortId(pkg.claim_id)}
            {pkg.error_code ? (
              <span data-testid={`package-error-${pkg.id}`} className="text-danger">
                {" "}
                · build error: {pkg.error_code}
              </span>
            ) : null}
          </p>
        </div>
        <Badge tone="neutral">package {shortId(pkg.id)}</Badge>
      </div>

      <div data-testid={`package-disclosure-${pkg.id}`} className="border-b border-rule/70 px-4 py-3 text-sm leading-6">
        <Badge tone={disclosureBlocked ? "warning" : "success"}>
          {disclosureBlocked ? "Disclosure blocked" : "Disclosure current"}
        </Badge>
        {pkg.disclosure_problems?.map((problem) => (
          <p key={problem} data-testid={`package-disclosure-problem-${pkg.id}`} className="mt-2 break-words text-danger">
            {problem === "current_review_stale" ? "Current review stale — " : ""}{problem}
          </p>
        ))}
        {pkg.disclosure_current === undefined || !Array.isArray(pkg.disclosure_problems) ? (
          <p className="mt-2 text-ink-soft">Current disclosure metadata not supplied. Historical / legacy packages cannot be downloaded.</p>
        ) : pkg.disclosure_current !== true && pkg.disclosure_problems.length === 0 ? (
          <p className="mt-2 text-ink-soft">The backend has not confirmed current disclosure approval.</p>
        ) : null}
        {pkg.status === "ready" && !signedV2 ? (
          <p className="mt-2 text-ink-soft">Signed v2 metadata missing or unsupported. Unsigned and legacy packages cannot be downloaded.</p>
        ) : null}
      </div>

      <div className="grid gap-5 p-4 sm:p-5 lg:grid-cols-[minmax(0,1.05fr)_minmax(15rem,0.95fr)]">
        <div className="min-w-0">
          <p className="ledger-kicker">Package provenance</p>
          <dl
            data-testid={`package-provenance-${pkg.id}`}
            className="mt-3 grid gap-x-4 gap-y-3 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft sm:grid-cols-2"
          >
            <div>
              <dt>Requested by</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(pkg.requested_by)}
              </dd>
            </div>
            <div>
              <dt>Approved by</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(pkg.approved_by)}
              </dd>
            </div>
            <div>
              <dt>Snapshot digest</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(pkg.snapshot_digest)}
              </dd>
            </div>
            <div>
              <dt>Manifest digest</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(pkg.manifest_digest)}
              </dd>
            </div>
            <div>
              <dt>Package hash</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {renderScalar(pkg.package_hash)}
              </dd>
            </div>
            <div>
              <dt>Signature</dt>
              <dd className="mt-1 break-words normal-case tracking-normal text-ink">
                {signature
                  ? Object.entries(signature)
                      .map(([k, v]) => `${k}: ${renderScalar(v)}`)
                      .join(" · ")
                  : "not supplied"}
              </dd>
            </div>
            <div>
              <dt>Supersedes</dt>
              <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                {pkg.supersedes_package_id ? shortId(pkg.supersedes_package_id) : "—"}
              </dd>
            </div>
          </dl>
        </div>

        <aside className="min-w-0 border-t border-rule/70 pt-5 lg:border-l lg:border-t-0 lg:pl-5 lg:pt-0">
          {pkg.status === "requested" ? (
            <div>
              <p className="ledger-kicker">Disclosure and build</p>
              <div className="mt-3">
                <Field label="Approval reason (required)" htmlFor={`package-approve-reason-input-${pkg.id}`}>
                  <input
                    id={`package-approve-reason-input-${pkg.id}`}
                    aria-label={`approval reason for ${pkg.id}`}
                    value={approveReason}
                    onChange={(e) => setApproveReason(e.target.value)}
                    data-testid={`package-approve-reason-${pkg.id}`}
                    className={FIELD_CONTROL_CLASS}
                    required
                  />
                </Field>
              </div>
              <div className="mt-4 flex flex-wrap gap-2">
                <Button
                  onClick={() => void approve()}
                  disabled={busy || !approveReason.trim()}
                  data-testid={`package-approve-${pkg.id}`}
                >
                  Approve disclosure
                </Button>
                <Button
                  variant="secondary"
                  onClick={() => void build()}
                  disabled={busy}
                  data-testid={`package-build-${pkg.id}`}
                >
                  Build
                </Button>
              </div>
            </div>
          ) : null}

          {pkg.status === "ready" ? (
            <div>
              <p className="ledger-kicker">Authorized download</p>
              <p className="mt-2 text-sm leading-6 text-ink-soft">
                Download requires current disclosure and signed v2 metadata. The backend rechecks
                authorization and review freshness before returning bytes for verification.
              </p>
              <Button
                className="mt-4"
                onClick={() => void downloadAndVerify()}
                disabled={busy || !canDownload}
                data-testid={`package-download-${pkg.id}`}
              >
                Download + verify
              </Button>
              {verifying ? (
                <p
                  data-testid={`package-verifying-${pkg.id}`}
                  className="mt-3 font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft"
                >
                  Verifying package…
                </p>
              ) : null}
            </div>
          ) : null}

          {pkg.status !== "requested" && pkg.status !== "ready" ? (
            <p className="text-sm leading-6 text-ink-soft">
              This package has no available review action in the current workspace.
            </p>
          ) : null}

          {message ? (
            <p
              data-testid={`package-message-${pkg.id}`}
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

      {verification ? <VerificationResult verification={verification} packageId={pkg.id} /> : null}
    </li>
  );
}

function VerificationResult({ verification, packageId }: { verification: VerifyResult; packageId?: string }): React.JSX.Element {
  const testId = (part: string) => packageId === undefined ? `recipient-${part}` : `package-${part}-${packageId}`;
  const verifierSigner = verification.signer;
  const consistent = verification.ok === true && verification.errors.length === 0
    && verification.checks.every((check) => check.pass === true)
    && [verifierSigner?.signer_id, verifierSigner?.key_id, verifierSigner?.fingerprint]
      .every((value) => typeof value === "string" && value.length > 0);
  const trusted = consistent && verification.status === "trusted_signer" && verification.trusted === true;
  const untrusted = consistent && verification.status === "cryptographically_consistent" && verification.trusted === false;

  return (
    <div
      data-testid={testId("verification")}
      aria-label="Package verification result"
      aria-live="polite"
      className="border-t border-rule/70 bg-paper-deep/20 p-4 sm:p-5"
    >
      <p
        data-testid={testId("verdict")}
        data-status={trusted ? "trusted_signer" : untrusted ? "cryptographically_consistent" : "invalid"}
        className={`border-l-2 pl-3 text-sm font-semibold leading-6 ${
          trusted ? "border-success/60 text-success" : untrusted ? "border-stamp/60 text-stamp" : "border-danger/60 text-danger"
        }`}
      >
        {trusted
          ? "Package integrity valid — externally trusted signer."
          : untrusted
            ? "Package integrity valid — signer not externally trusted."
            : `Invalid package — integrity check failed: ${verification.errors.join("; ") || "unsupported or inconsistent verifier response"}`}
      </p>
      <p className="mt-3 text-sm leading-6 text-ink-soft">
        {trusted || untrusted ? verification.status : "invalid"}. Signer trust is configured externally
        by the operator. The package’s embedded public key alone never establishes trust.
      </p>
      {verifierSigner ? (
        <dl data-testid={testId("verifier-signer")} className="mt-3 space-y-1 break-all text-xs leading-5 text-ink-soft">
          <div><dt>Signer ID</dt><dd>{renderScalar(verifierSigner.signer_id)}</dd></div>
          <div><dt>Key ID</dt><dd>{renderScalar(verifierSigner.key_id)}</dd></div>
          <div><dt>Fingerprint</dt><dd>{renderScalar(verifierSigner.fingerprint)}</dd></div>
        </dl>
      ) : null}
      <ul className="mt-4 grid gap-2 sm:grid-cols-2">
        {verification.checks.map((check) => (
          <li
            key={check.name}
            data-testid={`${testId("check")}-${check.name}`}
            className="border border-rule bg-paper/50 px-3 py-2 font-mono text-[0.6rem] leading-5 text-ink-soft"
          >
            {check.name}: {check.pass ? "pass" : "FAIL"}
            {check.detail ? ` — ${check.detail}` : ""}
          </li>
        ))}
      </ul>
      {verification.warnings.length > 0 ? (
        <p className="mt-3 text-sm leading-6 text-stamp">warnings: {verification.warnings.join("; ")}</p>
      ) : null}
      <p data-testid={testId("disclaimer")} className="mt-4 border-t border-rule/70 pt-3 text-xs leading-5 text-ink-soft">
        {verification.disclaimer} — integrity verification says nothing about whether any claim is true.
      </p>
    </div>
  );
}
