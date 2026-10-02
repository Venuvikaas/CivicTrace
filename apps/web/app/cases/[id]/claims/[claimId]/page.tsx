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
import { DocumentViewer } from "../../../../../components/viewer/DocumentViewer";
import type {
  SelectedRegion,
  SourceSummary,
  SourceVersionSummary,
} from "../../../../../components/viewer/types";
import { ApiError, apiFetch } from "../../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../../lib/api-state";
import { useCase } from "../../../../../lib/workspace-context";

/** Backend evidence-role vocabulary (civictrace/domain/claims.py EVIDENCE_ROLES). */
const EVIDENCE_ROLES = [
  "supports",
  "contradicts",
  "contextualizes",
  "defines",
  "supersedes",
  "asserted_to_depict",
] as const;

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
  confidence?: number;
  needs_visual_verification?: boolean;
}

function isLowConfidence(confidence: number | undefined, needsVisual: boolean | undefined): boolean {
  return needsVisual === true || (typeof confidence === "number" && confidence < 0.5);
}

/** Nonexistence-safe coverage wording (EXECUTION.md / ADR 011). */
export function coverageLabel(state: string, searchScope?: string): string {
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

  const [claim, setClaim] = useState<ClaimDto | null>(null);
  const [claimLoading, setClaimLoading] = useState(true);
  const [claimError, setClaimError] = useState<ApiError | null>(null);
  const [templates, setTemplates] = useState<TemplateDto[]>([]);
  const [templatesError, setTemplatesError] = useState<ApiError | null>(null);
  const [requirements, setRequirements] = useState<RequirementDto[]>([]);
  const [requirementsError, setRequirementsError] = useState<ApiError | null>(null);
  const [gates, setGates] = useState<string[]>([]);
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
    try {
      const [detail, reqs, readiness, tmpl] = await Promise.all([
        apiFetch<ClaimDto>(`/claims/${claimId}?workspace_id=${ws}`),
        apiFetch<{ items: RequirementDto[] }>(`/claims/${claimId}/requirements?workspace_id=${ws}`),
        apiFetch<{ unmet_gates: string[] }>(
          `/claims/${claimId}/readiness?workspace_id=${ws}&case_id=${caseId}`,
        ),
        apiFetch<{ items: TemplateDto[] }>(`/templates?workspace_id=${ws}`),
      ]);
      if (my !== requestSeq.current) return;
      setClaim(detail);
      setClaimError(null);
      setRequirements(reqs.items);
      setGates(readiness.unmet_gates);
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
    void refreshContext();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [claimId, ws, caseId]);

  // Viewer picker: load sources once, then versions for the chosen source.
  useEffect(() => {
    let cancelled = false;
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

  if (claimLoading) return <LoadingState message="Loading claim…" />;
  if (claimError) return <ApiErrorView error={claimError} />;
  if (!claim) return <p data-testid="claim-empty">Claim not found.</p>;

  const candidateLow = candidate
    ? isLowConfidence(candidate.region.confidence, candidate.region.needs_visual_verification)
    : false;

  return (
    <main>
      <h1 data-testid="claim-title">{claim.title}</h1>
      <p data-testid="claim-meta">
        state: {claim.state} · version {claim.version_no}
        {template ? ` · type: ${template.claim_type} · template: ${template.template_key}@${template.version}` : ""}
        {claim.owner ? ` · owner: ${claim.owner}` : ""}
        {claim.consequence_level ? ` · consequence: ${claim.consequence_level}` : ""}
      </p>

      {currentVersion ? (
        <section aria-label="Current version">
          <h2>Current version (v{currentVersion.version_no})</h2>
          <p data-testid="claim-wording">{currentVersion.wording}</p>
          {currentVersion.reason ? <p>reason: {currentVersion.reason}</p> : null}
          {currentVersion.template_version ? (
            <p>template version: {currentVersion.template_version}</p>
          ) : null}
        </section>
      ) : null}

      {template?.evidence_classes && template.evidence_classes.length > 0 ? (
        <section aria-label="Template evidence classes">
          <h2>Template evidence classes</h2>
          <ul>
            {template.evidence_classes.map((ec) => (
              <li key={ec.key}>
                {ec.key}
                {ec.description ? ` — ${ec.description}` : ""}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section aria-label="Requirements">
        <h2>Evidence requirements</h2>
        {requirementsError ? <ApiErrorView error={requirementsError} /> : null}
        <ul>
          {requirements.map((req) => (
            <li key={req.id} data-testid={`requirement-${req.requirement_key}`}>
              <strong>{req.requirement_key}</strong> ({req.expected_class})
              {req.required ? " — required" : " — optional"}
              {req.cardinality ? ` · cardinality: ${req.cardinality}` : ""}
              {req.rationale ? ` · ${req.rationale}` : ""}
              <br />
              coverage:{" "}
              <span data-testid={`coverage-${req.requirement_key}`}>
                {req.coverage
                  ? coverageLabel(req.coverage.state, req.coverage.search_scope)
                  : coverageLabel("not_searched")}
              </span>
              {req.coverage?.notes ? ` · notes: ${req.coverage.notes}` : ""}
              {req.coverage?.request_id ? ` · request: ${req.coverage.request_id}` : ""}
            </li>
          ))}
        </ul>
        {gates.length > 0 ? (
          <div>
            <h3>Readiness gates</h3>
            <ul>
              {gates.map((g) => (
                <li key={g}>{g}</li>
              ))}
            </ul>
          </div>
        ) : (
          <p data-testid="gates-clear">No unmet readiness gates reported.</p>
        )}
      </section>

      <section aria-label="Version history">
        <h2>Version history</h2>
        <ul>
          {claim.versions.map((v) => (
            <li key={v.id}>
              v{v.version_no}: {v.wording} [{v.reason || "no reason recorded"}]
            </li>
          ))}
        </ul>
        <h3>New version</h3>
        <label>
          Wording{" "}
          <input
            aria-label="new wording"
            value={newWording}
            onChange={(e) => setNewWording(e.target.value)}
            data-testid="version-wording"
          />
        </label>{" "}
        <label>
          Reason{" "}
          <input
            aria-label="version reason"
            value={newReason}
            onChange={(e) => setNewReason(e.target.value)}
            data-testid="version-reason"
          />
        </label>{" "}
        <button onClick={() => void saveVersion()} disabled={versionSaving} data-testid="version-save">
          Save version
        </button>
        <h3>Adapt template</h3>
        <label>
          Template{" "}
          <select
            aria-label="adapt template"
            value={adaptKey}
            onChange={(e) => setAdaptKey(e.target.value)}
            data-testid="adapt-template"
          >
            <option value="">Select a template…</option>
            {templates.map((t) => (
              <option key={t.id} value={t.template_key}>
                {t.template_key} ({t.claim_type})
              </option>
            ))}
          </select>
        </label>{" "}
        <label>
          Reason{" "}
          <input
            aria-label="adapt reason"
            value={adaptReason}
            onChange={(e) => setAdaptReason(e.target.value)}
            data-testid="adapt-reason"
          />
        </label>{" "}
        <button onClick={() => void adaptTemplate()} disabled={versionSaving || !adaptKey} data-testid="adapt-save">
          Adapt
        </button>
        {versionMessage ? <p data-testid="version-message">{versionMessage}</p> : null}
        {versionError ? <ApiErrorView error={versionError} /> : null}
        {templatesError ? <ApiErrorView error={templatesError} /> : null}
      </section>

      <section aria-label="Evidence links">
        <h2>Evidence links</h2>
        {linksLoading ? <p data-testid="links-loading">Loading links…</p> : null}
        {linksError ? <ApiErrorView error={linksError} /> : null}
        {links.length === 0 && !linksLoading ? (
          <p data-testid="links-empty">No evidence links on the current version yet.</p>
        ) : null}
        <ul>
          {links.map((lnk) => (
            <LinkRow
              key={lnk.id}
              link={lnk}
              region={lnk.target_type === "region" ? (linkRegions[lnk.id] ?? null) : null}
              ws={ws}
              caseId={caseId}
              onMutated={() => (currentVersion ? refreshLinks(currentVersion.id) : Promise.resolve())}
            />
          ))}
        </ul>
      </section>

      <section aria-label="Linking workspace">
        <h2>Link a region</h2>
        {pickerError ? <ApiErrorView error={pickerError} /> : null}
        <label>
          Source{" "}
          <select
            aria-label="link source"
            value={sourceId}
            onChange={(e) => {
              setSourceId(e.target.value);
              setCandidate(null);
            }}
            data-testid="link-source"
          >
            <option value="">Select a source…</option>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.original_filename || shortId(s.id)} ({s.source_type})
              </option>
            ))}
          </select>
        </label>{" "}
        <label>
          Source version{" "}
          <select
            aria-label="link source version"
            value={linkVersionId}
            onChange={(e) => {
              setLinkVersionId(e.target.value);
              setCandidate(null);
            }}
            data-testid="link-source-version"
          >
            <option value="">Select a version…</option>
            {sourceVersions.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version_no} — {v.status}/{v.processing_status}
              </option>
            ))}
          </select>
        </label>
        {linkVersionId ? (
          <DocumentViewer
            versionId={linkVersionId}
            workspaceId={ws}
            onRegionSelect={(sel) => setCandidate(sel)}
          />
        ) : (
          <p>Select a source version to open the viewer.</p>
        )}
        {candidate ? (
          <div data-testid="link-candidate" aria-label="Selected evidence candidate">
            <h3>Selected evidence candidate</h3>
            <dl>
              <dt>Source version</dt>
              <dd data-testid="candidate-source-version">{candidate.versionId}</dd>
              <dt>Page</dt>
              <dd data-testid="candidate-page">{candidate.pageId}</dd>
              <dt>Region</dt>
              <dd data-testid="candidate-region">{candidate.region.id}</dd>
              <dt>Bounding box (pt)</dt>
              <dd>[{candidate.region.bbox.join(", ")}]</dd>
              <dt>Confidence</dt>
              <dd data-testid="candidate-confidence">
                {candidate.region.confidence ?? "—"}
                {candidateLow ? " — low-confidence extraction; visual verification required before confirm" : ""}
              </dd>
              <dt>Text</dt>
              <dd>
                {candidate.region.effective_text || candidate.region.normalized_text || "—"}
              </dd>
            </dl>
            <label>
              Evidence role{" "}
              <select
                aria-label="evidence role"
                value={role}
                onChange={(e) => setRole(e.target.value)}
                data-testid="link-role"
              >
                {EVIDENCE_ROLES.map((r) => (
                  <option key={r} value={r}>
                    {r}
                  </option>
                ))}
              </select>
            </label>{" "}
            <button
              onClick={() => void proposeLink()}
              disabled={proposing}
              data-testid="link-propose"
            >
              Propose link
            </button>{" "}
            <button onClick={() => setCandidate(null)} data-testid="candidate-clear">
              Clear candidate
            </button>
          </div>
        ) : null}
        {proposeMessage ? <p data-testid="propose-message">{proposeMessage}</p> : null}
        {proposeError ? <ApiErrorView error={proposeError} /> : null}
      </section>
    </main>
  );
}

function LinkRow({
  link,
  region,
  ws,
  caseId,
  onMutated,
}: {
  link: LinkDto;
  region: RegionMeta | null;
  ws: string;
  caseId: string;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [reason, setReason] = useState("");
  const [visualVerified, setVisualVerified] = useState(false);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<ApiError | null>(null);
  const [actionMessage, setActionMessage] = useState("");
  const low = region ? isLowConfidence(region.confidence, region.needs_visual_verification) : false;

  async function act(kind: "confirm" | "reject"): Promise<void> {
    setBusy(true);
    setActionError(null);
    setActionMessage("");
    try {
      await apiFetch(`/links/${link.id}/${kind}?workspace_id=${ws}&case_id=${caseId}`, {
        method: "POST",
        body: kind === "confirm" ? { reason, visual_verified: visualVerified } : { reason },
      });
      setReason("");
      setActionMessage(kind === "confirm" ? "link confirmed" : "link rejected");
      await onMutated();
    } catch (e) {
      // A failed confirmation must never look successful: the authoritative
      // link row is left untouched and the error is shown inline.
      setActionError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li data-testid={`link-${link.id}`} aria-label={`Evidence link ${link.id}`}>
      <p>
        <strong data-testid={`link-status-${link.id}`}>{link.status}</strong> · role:{" "}
        <span data-testid={`link-role-${link.id}`}>{link.role}</span> · target: {link.target_type}:
        {shortId(link.target_id)}
      </p>
      <p data-testid={`link-provenance-${link.id}`}>
        source version: {shortId(link.source_version_id)}
        {region ? ` · page: ${shortId(region.page_id)} · region: ${shortId(region.id)}` : ""}
        {typeof link.visual_verified === "boolean"
          ? ` · visually verified: ${link.visual_verified ? "yes" : "no"}`
          : ""}
        {link.reviewer ? ` · reviewer: ${link.reviewer}` : ""}
      </p>
      {region ? (
        <p data-testid={`link-confidence-${link.id}`}>
          confidence: {region.confidence ?? "—"}
          {low ? " — low-confidence extraction; remains visibly low-confidence" : ""}
          {region.normalized_text ? ` · “${region.normalized_text}”` : ""}
        </p>
      ) : null}
      {link.status === "proposed" ? (
        <div>
          <label>
            Review reason{" "}
            <input
              aria-label={`review reason for ${link.id}`}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              data-testid={`link-reason-${link.id}`}
            />
          </label>{" "}
          <label>
            <input
              type="checkbox"
              checked={visualVerified}
              onChange={(e) => setVisualVerified(e.target.checked)}
              data-testid={`link-visual-${link.id}`}
            />{" "}
            Visually verified
          </label>{" "}
          <button
            onClick={() => void act("confirm")}
            disabled={busy || (low && !visualVerified)}
            data-testid={`link-confirm-${link.id}`}
            title={low && !visualVerified ? "Low-confidence extraction requires visual verification" : undefined}
          >
            Confirm
          </button>{" "}
          <button onClick={() => void act("reject")} disabled={busy} data-testid={`link-reject-${link.id}`}>
            Reject
          </button>
        </div>
      ) : null}
      {actionMessage ? <p data-testid={`link-message-${link.id}`}>{actionMessage}</p> : null}
      {actionError ? <ApiErrorView error={actionError} /> : null}
    </li>
  );
}
