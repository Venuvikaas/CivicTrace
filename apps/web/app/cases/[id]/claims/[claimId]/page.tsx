"use client";

/* T3 claim → evidence linking (vertical slice).
 *
 * Read-only claim context (detail, template, requirements/coverage,
 * readiness, existing links) plus a manual evidence-linking workspace:
 * the reviewer picks a source version, selects an exact region in the T2
 * DocumentViewer, chooses an evidence role, and proposes/confirms/rejects
 * the link through the real Phase 4 endpoints. Claim state is never
 * mutated implicitly; every mutation refreshes authoritative data.
 *
 * Vocabulary (domain/claims.py, routers_claims.py — no invented names):
 * - EVIDENCE_ROLES: supports | contradicts | contextualizes | defines |
 *   supersedes | asserted_to_depict
 * - LINK_STATUSES: proposed | confirmed | rejected | superseded
 * - COVERAGE_STATES: not_searched | present | ambiguous | pending_request |
 *   unavailable | redacted | rejected | superseded | not_present_in_corpus
 * `not_present_in_corpus` is corpus absence with a recorded search scope —
 * never rendered as a finding that the item does not exist.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams } from "next/navigation";
import {
  Badge,
  Button,
  FIELD_CONTROL_CLASS,
  Field,
  LedgerPanel,
  PageHeader,
  PanelHeader,
  type BadgeTone,
} from "../../../../../components/ui/ledger";
import { SelectedEvidenceSummary } from "../../../../../components/SelectedEvidenceSummary";
import { DocumentViewer } from "../../../../../components/viewer/DocumentViewer";
import type {
  SelectedRegion,
  SourceSummary,
  SourceVersionSummary,
} from "../../../../../components/viewer/types";
import { ApiError, apiFetch } from "../../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../../lib/api-state";
import { useCase } from "../../../../../lib/workspace-context";
import { EvidenceValueVerification, type ValueVerification } from "../../../../../components/EvidenceValueVerification";
import { ReviewMaterialStatus, readReviewStatus, type FullReadiness } from "../../../../../components/ReviewMaterialStatus";

/** Backend evidence-role vocabulary (civictrace/domain/claims.py EVIDENCE_ROLES). */
const EVIDENCE_ROLES = [
  "supports",
  "contradicts",
  "contextualizes",
  "defines",
  "supersedes",
  "asserted_to_depict",
] as const;

const CLAIM_STATE_TONES: Record<string, BadgeTone> = {
  draft: "neutral",
  evidence_gathering: "neutral",
  ready_for_challenge: "accent",
  reviewed: "accent",
  disputed: "warning",
  unresolved: "warning",
  approved_for_export: "success",
  corrected: "accent",
  retracted: "danger",
};

const LINK_STATUS_TONES: Record<string, BadgeTone> = {
  proposed: "neutral",
  confirmed: "success",
  rejected: "danger",
  superseded: "warning",
};

const COVERAGE_ACCENTS: Record<string, string> = {
  present: "border-success/50",
  ambiguous: "border-stamp/60",
  pending_request: "border-stamp/60",
  unavailable: "border-stamp/60",
  redacted: "border-danger/50",
  rejected: "border-danger/50",
  superseded: "border-rule",
  not_searched: "border-rule",
  not_present_in_corpus: "border-stamp/60",
};

interface ClaimVersionDto {
  id: string;
  version_no: number;
  wording: string;
  assertion?: unknown;
  template_version?: string;
  reason: string;
}

interface ClaimDto {
  id: string;
  case_id: string;
  template_id: string;
  title: string;
  state: string;
  owner?: string;
  consequence_level?: string;
  version_no: number;
  versions: ClaimVersionDto[];
}

interface TemplateDto {
  id: string;
  template_key: string;
  version: string;
  claim_type: string;
  assertion_schema?: unknown;
  evidence_classes?: { key: string; description?: string }[];
  valid_roles?: string[];
  controlling_source_needs?: unknown;
  recipe_refs?: unknown;
  review_policy?: unknown;
  wording_rules?: unknown;
}

interface CoverageDto {
  id: string;
  state: string;
  notes?: string;
  search_scope?: string;
  searched_at?: string;
  request_id?: string;
}

interface RequirementDto {
  id: string;
  requirement_key: string;
  expected_class: string;
  cardinality?: string;
  rationale?: string;
  required: boolean;
  coverage: CoverageDto | null;
}

interface LinkDto {
  id: string;
  source_version_id: string;
  target_type: string;
  target_id: string;
  role: string;
  status: string;
  visual_verified?: boolean;
  reviewer?: string | null;
}

interface RegionMeta {
  id: string;
  page_id: string;
  bbox: [number, number, number, number];
  raw_text?: string;
  normalized_text?: string;
  effective_text?: string;
  confidence?: number;
  needs_visual_verification?: boolean;
}

function isLowConfidence(confidence: number | undefined, needsVisual: boolean | undefined): boolean {
  return needsVisual === true || (typeof confidence === "number" && confidence < 0.8);
}

/** Nonexistence-safe coverage wording (EXECUTION.md / ADR 011). */
function coverageLabel(state: string, searchScope?: string): string {
  switch (state) {
    case "not_searched":
      return "not searched";
    case "present":
      return "present";
    case "ambiguous":
      return "ambiguous — needs closer review";
    case "pending_request":
      return "pending records request";
    case "unavailable":
      return "unavailable";
    case "redacted":
      return "redacted";
    case "rejected":
      return "rejected";
    case "superseded":
      return "superseded";
    case "not_present_in_corpus":
      return `not present in corpus${searchScope ? ` — searched scope: ${searchScope}` : ""} (this is not a finding that the item does not exist)`;
    default:
      return state;
  }
}

function shortId(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id;
}

export default function ClaimDetailPage(): React.JSX.Element {
  const routeParams = useParams();
  const rawClaimId = routeParams?.claimId;
  const claimId = Array.isArray(rawClaimId) ? (rawClaimId[0] ?? "") : (rawClaimId ?? "");
  const { workspaceId: ws, caseId } = useCase();
  return <ClaimDossier key={JSON.stringify([ws, caseId, claimId])} ws={ws} caseId={caseId} claimId={claimId} />;
}

function ClaimDossier({ ws, caseId, claimId }: { ws: string; caseId: string; claimId: string }): React.JSX.Element {

  const [claim, setClaim] = useState<ClaimDto | null>(null);
  const [claimLoading, setClaimLoading] = useState(true);
  const [claimError, setClaimError] = useState<ApiError | null>(null);
  const [templates, setTemplates] = useState<TemplateDto[]>([]);
  const [templatesError, setTemplatesError] = useState<ApiError | null>(null);
  const [requirements, setRequirements] = useState<RequirementDto[]>([]);
  const [requirementsError, setRequirementsError] = useState<ApiError | null>(null);
  const [gates, setGates] = useState<string[]>([]);
  const [readiness, setReadiness] = useState<FullReadiness | null>(null);
  const [readinessError, setReadinessError] = useState<ApiError | null>(null);
  const [links, setLinks] = useState<LinkDto[]>([]);
  const [linksLoading, setLinksLoading] = useState(false);
  const [linksError, setLinksError] = useState<ApiError | null>(null);
  const [linkRegions, setLinkRegions] = useState<Record<string, RegionMeta>>({});

  // Version authoring.
  const [newWording, setNewWording] = useState("");
  const [newReason, setNewReason] = useState("");
  const [adaptKey, setAdaptKey] = useState("");
  const [adaptReason, setAdaptReason] = useState("");
  const [versionMessage, setVersionMessage] = useState("");
  const [versionError, setVersionError] = useState<ApiError | null>(null);
  const [versionSaving, setVersionSaving] = useState(false);

  // Viewer source/version picker for the linking workspace.
  const [sources, setSources] = useState<SourceSummary[]>([]);
  const [sourceId, setSourceId] = useState("");
  const [sourceVersions, setSourceVersions] = useState<SourceVersionSummary[]>([]);
  const [linkVersionId, setLinkVersionId] = useState("");
  const [pickerError, setPickerError] = useState<ApiError | null>(null);

  // Region candidate → link proposal.
  const [candidate, setCandidate] = useState<SelectedRegion | null>(null);
  const [role, setRole] = useState<string>("supports");
  const [proposeMessage, setProposeMessage] = useState("");
  const [proposeError, setProposeError] = useState<ApiError | null>(null);
  const [proposing, setProposing] = useState(false);
  const requestSeq = useRef(0);

  const currentVersion: ClaimVersionDto | null = claim
    ? (claim.versions.find((v) => v.version_no === claim.version_no) ??
      claim.versions[claim.versions.length - 1] ??
      null)
    : null;
  const template = templates.find((t) => claim && t.id === claim.template_id) ?? null;

  const refreshLinks = useCallback(
    async (claimVersionId: string) => {
      setLinksLoading(true);
      setLinksError(null);
      try {
        const body = await apiFetch<{ items: LinkDto[] }>(
          `/claim-versions/${claimVersionId}/links?workspace_id=${ws}&case_id=${caseId}`,
        );
        setLinks(body.items);
        const metas: Record<string, RegionMeta> = {};
        await Promise.all(
          body.items
            .filter((lnk) => lnk.target_type === "region")
            .map(async (lnk) => {
              try {
                const meta = await apiFetch<RegionMeta>(
                  `/regions/${lnk.target_id}?workspace_id=${ws}`,
                );
                metas[lnk.id] = meta;
              } catch {
                // Region metadata is enrichment only; the authoritative
                // link row still renders without it.
              }
            }),
        );
        setLinkRegions(metas);
      } catch (e) {
        setLinksError(e as ApiError);
      } finally {
        setLinksLoading(false);
      }
    },
    [ws, caseId],
  );

  const refreshContext = useCallback(async () => {
    const my = (requestSeq.current += 1);
    setRequirementsError(null);
    setReadiness(null);
    setReadinessError(null);
    let reviewError: ApiError | null = null;
    try {
      const [detail, reqs, readiness, tmpl] = await Promise.all([
        apiFetch<ClaimDto>(`/claims/${claimId}?workspace_id=${ws}`),
        apiFetch<{ items: RequirementDto[] }>(`/claims/${claimId}/requirements?workspace_id=${ws}`),
        apiFetch<FullReadiness>(
          `/claims/${claimId}/readiness/full?workspace_id=${ws}&case_id=${caseId}`,
        ).catch((e: ApiError) => { reviewError = e; return null; }),
        apiFetch<{ items: TemplateDto[] }>(`/templates?workspace_id=${ws}`),
      ]);
      if (my !== requestSeq.current) return;
      setClaim(detail);
      setClaimError(null);
      setRequirements(reqs.items);
      setGates(readiness?.unmet_gates ?? []);
      setReadiness(readiness);
      setReadinessError(reviewError);
      setTemplates(tmpl.items);
      setTemplatesError(null);
      const current =
        detail.versions.find((v) => v.version_no === detail.version_no) ??
        detail.versions[detail.versions.length - 1];
      if (current) await refreshLinks(current.id);
    } catch (e) {
      if (my !== requestSeq.current) return;
      const err = e as ApiError;
      if (!claim) setClaimError(err);
      else setRequirementsError(err);
    } finally {
      if (my === requestSeq.current) setClaimLoading(false);
    }
  }, [claimId, ws, caseId, claim, refreshLinks]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Clear previous readiness before the sequence-guarded claim refresh; do not defer this reset.
    void refreshContext();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [claimId, ws, caseId]);

  // Viewer picker: load sources once, then versions for the chosen source.
  useEffect(() => {
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Reset the previous scope's picker error before fetching; request cleanup guards late responses.
    setPickerError(null);
    apiFetch<{ items: SourceSummary[] }>(`/cases/${caseId}/sources?workspace_id=${ws}`)
      .then((body) => {
        if (cancelled) return;
        setSources(body.items);
        if (!sourceId && body.items.length > 0) setSourceId(body.items[0].id);
      })
      .catch((e) => {
        if (!cancelled) setPickerError(e as ApiError);
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ws, caseId]);

  useEffect(() => {
    let cancelled = false;
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Clear prior-source choices immediately; retaining them during the request could expose stale selections.
    setSourceVersions([]);
    if (!sourceId) {
      setLinkVersionId("");
      return;
    }
    apiFetch<{ versions: SourceVersionSummary[] }>(`/sources/${sourceId}?workspace_id=${ws}`)
      .then((body) => {
        if (cancelled) return;
        setSourceVersions(body.versions);
        setLinkVersionId((prev) =>
          body.versions.some((v) => v.id === prev) ? prev : (body.versions[0]?.id ?? ""),
        );
      })
      .catch((e) => {
        if (!cancelled) setPickerError(e as ApiError);
      });
    return () => {
      cancelled = true;
    };
  }, [sourceId, ws]);

  async function saveVersion(): Promise<void> {
    if (!claim) return;
    setVersionSaving(true);
    setVersionError(null);
    setVersionMessage("");
    try {
      await apiFetch(
        `/claims/${claim.id}/versions?workspace_id=${ws}&case_id=${caseId}`,
        {
          method: "POST",
          body: { expected_version_no: claim.version_no, wording: newWording, reason: newReason },
        },
      );
      setNewWording("");
      setNewReason("");
      setVersionMessage("saved new claim version");
      await refreshContext();
    } catch (e) {
      setVersionError(e as ApiError);
    } finally {
      setVersionSaving(false);
    }
  }

  async function adaptTemplate(): Promise<void> {
    if (!claim || !adaptKey) return;
    setVersionSaving(true);
    setVersionError(null);
    setVersionMessage("");
    try {
      await apiFetch(`/claims/${claim.id}/adapt?workspace_id=${ws}&case_id=${caseId}`, {
        method: "POST",
        body: { template_key: adaptKey, reason: adaptReason },
      });
      setAdaptKey("");
      setAdaptReason("");
      setVersionMessage("adapted claim to new template");
      await refreshContext();
    } catch (e) {
      setVersionError(e as ApiError);
    } finally {
      setVersionSaving(false);
    }
  }

  async function proposeLink(): Promise<void> {
    if (!candidate || !currentVersion) return;
    setProposing(true);
    setProposeError(null);
    setProposeMessage("");
    try {
      const body = await apiFetch<{ id: string }>(
        `/claim-versions/${currentVersion.id}/links?workspace_id=${ws}&case_id=${caseId}`,
        {
          method: "POST",
          body: {
            source_version_id: candidate.versionId,
            target_type: "region",
            target_id: candidate.region.id,
            role,
          },
        },
      );
      setProposeMessage(`proposed link ${shortId(body.id)}`);
      setCandidate(null);
      await refreshLinks(currentVersion.id);
    } catch (e) {
      setProposeError(e as ApiError);
    } finally {
      setProposing(false);
    }
  }

  if (claimLoading) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Case workspace / Claim dossier"
          title="Claim dossier"
          description="Load the authoritative claim record, evidence requirements, and review context."
        />
        <LoadingState message="Loading claim…" />
      </div>
    );
  }
  if (claimError) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Case workspace / Claim dossier"
          title="Claim dossier"
          description="Read the claim record and its evidence review context."
        />
        <ApiErrorView error={claimError} />
      </div>
    );
  }
  if (!claim) {
    return (
      <LedgerPanel className="px-6 py-14 text-center">
        <p data-testid="claim-empty" className="font-display text-2xl text-ink">
          Claim not found.
        </p>
      </LedgerPanel>
    );
  }

  const candidateLow = candidate
    ? isLowConfidence(candidate.region.confidence, candidate.region.needs_visual_verification)
    : false;

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Case workspace / Claim dossier"
        title={claim.title}
        titleTestId="claim-title"
        description="Read the claim record, evidence requirements, readiness gates, and linked evidence without changing review state."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={CLAIM_STATE_TONES[claim.state] ?? "neutral"}>{claim.state}</Badge>
            <Badge tone="neutral">version {claim.version_no}</Badge>
          </div>
        }
      />

      <p
        data-testid="claim-meta"
        className="border-y border-rule/70 py-3 font-mono text-[0.62rem] uppercase tracking-[0.1em] text-ink-soft"
      >
        state: {claim.state} · version {claim.version_no}
        {template ? ` · type: ${template.claim_type} · template: ${template.template_key}@${template.version}` : ""}
        {claim.owner ? ` · owner: ${claim.owner}` : ""}
        {claim.consequence_level ? ` · consequence: ${claim.consequence_level}` : ""}
      </p>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.45fr)_minmax(19rem,1fr)]">
        <div className="space-y-6">
          <LedgerPanel aria-label="Current version">
            <PanelHeader
              eyebrow="01 / Wording"
              title={currentVersion ? `Current version (v${currentVersion.version_no})` : "Current version"}
              description="The current version wording is rendered exactly as returned by the claim record."
              actions={
                currentVersion ? <Badge tone="neutral">v{currentVersion.version_no}</Badge> : undefined
              }
            />
            {currentVersion ? (
              <div className="grid gap-5 p-5 sm:p-6 lg:grid-cols-[minmax(0,1.4fr)_minmax(13rem,1fr)]">
                <div className="min-w-0">
                  <p className="ledger-kicker">Claim wording</p>
                  <p
                    data-testid="claim-wording"
                    className="mt-2 break-words font-display text-2xl leading-9 text-ink"
                  >
                    {currentVersion.wording}
                  </p>
                  {currentVersion.reason ? (
                    <p className="mt-4 border-l-2 border-accent/30 pl-3 text-sm leading-6 text-ink-soft">
                      reason: {currentVersion.reason}
                    </p>
                  ) : null}
                </div>
                <dl className="grid content-start gap-3 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
                  <div>
                    <dt>Claim ID</dt>
                    <dd className="mt-1 break-all normal-case tracking-normal text-ink">{claim.id}</dd>
                  </div>
                  {claim.owner ? (
                    <div>
                      <dt>Owner</dt>
                      <dd className="mt-1 normal-case tracking-normal text-ink">{claim.owner}</dd>
                    </div>
                  ) : null}
                  {claim.consequence_level ? (
                    <div>
                      <dt>Consequence</dt>
                      <dd className="mt-1 normal-case tracking-normal text-ink">
                        {claim.consequence_level}
                      </dd>
                    </div>
                  ) : null}
                  {currentVersion.template_version ? (
                    <div>
                      <dt>Template version</dt>
                      <dd className="mt-1 normal-case tracking-normal text-ink">
                        {currentVersion.template_version}
                      </dd>
                    </div>
                  ) : null}
                </dl>
              </div>
            ) : (
              <p className="px-5 py-10 text-sm leading-6 text-ink-soft sm:px-6">
                No version record was returned for this claim.
              </p>
            )}
          </LedgerPanel>

          <LedgerPanel aria-label="Requirements">
            <PanelHeader
              eyebrow="02 / Coverage"
              title="Evidence requirements"
              description="Coverage is the returned corpus state, not a finding that an item does not exist."
              actions={<Badge tone="neutral">{requirements.length} requirement(s)</Badge>}
            />
            {requirementsError ? (
              <div className="border-b border-rule/70 px-5 py-4 sm:px-6">
                <ApiErrorView error={requirementsError} />
              </div>
            ) : null}
            {requirements.length === 0 ? (
              <p className="px-5 py-10 text-sm leading-6 text-ink-soft sm:px-6">
                No evidence requirements were returned for this claim.
              </p>
            ) : (
              <ol className="divide-y divide-rule/70">
                {requirements.map((req) => {
                  const label = req.coverage
                    ? coverageLabel(req.coverage.state, req.coverage.search_scope)
                    : coverageLabel("not_searched");
                  return (
                    <li
                      key={req.id}
                      data-testid={`requirement-${req.requirement_key}`}
                      className="grid gap-4 px-5 py-5 sm:px-6 lg:grid-cols-[minmax(0,1fr)_minmax(15rem,0.9fr)]"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <p className="break-words font-display text-xl leading-7 text-ink">
                            {req.requirement_key}
                          </p>
                          <Badge tone="accent">{req.expected_class}</Badge>
                          <Badge tone={req.required ? "accent" : "neutral"}>
                            {req.required ? "required" : "optional"}
                          </Badge>
                        </div>
                        <p className="mt-2 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
                          {req.cardinality ? `cardinality: ${req.cardinality}` : "cardinality: not reported"}
                        </p>
                        {req.rationale ? (
                          <p className="mt-2 text-sm leading-6 text-ink-soft">{req.rationale}</p>
                        ) : null}
                      </div>
                      <div
                        className={`min-w-0 border-l-2 pl-4 ${
                          COVERAGE_ACCENTS[req.coverage?.state ?? "not_searched"] ?? "border-rule"
                        }`}
                      >
                        <p className="ledger-kicker">Coverage</p>
                        <p
                          data-testid={`coverage-${req.requirement_key}`}
                          className="mt-2 break-words text-sm leading-6 text-ink"
                        >
                          {label}
                        </p>
                        {req.coverage?.notes ? (
                          <p className="mt-2 text-xs leading-5 text-ink-soft">
                            notes: {req.coverage.notes}
                          </p>
                        ) : null}
                        {req.coverage?.request_id ? (
                          <p className="mt-1 break-all font-mono text-[0.58rem] text-ink-soft">
                            request: {req.coverage.request_id}
                          </p>
                        ) : null}
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </LedgerPanel>
        </div>

        <aside className="space-y-6">
          {template?.evidence_classes && template.evidence_classes.length > 0 ? (
            <LedgerPanel aria-label="Template evidence classes">
              <PanelHeader
                eyebrow="03 / Template"
                title="Template evidence classes"
                description={
                  template
                    ? `${template.template_key}@${template.version} · ${template.claim_type}`
                    : undefined
                }
              />
              <ul className="divide-y divide-rule/70">
                {template.evidence_classes.map((ec) => (
                  <li key={ec.key} className="px-5 py-4 sm:px-6">
                    <p className="font-mono text-[0.66rem] font-semibold uppercase tracking-[0.12em] text-ink">
                      {ec.key}
                    </p>
                    {ec.description ? (
                      <p className="mt-1 text-sm leading-6 text-ink-soft">{ec.description}</p>
                    ) : null}
                  </li>
                ))}
              </ul>
            </LedgerPanel>
          ) : null}

          <LedgerPanel aria-label="Readiness gates">
            <PanelHeader
              eyebrow="04 / Readiness"
              title="Unmet readiness gates"
              description="Gate results are server-owned and shown without local interpretation."
              actions={
                <Badge tone={!readiness || gates.length > 0 ? "warning" : "neutral"}>
                  {!readiness ? "unknown" : gates.length > 0 ? `${gates.length} unmet` : "preparation gates clear"}
                </Badge>
              }
            />
            {!readiness ? <p className="p-5 text-sm text-ink-soft">Readiness unavailable. Source browsing remains available.</p> : gates.length > 0 ? (
              <ol className="divide-y divide-rule/70">
                {gates.map((g, index) => (
                  <li key={g} className="flex gap-3 px-5 py-4 sm:px-6">
                    <span
                      aria-hidden="true"
                      className="font-mono text-[0.6rem] tracking-[0.12em] text-ink-soft/70"
                    >
                      {String(index + 1).padStart(2, "0")}
                    </span>
                    <span className="min-w-0 text-sm leading-6 text-ink">{g}</span>
                  </li>
                ))}
              </ol>
            ) : (
              <p
                data-testid="gates-clear"
                className="border-l-2 border-success/50 px-5 py-4 text-sm leading-6 text-ink-soft sm:px-6"
              >
                No unmet readiness gates reported.
              </p>
            )}
            <ReviewMaterialStatus status={readReviewStatus(readiness)} error={readinessError} />
          </LedgerPanel>
        </aside>
      </div>

      <LedgerPanel aria-label="Version history">
        <PanelHeader
          eyebrow="05 / Version control"
          title="Version history and authoring"
          description="Saved wording and reasons are recorded as new versions, and the claim record refreshes from the authoritative source."
        />
        <div className="grid gap-6 p-5 sm:p-6 lg:grid-cols-[minmax(0,1fr)_minmax(20rem,1fr)]">
          <div className="min-w-0">
            <h3 className="ledger-kicker">Recorded versions</h3>
            <ol className="mt-3 divide-y divide-rule/70 border-y border-rule/70">
              {claim.versions.map((v) => (
                <li key={v.id} className="py-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="neutral">v{v.version_no}</Badge>
                    {v.version_no === claim.version_no ? (
                      <Badge tone="accent">current</Badge>
                    ) : null}
                  </div>
                  <p className="mt-2 text-sm leading-6 text-ink">{v.wording}</p>
                  <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
                    [{v.reason || "no reason recorded"}]
                  </p>
                </li>
              ))}
            </ol>
          </div>

          <div className="space-y-6 border-t border-rule/70 pt-6 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0">
            <div>
              <h3 className="ledger-kicker">New version</h3>
              <div className="mt-3 grid gap-4">
                <Field label="Wording" htmlFor="new-wording">
                  <input
                    id="new-wording"
                    aria-label="new wording"
                    value={newWording}
                    onChange={(e) => setNewWording(e.target.value)}
                    data-testid="version-wording"
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
                <Field label="Reason" htmlFor="new-reason">
                  <input
                    id="new-reason"
                    aria-label="version reason"
                    value={newReason}
                    onChange={(e) => setNewReason(e.target.value)}
                    data-testid="version-reason"
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
                <div>
                  <Button
                    onClick={() => void saveVersion()}
                    disabled={versionSaving}
                    data-testid="version-save"
                  >
                    Save version
                  </Button>
                </div>
              </div>
            </div>

            <div className="border-t border-rule/70 pt-5">
              <h3 className="ledger-kicker">Adapt template</h3>
              <div className="mt-3 grid gap-4">
                <Field label="Template" htmlFor="adapt-template-input">
                  <select
                    id="adapt-template-input"
                    aria-label="adapt template"
                    value={adaptKey}
                    onChange={(e) => setAdaptKey(e.target.value)}
                    data-testid="adapt-template"
                    className={FIELD_CONTROL_CLASS}
                  >
                    <option value="">Select a template…</option>
                    {templates.map((t) => (
                      <option key={t.id} value={t.template_key}>
                        {t.template_key} ({t.claim_type})
                      </option>
                    ))}
                  </select>
                </Field>
                <Field label="Reason" htmlFor="adapt-reason-input">
                  <input
                    id="adapt-reason-input"
                    aria-label="adapt reason"
                    value={adaptReason}
                    onChange={(e) => setAdaptReason(e.target.value)}
                    data-testid="adapt-reason"
                    className={FIELD_CONTROL_CLASS}
                  />
                </Field>
                <div>
                  <Button
                    variant="secondary"
                    onClick={() => void adaptTemplate()}
                    disabled={versionSaving || !adaptKey}
                    data-testid="adapt-save"
                  >
                    Adapt
                  </Button>
                </div>
              </div>
            </div>

            {versionMessage ? (
              <p
                data-testid="version-message"
                className="border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
              >
                {versionMessage}
              </p>
            ) : null}
            {versionError ? <ApiErrorView error={versionError} /> : null}
            {templatesError ? <ApiErrorView error={templatesError} /> : null}
          </div>
        </div>
      </LedgerPanel>

      <LedgerPanel aria-label="Evidence links">
        <PanelHeader
          eyebrow="06 / Evidence"
          title="Evidence links"
          description="Links belong to the current claim version. Status, role, and provenance are shown as returned."
          actions={<Badge tone="neutral">{links.length} link(s)</Badge>}
        />
        <div className="p-5 sm:p-6">
          {linksLoading ? (
            <p
              data-testid="links-loading"
              className="font-mono text-[0.62rem] uppercase tracking-[0.14em] text-ink-soft"
            >
              Loading links…
            </p>
          ) : null}
          {linksError ? <ApiErrorView error={linksError} /> : null}
          {links.length === 0 && !linksLoading ? (
            <p
              data-testid="links-empty"
              className="border border-dashed border-rule px-5 py-8 text-center text-sm leading-6 text-ink-soft"
            >
              No evidence links on the current version yet.
            </p>
          ) : null}
          {links.length > 0 ? (
            <ul className="grid gap-4">
              {links.map((lnk) => (
                <LinkRow
                  key={lnk.id}
                  link={lnk}
                  region={lnk.target_type === "region" ? (linkRegions[lnk.id] ?? null) : null}
                  ws={ws}
                  caseId={caseId}
                  integrityAvailable={Boolean(readReviewStatus(readiness)?.material_digest)}
                  onMutated={refreshContext}
                />
              ))}
            </ul>
          ) : null}
          {currentVersion && !linksLoading && !linksError && links.some(isSummaryEvidence) ? (
            <SelectedEvidenceSummary
              key={currentVersion.id}
              workspaceId={ws}
              caseId={caseId}
              claimVersionId={currentVersion.id}
              evidence={links.filter(isSummaryEvidence).map((link) => ({
                id: link.id,
                label: linkRegions[link.id]?.normalized_text || `${link.target_type} ${shortId(link.target_id)}`,
              }))}
            />
          ) : null}
        </div>
      </LedgerPanel>

      <LedgerPanel aria-label="Linking workspace">
        <PanelHeader
          eyebrow="07 / Linking workspace"
          title="Link a region"
          description="Pick a source version, select an exact region in the document, choose an evidence role, and propose the link."
        />
        <div className="space-y-6 p-5 sm:p-6">
          {pickerError ? <ApiErrorView error={pickerError} /> : null}
          <div className="grid gap-5 sm:grid-cols-2">
            <Field label="Source" htmlFor="link-source-input">
              <select
                id="link-source-input"
                aria-label="link source"
                value={sourceId}
                onChange={(e) => {
                  setSourceId(e.target.value);
                  setCandidate(null);
                }}
                data-testid="link-source"
                className={FIELD_CONTROL_CLASS}
              >
                <option value="">Select a source…</option>
                {sources.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.original_filename || shortId(s.id)} ({s.source_type})
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Source version" htmlFor="link-source-version-input">
              <select
                id="link-source-version-input"
                aria-label="link source version"
                value={linkVersionId}
                onChange={(e) => {
                  setLinkVersionId(e.target.value);
                  setCandidate(null);
                }}
                data-testid="link-source-version"
                className={FIELD_CONTROL_CLASS}
              >
                <option value="">Select a version…</option>
                {sourceVersions.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version_no} — {v.status}/{v.processing_status}
                  </option>
                ))}
              </select>
            </Field>
          </div>

          {linkVersionId ? (
            <div className="grid gap-5 xl:grid-cols-[minmax(0,1.55fr)_minmax(18rem,1fr)]">
              <div className="min-w-0 overflow-x-auto border border-rule bg-paper/40 p-3">
                <DocumentViewer
                  versionId={linkVersionId}
                  workspaceId={ws}
                  onRegionSelect={(sel) => setCandidate(sel)}
                />
              </div>

              <aside className="min-w-0">
                {candidate ? (
                  <div
                    data-testid="link-candidate"
                    aria-label="Selected evidence candidate"
                    className="border border-rule bg-paper/70 p-4 shadow-ledger sm:p-5"
                  >
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <p className="ledger-kicker">Selected evidence candidate</p>
                      <Badge tone={candidateLow ? "warning" : "neutral"}>
                        {candidateLow ? "low confidence" : "region selected"}
                      </Badge>
                    </div>
                    <dl className="mt-4 space-y-3 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
                      <div>
                        <dt>Source version</dt>
                        <dd
                          data-testid="candidate-source-version"
                          className="mt-1 break-all normal-case tracking-normal text-ink"
                        >
                          {candidate.versionId}
                        </dd>
                      </div>
                      <div>
                        <dt>Page</dt>
                        <dd
                          data-testid="candidate-page"
                          className="mt-1 break-all normal-case tracking-normal text-ink"
                        >
                          {candidate.pageId}
                        </dd>
                      </div>
                      <div>
                        <dt>Region</dt>
                        <dd
                          data-testid="candidate-region"
                          className="mt-1 break-all normal-case tracking-normal text-ink"
                        >
                          {candidate.region.id}
                        </dd>
                      </div>
                      <div>
                        <dt>Bounding box (pt)</dt>
                        <dd className="mt-1 normal-case tracking-normal text-ink">
                          [{candidate.region.bbox.join(", ")}]
                        </dd>
                      </div>
                      <div>
                        <dt>Confidence</dt>
                        <dd
                          data-testid="candidate-confidence"
                          className="mt-1 normal-case tracking-normal text-ink"
                        >
                          {candidate.region.confidence ?? "—"}
                          {candidateLow
                            ? " — low-confidence extraction; visual verification required before confirm"
                            : ""}
                        </dd>
                      </div>
                      <div>
                        <dt>Text</dt>
                        <dd className="mt-1 normal-case tracking-normal text-ink">
                          {candidate.region.effective_text ||
                            candidate.region.normalized_text ||
                            "—"}
                        </dd>
                      </div>
                    </dl>

                    <div className="mt-5 border-t border-rule/70 pt-4">
                      <Field label="Evidence role" htmlFor="link-role-input">
                        <select
                          id="link-role-input"
                          aria-label="evidence role"
                          value={role}
                          onChange={(e) => setRole(e.target.value)}
                          data-testid="link-role"
                          className={FIELD_CONTROL_CLASS}
                        >
                          {EVIDENCE_ROLES.map((r) => (
                            <option key={r} value={r}>
                              {r}
                            </option>
                          ))}
                        </select>
                      </Field>
                      <div className="mt-4 flex flex-wrap gap-2">
                        <Button
                          onClick={() => void proposeLink()}
                          disabled={proposing}
                          data-testid="link-propose"
                        >
                          Propose link
                        </Button>
                        <Button
                          variant="quiet"
                          onClick={() => setCandidate(null)}
                          data-testid="candidate-clear"
                        >
                          Clear candidate
                        </Button>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="border border-dashed border-rule px-5 py-10 text-center">
                    <p className="font-display text-xl text-ink">No region selected</p>
                    <p className="mx-auto mt-2 max-w-sm text-sm leading-6 text-ink-soft">
                      Select a region in the document to prepare a candidate. The exact page,
                      region, and confidence will be preserved before proposal.
                    </p>
                  </div>
                )}
              </aside>
            </div>
          ) : (
            <div className="border border-dashed border-rule px-5 py-10 text-center">
              <p className="font-display text-xl text-ink">No version open</p>
              <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-ink-soft">
                Select a source version to open the document viewer and begin a manual evidence
                link.
              </p>
            </div>
          )}

          {proposeMessage ? (
            <p
              data-testid="propose-message"
              className="border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
            >
              {proposeMessage}
            </p>
          ) : null}
          {proposeError ? <ApiErrorView error={proposeError} /> : null}
        </div>
      </LedgerPanel>
    </div>
  );
}

function isSummaryEvidence(link: LinkDto): boolean {
  return (link.status === "confirmed" || link.status === "proposed")
    && (link.target_type === "region" || link.target_type === "table_cell");
}

function LinkRow({
  link,
  region,
  ws,
  caseId,
  integrityAvailable,
  onMutated,
}: {
  link: LinkDto;
  region: RegionMeta | null;
  ws: string;
  caseId: string;
  integrityAvailable: boolean;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [reason, setReason] = useState("");
  const [visualVerified, setVisualVerified] = useState(false);
  const [verification, setVerification] = useState<ValueVerification | null>(null);
  const [verificationAvailable, setVerificationAvailable] = useState(false);
  const [verificationRefresh, setVerificationRefresh] = useState(0);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [actionMessage, setActionMessage] = useState("");
  const low = region ? isLowConfidence(region.confidence, region.needs_visual_verification) : false;

  async function act(kind: "confirm" | "reject"): Promise<void> {
    setBusy(true);
    setActionError(null);
    setActionMessage("");
    try {
      const response = await apiFetch<{ status: string }>(`/links/${link.id}/${kind}?workspace_id=${ws}&case_id=${caseId}`, {
        method: "POST",
        body: kind === "confirm" ? { reason, visual_verified: visualVerified, ...(verification ? { verification_id: verification.id } : {}) } : { reason },
      });
      setReason("");
      setActionMessage(`link ${response.status}`);
      await onMutated();
    } catch (e) {
      // A failed confirmation must never look successful: the authoritative
      // link row is left untouched and the error is shown inline.
      setActionError(e as ApiError);
      if (kind === "confirm") { setVerification(null); setVerificationRefresh((prev) => prev + 1); }
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      id={`evidence-link-${link.id}`}
      tabIndex={-1}
      data-testid={`link-${link.id}`}
      aria-label={`Evidence link ${link.id}`}
      className="border border-rule bg-paper/55 p-4 shadow-ledger sm:p-5"
    >
      <div className="flex flex-wrap items-center gap-2">
        <Badge
          data-testid={`link-status-${link.id}`}
          tone={LINK_STATUS_TONES[link.status] ?? "neutral"}
        >
          {link.status}
        </Badge>
        <span className="font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
          role: <strong data-testid={`link-role-${link.id}`} className="text-ink">{link.role}</strong>
        </span>
        <span className="font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
          target: {link.target_type}:{shortId(link.target_id)}
        </span>
      </div>

      <p
        data-testid={`link-provenance-${link.id}`}
        className="mt-3 break-words border-l-2 border-accent/30 pl-3 font-mono text-[0.6rem] leading-5 text-ink-soft"
      >
        source version: {shortId(link.source_version_id)}
        {region ? ` · page: ${shortId(region.page_id)} · region: ${shortId(region.id)}` : ""}
        {typeof link.visual_verified === "boolean"
          ? ` · visually verified: ${link.visual_verified ? "yes" : "no"}`
          : ""}
        {link.reviewer ? ` · reviewer: ${link.reviewer}` : ""}
      </p>
      {region ? (
        <p
          data-testid={`link-confidence-${link.id}`}
          className="mt-2 break-words text-sm leading-6 text-ink-soft"
        >
          confidence: {region.confidence ?? "—"}
          {low ? " — low-confidence extraction; remains visibly low-confidence" : ""}
          {region.normalized_text ? ` · “${region.normalized_text}”` : ""}
        </p>
      ) : null}
      {link.status === "confirmed" ? <p className="mt-3 text-xs text-ink-soft">Recorded confirmation. Legacy or stale target bindings cannot establish current readiness; see the server material gates.</p> : null}

      {link.status === "proposed" ? (
        <div className="mt-4 border-t border-rule/70 pt-4">
          {link.target_type === "region" || link.target_type === "table_cell" ? <EvidenceValueVerification
            workspaceId={ws} caseId={caseId} target={{ source_version_id: link.source_version_id, target_type: link.target_type, target_id: link.target_id }}
            initialValue={region?.effective_text || region?.normalized_text || region?.raw_text || ""} label={link.id}
            lowConfidence={low} disabled={busy} selectedVerificationId={verification?.id ?? ""} refreshToken={verificationRefresh}
            onSelect={setVerification} onAvailability={setVerificationAvailable} /> : null}
          <Field label="Review reason" htmlFor={`link-reason-input-${link.id}`}>
            <input
              id={`link-reason-input-${link.id}`}
              aria-label={`review reason for ${link.id}`}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              data-testid={`link-reason-${link.id}`}
              className={FIELD_CONTROL_CLASS}
            />
          </Field>
          <div className="mt-4 flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-2 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
              <input
                type="checkbox"
                checked={visualVerified}
                onChange={(e) => setVisualVerified(e.target.checked)}
                data-testid={`link-visual-${link.id}`}
                className="h-3.5 w-3.5 rounded-sm border border-rule accent-accent"
              />
              Visually verified
            </label>
            <div className="flex flex-wrap gap-2">
              <Button
                onClick={() => void act("confirm")}
                disabled={busy || !integrityAvailable || ((link.target_type === "region" || link.target_type === "table_cell") && !verificationAvailable) || (low && (!visualVerified || !verification?.visually_verified))}
                data-testid={`link-confirm-${link.id}`}
                title={
                  low && (!visualVerified || !verification?.visually_verified)
                    ? "Low-confidence extraction requires a current durable visual verification and explicit link confirmation"
                    : undefined
                }
              >
                Confirm
              </Button>
              <Button
                variant="secondary"
                onClick={() => void act("reject")}
                disabled={busy}
                data-testid={`link-reject-${link.id}`}
              >
                Reject
              </Button>
            </div>
          </div>
        </div>
      ) : null}

      {actionMessage ? (
        <p
          data-testid={`link-message-${link.id}`}
          className="mt-3 border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
        >
          {actionMessage}
        </p>
      ) : null}
      {actionError ? (
        <div className="mt-3">
          <ApiErrorView error={actionError} />
        </div>
      ) : null}
    </li>
  );
}
