"use client";

/* T4 review / challenge workflow (frontend vertical slice).
 *
 * Human-initiated review only: readiness, challenge snapshot prepare/freeze,
 * challenge decisions, alternatives, disputes, mark-unresolved, and the
 * review queue — all through the real Phase 10 endpoints. No AI mutation,
 * no export/correction/retraction, no approval-policy editing.
 *
 * Backend vocabulary used exactly (domain/review.py, routers_review.py):
 * - CHALLENGE_DECISIONS: challenge_approved | request_evidence
 * - SNAPSHOT_STATUSES: active | superseded | decided
 * - ALTERNATIVE_STATUSES: proposed | under_review | rejected | plausible | unresolved
 *   (decide targets: rejected | plausible | unresolved)
 * - DISPUTE_STATUSES: open | resolved | withdrawn
 * Claim transitions (reviewed/disputed/unresolved/approved_for_export/...)
 * are performed server-side only; this UI renders the resulting state.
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
import { DocumentViewer } from "../../../../components/viewer/DocumentViewer";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";
import { ReviewMaterialStatus, readReviewStatus, type FullReadiness, type ReviewMetadata, type ReviewStatus } from "../../../../components/ReviewMaterialStatus";

/** Backend challenge-decision vocabulary (domain/review.py CHALLENGE_DECISIONS). */
const CHALLENGE_DECISIONS = ["challenge_approved", "request_evidence"] as const;
/** Backend alternative-decision vocabulary (application/review.py decide_alternative). */
const ALTERNATIVE_DECISIONS = ["rejected", "plausible", "unresolved"] as const;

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

const SNAPSHOT_STATUS_TONES: Record<string, BadgeTone> = {
  active: "accent",
  decided: "success",
  superseded: "warning",
};

const LINK_STATUS_TONES: Record<string, BadgeTone> = {
  proposed: "neutral",
  confirmed: "success",
  rejected: "danger",
  superseded: "warning",
};

const LINK_ROLE_TONES: Record<string, BadgeTone> = {
  supports: "success",
  contradicts: "danger",
  contextualizes: "neutral",
  defines: "neutral",
  supersedes: "warning",
  asserted_to_depict: "neutral",
};

const ALTERNATIVE_STATUS_TONES: Record<string, BadgeTone> = {
  proposed: "warning",
  under_review: "accent",
  rejected: "danger",
  plausible: "success",
  unresolved: "warning",
};

const DISPUTE_STATUS_TONES: Record<string, BadgeTone> = {
  open: "danger",
  resolved: "success",
  withdrawn: "neutral",
};

interface ClaimVersionDto {
  id: string;
  version_no: number;
  wording: string;
  reason: string;
}

interface ClaimDto {
  id: string;
  title: string;
  state: string;
  version_no: number;
  versions: ClaimVersionDto[];
}

interface RequirementDto {
  id: string;
  requirement_key: string;
  expected_class: string;
  required: boolean;
  coverage: { state: string } | null;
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
  confidence?: number;
  needs_visual_verification?: boolean;
  normalized_text?: string;
}

interface SnapshotDto {
  id: string;
  status: string;
  version_no: number;
}

interface FreshnessDto {
  fresh: boolean;
  reasons: string[];
  status: string;
}

interface DecisionDto {
  id: string;
  review_type: string;
  decision: string;
  reviewer?: string;
  reasons?: unknown;
}

interface AlternativeDto {
  id: string;
  text: string;
  category?: string;
  status: string;
  decided_by?: string | null;
}

interface DisputeDto {
  id: string;
  statement: string;
  status: string;
  raised_by?: string;
  resolution?: string | null;
}

interface QueueDto {
  claims: { id: string; title: string; state: string; version_no: number }[];
  disputes: { id: string; claim_id: string; statement: string }[];
  alternatives: { id: string; claim_id: string; status: string }[];
  snapshots: { id: string; claim_id: string; version_no: number }[];
}

function shortId(id: string): string {
  return id.length > 8 ? id.slice(0, 8) : id;
}

function isLowConfidence(region: RegionMeta | null): boolean {
  if (!region) return false;
  return region.needs_visual_verification === true ||
    (typeof region.confidence === "number" && region.confidence < 0.8);
}

export default function ChallengePage(): React.JSX.Element {
  const { workspaceId: ws, caseId } = useCase();
  return <CaseChallenge key={JSON.stringify([ws, caseId])} ws={ws} caseId={caseId} />;
}

function CaseChallenge({ ws, caseId }: { ws: string; caseId: string }): React.JSX.Element {
  const [claimInput, setClaimInput] = useState("");
  const [claimId, setClaimId] = useState("");

  const [queue, setQueue] = useState<QueueDto | null>(null);
  const [queueError, setQueueError] = useState<ApiError | null>(null);

  const [claim, setClaim] = useState<ClaimDto | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [contextError, setContextError] = useState<ApiError | null>(null);
  const [gates, setGates] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
  const [reviewStatus, setReviewStatus] = useState<ReviewStatus | null>(null);
  const [reviewError, setReviewError] = useState<ApiError | null>(null);
  const [requirements, setRequirements] = useState<RequirementDto[]>([]);
  const [links, setLinks] = useState<LinkDto[]>([]);
  const [linkRegions, setLinkRegions] = useState<Record<string, RegionMeta>>({});
  const [decisions, setDecisions] = useState<DecisionDto[]>([]);
  const [alternatives, setAlternatives] = useState<AlternativeDto[]>([]);
  const [disputes, setDisputes] = useState<DisputeDto[]>([]);

  const [snapshot, setSnapshot] = useState<SnapshotDto | null>(null);
  const [freshness, setFreshness] = useState<FreshnessDto | null>(null);
  const [snapshotMessage, setSnapshotMessage] = useState("");
  const [snapshotError, setSnapshotError] = useState<ApiError | null>(null);
  const [snapshotBusy, setSnapshotBusy] = useState(false);

  // Challenge decision form.
  const [decision, setDecision] = useState<string>("challenge_approved");
  const [decisionReason, setDecisionReason] = useState("");
  const [conflictDeclared, setConflictDeclared] = useState(false);
  const [decisionMessage, setDecisionMessage] = useState("");
  const [decisionError, setDecisionError] = useState<ApiError | null>(null);
  const [deciding, setDeciding] = useState(false);

  // Alternative form.
  const [altText, setAltText] = useState("");
  const [altCategory, setAltCategory] = useState("");
  const [altMessage, setAltMessage] = useState("");
  const [altError, setAltError] = useState<ApiError | null>(null);
  const [altBusy, setAltBusy] = useState(false);

  // Dispute form.
  const [disputeStatement, setDisputeStatement] = useState("");
  const [disputeMessage, setDisputeMessage] = useState("");
  const [disputeError, setDisputeError] = useState<ApiError | null>(null);
  const [disputeBusy, setDisputeBusy] = useState(false);

  // Mark-unresolved form.
  const [unresolvedReason, setUnresolvedReason] = useState("");
  const [unresolvedMessage, setUnresolvedMessage] = useState("");
  const [unresolvedError, setUnresolvedError] = useState<ApiError | null>(null);
  const [unresolvedBusy, setUnresolvedBusy] = useState(false);

  // Wording approval form (supports challenge approval when policy requires it).
  const [wordingReason, setWordingReason] = useState("");
  const [wordingMessage, setWordingMessage] = useState("");
  const [wordingError, setWordingError] = useState<ApiError | null>(null);
  const [wordingBusy, setWordingBusy] = useState(false);

  // Side-by-side viewer: inspect one linked source version at a time.
  const [inspectVersionId, setInspectVersionId] = useState("");

  const requestSeq = useRef(0);
  const queueSeq = useRef(0);
  // Authoritative identity of the claim whose context is on screen. A
  // mutation refresh for any other claim id is a no-op: it must never
  // increment requestSeq or overwrite the newly selected claim's state.
  const activeClaimId = useRef("");
  // Server-side identity of the snapshot currently shown. Freshness
  // responses are applied only while they still match this id, so a late
  // response can never repopulate state for another claim or snapshot.
  const activeSnapshotId = useRef<string | null>(null);
  const freshnessSeq = useRef(0);

  const currentVersion: ClaimVersionDto | null = claim
    ? (claim.versions.find((v) => v.version_no === claim.version_no) ??
      claim.versions[claim.versions.length - 1] ??
      null)
    : null;

  const refreshSnapshotState = useCallback(
    async (snapshotId: string) => {
      // Tag against the context sequence without incrementing it: any claim
      // switch (openClaim/loadContext) invalidates this response, and the
      // active-snapshot check below drops responses for a replaced snapshot.
      const my = requestSeq.current;
      const freshnessRequest = ++freshnessSeq.current;
      setFreshness(null);
      setSnapshotError(null);
      try {
        const fresh = await apiFetch<FreshnessDto & ReviewMetadata>(
          `/challenge/${snapshotId}/freshness?workspace_id=${ws}&case_id=${caseId}`,
        );
        if (my !== requestSeq.current || freshnessRequest !== freshnessSeq.current) return;
        if (activeSnapshotId.current !== snapshotId) return;
        setFreshness(fresh);
        if ("review_status" in fresh || "material_digest" in fresh) setReviewStatus(readReviewStatus(fresh));
        setSnapshot((prev) => (prev && prev.id === snapshotId ? { ...prev, status: fresh.status } : prev));
      } catch (e) {
        if (my !== requestSeq.current || freshnessRequest !== freshnessSeq.current || activeSnapshotId.current !== snapshotId) return;
        setFreshness(null);
        setSnapshotError(e as ApiError);
      }
    },
    [ws, caseId],
  );

  const loadContext = useCallback(
    async (id: string) => {
      // Blocker guard: a refresh for a claim that is no longer active
      // (e.g. a mutation on claim A resolving after the reviewer opened
      // claim B) is dropped BEFORE touching requestSeq, so it can never
      // invalidate or overwrite the newly selected claim's load.
      if (id !== activeClaimId.current) return;
      const my = (requestSeq.current += 1);
      setContextLoading(true);
      setContextError(null);
      setReviewStatus(null);
      setReviewError(null);
      setReady(false);
      let fullError: ApiError | null = null;
      // NOTE (M1): snapshot/freshness/decision state is intentionally NOT
      // cleared here. Same-claim refreshes after mutations must preserve the
      // frozen snapshot context; only openClaim (a different claim) clears it.
      try {
        const [detail, full, reqs, decs, alts, dsps] = await Promise.all([
          apiFetch<ClaimDto>(`/claims/${id}?workspace_id=${ws}`),
          apiFetch<FullReadiness>(
            `/claims/${id}/readiness/full?workspace_id=${ws}&case_id=${caseId}`,
          ).catch((e: ApiError) => { fullError = e; return null; }),
          apiFetch<{ items: RequirementDto[] }>(`/claims/${id}/requirements?workspace_id=${ws}`),
          apiFetch<{ items: DecisionDto[] }>(
            `/claims/${id}/decisions?workspace_id=${ws}&case_id=${caseId}`,
          ),
          apiFetch<{ items: AlternativeDto[] }>(
            `/claims/${id}/alternatives?workspace_id=${ws}&case_id=${caseId}`,
          ),
          apiFetch<{ items: DisputeDto[] }>(
            `/claims/${id}/disputes?workspace_id=${ws}&case_id=${caseId}`,
          ),
        ]);
        if (my !== requestSeq.current) return;
        setClaim(detail);
        setGates(full?.unmet_gates ?? []);
        setReady(full?.ready === true);
        const status = readReviewStatus(full);
        setReviewStatus(status);
        setReviewError(fullError);
        setRequirements(reqs.items);
        setDecisions(decs.items);
        setAlternatives(alts.items);
        setDisputes(dsps.items);
        const current =
          detail.versions.find((v) => v.version_no === detail.version_no) ??
          detail.versions[detail.versions.length - 1];
        if (status?.snapshot_id && current) {
          activeSnapshotId.current = status.snapshot_id;
          setSnapshot({ id: status.snapshot_id, status: status.snapshot_status ?? "unknown", version_no: current.version_no });
        }
        if (current) {
          const linkBody = await apiFetch<{ items: LinkDto[] }>(
            `/claim-versions/${current.id}/links?workspace_id=${ws}&case_id=${caseId}`,
          );
          if (my !== requestSeq.current) return;
          setLinks(linkBody.items);
          const metas: Record<string, RegionMeta> = {};
          await Promise.all(
            linkBody.items
              .filter((lnk) => lnk.target_type === "region")
              .map(async (lnk) => {
                try {
                  metas[lnk.id] = await apiFetch<RegionMeta>(
                    `/regions/${lnk.target_id}?workspace_id=${ws}`,
                  );
                } catch {
                  // Enrichment only; the authoritative link row renders alone.
                }
              }),
          );
          if (my !== requestSeq.current) return;
          setLinkRegions(metas);
        } else {
          setLinks([]);
          setLinkRegions({});
        }
        if (activeSnapshotId.current) await refreshSnapshotState(activeSnapshotId.current);
      } catch (e) {
        if (my !== requestSeq.current) return;
        setContextError(e as ApiError);
        setClaim(null);
      } finally {
        if (my === requestSeq.current) setContextLoading(false);
      }
    },
    [ws, caseId, refreshSnapshotState],
  );

  const loadQueue = useCallback(async () => {
    const my = (queueSeq.current += 1);
    setQueueError(null);
    try {
      const body = await apiFetch<QueueDto>(`/cases/${caseId}/review-queue?workspace_id=${ws}`);
      if (my !== queueSeq.current) return;
      setQueue(body);
    } catch (e) {
      if (my !== queueSeq.current) return;
      // Preserve the last good queue; surface the failure honestly.
      setQueueError(e as ApiError);
    }
  }, [ws, caseId]);

  // One coherent refresh path for post-mutation state: authoritative
  // claim/review context plus authoritative queue, never optimistic.
  // Refuses stale claims outright so a late mutation refresh cannot even
  // reach loadContext/loadQueue for an inactive claim.
  const refreshAll = useCallback(
    async (id: string) => {
      if (id !== activeClaimId.current) return;
      await loadContext(id);
      await loadQueue();
    },
    [loadContext, loadQueue],
  );

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- Preserve the immediate queue loading/reset before its scope-guarded asynchronous request.
    void loadQueue();
  }, [loadQueue]);

  function openClaim(id: string): void {
    const trimmed = id.trim();
    if (!trimmed) return;
    setClaimId(trimmed);
    setInspectVersionId("");
    // Publish the new authoritative identity BEFORE starting the load, so
    // any in-flight refresh for a previous claim is recognised as stale.
    activeClaimId.current = trimmed;
    // A newly opened claim owns a new snapshot context: drop the previous
    // claim's snapshot/freshness/decision state. Same-claim refreshes
    // (mutations) go through loadContext, which preserves them (M1).
    activeSnapshotId.current = null;
    setSnapshot(null);
    setFreshness(null);
    setSnapshotMessage("");
    setSnapshotError(null);
    setDecisionMessage("");
    setDecisionError(null);
    setReviewStatus(null);
    setReviewError(null);
    setDecisionReason("");
    setConflictDeclared(false);
    void loadContext(trimmed);
  }

  async function prepare(): Promise<void> {
    if (!claimId || !reviewStatus?.material_digest) return;
    const selectedClaim = claimId;
    setSnapshotBusy(true);
    setSnapshotError(null);
    setSnapshotMessage("");
    try {
      const body = await apiFetch<SnapshotDto>(
        `/claims/${claimId}/challenge/prepare?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST" },
      );
      if (activeClaimId.current !== selectedClaim) return;
      setSnapshot(body);
      activeSnapshotId.current = body.id;
      setSnapshotMessage(`frozen snapshot ${shortId(body.id)} (claim v${body.version_no}, ${body.status})`);
      await refreshSnapshotState(body.id);
      await refreshAll(selectedClaim);
    } catch (e) {
      if (activeClaimId.current === selectedClaim) setSnapshotError(e as ApiError);
    } finally {
      setSnapshotBusy(false);
    }
  }

  async function decide(): Promise<void> {
    if (!snapshot || !reviewStatus?.material_digest || reviewStatus.snapshot_id !== snapshot.id || freshness?.fresh !== true) return;
    const selectedClaim = claimId;
    const selectedSnapshot = snapshot.id;
    setDeciding(true);
    setDecisionError(null);
    setDecisionMessage("");
    try {
      const body = await apiFetch<{ id: string; decision: string }>(
        `/challenge/${snapshot.id}/decide?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { decision, reason: decisionReason, conflict_declared: conflictDeclared } },
      );
      if (activeClaimId.current !== selectedClaim || activeSnapshotId.current !== selectedSnapshot) return;
      await refreshSnapshotState(snapshot.id);
      await refreshAll(claimId);
      // Set after the authoritative refresh: the recorded outcome must
      // remain visible and can never be erased by the context reload.
      if (activeClaimId.current === selectedClaim) setDecisionMessage(`recorded ${body.decision} (${shortId(body.id)})`);
    } catch (e) {
      // A failed decision (stale snapshot, unmet gates, self-review,
      // missing reason) must never look successful: the error is set after
      // the authoritative snapshot/claim reload, and no success message
      // is ever written on this path.
      if (activeClaimId.current !== selectedClaim || activeSnapshotId.current !== selectedSnapshot) return;
      await refreshSnapshotState(snapshot.id);
      await refreshAll(claimId);
      if (activeClaimId.current === selectedClaim) setDecisionError(e as ApiError);
    } finally {
      setDeciding(false);
    }
  }

  async function addAlternative(): Promise<void> {
    if (!claimId) return;
    setAltBusy(true);
    setAltError(null);
    setAltMessage("");
    try {
      const body = await apiFetch<{ id: string }>(
        `/claims/${claimId}/alternatives?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { text: altText, category: altCategory } },
      );
      setAltText("");
      setAltCategory("");
      setAltMessage(`proposed alternative ${shortId(body.id)}`);
      await refreshAll(claimId);
    } catch (e) {
      setAltError(e as ApiError);
    } finally {
      setAltBusy(false);
    }
  }

  async function openDispute(): Promise<void> {
    if (!claimId) return;
    setDisputeBusy(true);
    setDisputeError(null);
    setDisputeMessage("");
    try {
      const body = await apiFetch<{ id: string }>(
        `/claims/${claimId}/disputes?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { statement: disputeStatement } },
      );
      setDisputeStatement("");
      setDisputeMessage(`opened dispute ${shortId(body.id)}`);
      await refreshAll(claimId);
    } catch (e) {
      setDisputeError(e as ApiError);
    } finally {
      setDisputeBusy(false);
    }
  }

  async function markUnresolved(): Promise<void> {
    if (!claimId) return;
    setUnresolvedBusy(true);
    setUnresolvedError(null);
    setUnresolvedMessage("");
    try {
      const body = await apiFetch<{ id: string; state: string }>(
        `/claims/${claimId}/unresolved?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { reason: unresolvedReason } },
      );
      setUnresolvedReason("");
      setUnresolvedMessage(`claim marked ${body.state}`);
      await refreshAll(claimId);
    } catch (e) {
      setUnresolvedError(e as ApiError);
    } finally {
      setUnresolvedBusy(false);
    }
  }

  async function approveWording(): Promise<void> {
    if (!currentVersion || !reviewStatus?.material_digest) return;
    setWordingBusy(true);
    setWordingError(null);
    setWordingMessage("");
    try {
      const body = await apiFetch<{ id: string; decision: string }>(
        `/claim-versions/${currentVersion.id}/wording-approval?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { reason: wordingReason } },
      );
      setWordingReason("");
      setWordingMessage(`recorded ${body.decision}`);
      await refreshAll(claimId);
    } catch (e) {
      setWordingError(e as ApiError);
    } finally {
      setWordingBusy(false);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Case workspace / Review"
        title="Challenge pane"
        description="Freeze the review snapshot, test the claim against linked evidence, and record authorized review decisions."
        actions={<Badge tone="accent">Human review only</Badge>}
      />

      <p className="border-y border-rule/70 py-3 text-sm leading-6 text-ink-soft">
        Readiness, snapshot identity, and claim state are shown as returned by the backend. No
        decision is applied locally, and no AI output is treated as evidence.
      </p>

      <LedgerPanel aria-label="Review queue">
        <PanelHeader
          eyebrow="01 / Review queue"
          title="Awaiting review"
          description="Claims and review items returned for this case. Opening an item loads its authoritative context."
          actions={
            <Badge tone="neutral">
              {queue ? `${queue.claims.length} claim(s)` : "loading"}
            </Badge>
          }
        />
        <div className="grid lg:grid-cols-[minmax(0,1.35fr)_minmax(18rem,0.8fr)]">
          <div className="min-w-0">
            {queueError ? (
              <div className="px-5 py-4 sm:px-6">
                <ApiErrorView error={queueError} />
              </div>
            ) : null}
            {!queue && !queueError ? (
              <div className="px-5 py-5 sm:px-6">
                <LoadingState message="Loading review queue…" />
              </div>
            ) : null}
            {queue && queue.claims.length === 0 ? (
              <p
                data-testid="queue-empty"
                className="border-b border-rule/70 px-5 py-8 text-sm leading-6 text-ink-soft sm:px-6"
              >
                No claims awaiting review in this case.
              </p>
            ) : null}
            {queue && queue.claims.length > 0 ? (
              <ol className="divide-y divide-rule/70 border-b border-rule/70 lg:border-b-0">
                {queue.claims.map((q) => (
                  <li
                    key={q.id}
                    data-testid={`queue-claim-${q.id}`}
                    className="flex flex-wrap items-center justify-between gap-4 px-5 py-4 sm:px-6"
                  >
                    <div className="min-w-0">
                      <p className="break-words font-display text-xl leading-7 text-ink">{q.title}</p>
                      <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
                        {q.state} · v{q.version_no} · {q.id}
                      </p>
                    </div>
                    <Button
                      variant="secondary"
                      onClick={() => {
                        setClaimInput(q.id);
                        openClaim(q.id);
                      }}
                      data-testid={`queue-open-${q.id}`}
                    >
                      Open
                    </Button>
                  </li>
                ))}
              </ol>
            ) : null}
          </div>

          <div className="min-w-0 border-t border-rule/70 bg-paper-deep/20 px-5 py-5 sm:px-6 lg:border-l lg:border-t-0">
            <p className="ledger-kicker">Attention</p>
            {queue &&
            (queue.disputes.length > 0 ||
              queue.alternatives.length > 0 ||
              queue.snapshots.length > 0) ? (
              <ul className="mt-3 divide-y divide-rule/70">
                {queue.disputes.map((d) => (
                  <li key={d.id} data-testid={`queue-dispute-${d.id}`} className="py-3">
                    <p className="text-sm leading-6 text-ink">
                      open dispute on claim {shortId(d.claim_id)}: {d.statement}
                    </p>
                    <Button
                      variant="quiet"
                      className="mt-2 px-0"
                      onClick={() => {
                        setClaimInput(d.claim_id);
                        openClaim(d.claim_id);
                      }}
                      data-testid={`queue-open-dispute-${d.id}`}
                    >
                      Open claim
                    </Button>
                  </li>
                ))}
                {queue.alternatives.map((a) => (
                  <li key={a.id} data-testid={`queue-alternative-${a.id}`} className="py-3">
                    <p className="text-sm leading-6 text-ink">
                      undecided alternative ({a.status}) on claim {shortId(a.claim_id)}
                    </p>
                    <Button
                      variant="quiet"
                      className="mt-2 px-0"
                      onClick={() => {
                        setClaimInput(a.claim_id);
                        openClaim(a.claim_id);
                      }}
                      data-testid={`queue-open-alternative-${a.id}`}
                    >
                      Open claim
                    </Button>
                  </li>
                ))}
                {queue.snapshots.map((s) => (
                  <li key={s.id} data-testid={`queue-snapshot-${s.id}`} className="py-3">
                    <p className="text-sm leading-6 text-ink">
                      active snapshot {shortId(s.id)} on claim {shortId(s.claim_id)} (v{s.version_no})
                    </p>
                  </li>
                ))}
              </ul>
            ) : queue ? (
              <p className="mt-3 text-sm leading-6 text-ink-soft">
                No open disputes, undecided alternatives, or active snapshots are reported.
              </p>
            ) : (
              <p className="mt-3 text-sm leading-6 text-ink-soft">
                Attention items appear here after the queue loads.
              </p>
            )}
          </div>
        </div>
      </LedgerPanel>

      <LedgerPanel aria-label="Claim context">
        <PanelHeader
          eyebrow="02 / Claim context"
          title="Load a claim"
          description="Enter a claim ID or open one from the review queue. The returned record is the source of truth for this workspace."
        />
        <div className="p-5 sm:p-6">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-end">
            <Field label="Claim ID" htmlFor="challenge-claim-id-input" className="w-full sm:max-w-md">
              <input
                id="challenge-claim-id-input"
                aria-label="claim id"
                placeholder="claim id"
                value={claimInput}
                onChange={(e) => setClaimInput(e.target.value)}
                data-testid="challenge-claim-id"
                className={FIELD_CONTROL_CLASS}
              />
            </Field>
            <Button onClick={() => openClaim(claimInput)} data-testid="challenge-load">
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
          {claim ? (
            <div data-testid="challenge-claim" className="mt-6 border-t border-rule/70 pt-6">
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="min-w-0">
                  <p
                    data-testid="challenge-claim-title"
                    className="break-words font-display text-2xl leading-8 text-ink"
                  >
                    {claim.title}
                  </p>
                  <p
                    data-testid="challenge-claim-meta"
                    className="mt-2 font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft"
                  >
                    state: {claim.state} · version {claim.version_no}
                  </p>
                </div>
                <Badge tone={CLAIM_STATE_TONES[claim.state] ?? "neutral"}>{claim.state}</Badge>
              </div>
              {currentVersion ? (
                <div
                  data-testid="challenge-wording"
                  className="mt-5 border-l-2 border-accent/35 pl-4"
                >
                  <p className="text-sm leading-6 text-ink">
                    v{currentVersion.version_no}: {currentVersion.wording}
                  </p>
                  <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
                    [{currentVersion.reason || "no reason recorded"}]
                  </p>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </LedgerPanel>

      {claim ? (
        <div className="space-y-6">
          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1.35fr)_minmax(21rem,1fr)]">
            <div className="space-y-6">
            <LedgerPanel aria-label="Readiness">
              <PanelHeader
                eyebrow="03 / Readiness"
                title="Challenge readiness"
                description="Gate results and requirement coverage are returned by the backend without local interpretation."
                actions={
                  <Badge
                    data-testid="readiness-state"
                    tone={ready ? "success" : "warning"}
                  >
                    {ready ? "ready for challenge" : "blocked"}
                  </Badge>
                }
              />
              <div className="p-5 sm:p-6">
                {!reviewStatus ? <p className="text-sm text-ink-soft">Readiness unknown.</p> : gates.length > 0 ? (
                  <ol className="divide-y divide-rule/70 border-y border-rule/70">
                    {gates.map((g, index) => (
                      <li key={g} data-testid={`gate-${g.slice(0, 24)}`} className="flex gap-3 py-3">
                        <span
                          aria-hidden="true"
                          className="font-mono text-[0.58rem] tracking-[0.12em] text-ink-soft/70"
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
                    className="border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
                  >
                    No unmet readiness gates reported.
                  </p>
                )}

                {!reviewStatus || reviewError ? <p className="mt-3 text-xs text-ink-soft">Readiness could not be established. Browsing remains available; authority actions are blocked.</p> : null}
                <div className="mt-6">
                  <p className="ledger-kicker">Requirements</p>
                  {requirements.length === 0 ? (
                    <p className="mt-3 text-sm leading-6 text-ink-soft">
                      No evidence requirements were returned for this claim.
                    </p>
                  ) : (
                    <ul className="mt-3 grid gap-3">
                      {requirements.map((req) => (
                        <li
                          key={req.id}
                          data-testid={`challenge-requirement-${req.requirement_key}`}
                          className="border border-rule bg-paper/50 p-4"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="break-words font-display text-lg leading-6 text-ink">
                              {req.requirement_key}
                            </span>
                            <Badge tone="accent">{req.expected_class}</Badge>
                            <Badge tone={req.required ? "warning" : "neutral"}>
                              {req.required ? "required" : "optional"}
                            </Badge>
                          </div>
                          <p className="mt-2 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
                            coverage: {req.coverage ? req.coverage.state : "not_searched"}
                          </p>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              </div>
              <ReviewMaterialStatus status={reviewStatus} error={reviewError} />
            </LedgerPanel>

            <LedgerPanel aria-label="Side-by-side evidence">
              <PanelHeader
                eyebrow="04 / Evidence"
                title="Side-by-side evidence"
                description="Linked evidence is shown with its returned role, status, and provenance. Confidence remains a separate signal."
                actions={<Badge tone="neutral">{links.length} link(s)</Badge>}
              />
              <div className="p-5 sm:p-6">
                {links.length === 0 ? (
                  <p
                    data-testid="challenge-links-empty"
                    className="border border-dashed border-rule px-5 py-8 text-center text-sm leading-6 text-ink-soft"
                  >
                    No evidence links on the current version.
                  </p>
                ) : null}
                <ul className="grid gap-3">
                  {links.map((lnk) => {
                    const meta = linkRegions[lnk.id] ?? null;
                    const low = isLowConfidence(meta);
                    return (
                      <li
                        key={lnk.id}
                        data-testid={`challenge-link-${lnk.id}`}
                        className="border border-rule bg-paper/55 p-4 shadow-ledger"
                      >
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge tone={LINK_STATUS_TONES[lnk.status] ?? "neutral"}>{lnk.status}</Badge>
                          <Badge tone={LINK_ROLE_TONES[lnk.role] ?? "neutral"}>{lnk.role}</Badge>
                          {lnk.role === "contradicts" ? (
                            <span className="font-mono text-[0.58rem] uppercase tracking-[0.1em] text-danger">
                              contradictory evidence
                            </span>
                          ) : null}
                          {low ? <Badge tone="warning">low-confidence extraction</Badge> : null}
                        </div>
                        <p className="mt-3 break-words font-mono text-[0.6rem] leading-5 text-ink-soft">
                          target: {lnk.target_type}:{shortId(lnk.target_id)}
                          <br />
                          source version: {shortId(lnk.source_version_id)}
                          {meta
                            ? ` · page: ${shortId(meta.page_id)} · confidence: ${meta.confidence ?? "—"}`
                            : ""}
                          {typeof lnk.visual_verified === "boolean"
                            ? ` · visually verified: ${lnk.visual_verified ? "yes" : "no"}`
                            : ""}
                          {lnk.reviewer ? ` · reviewer: ${lnk.reviewer}` : ""}
                        </p>
                        {meta?.normalized_text ? (
                          <p className="mt-2 break-words text-sm leading-6 text-ink-soft">
                            “{meta.normalized_text}”
                          </p>
                        ) : null}
                        {lnk.target_type === "region" ? (
                          <Button
                            variant="secondary"
                            className="mt-3"
                            onClick={() => setInspectVersionId(lnk.source_version_id)}
                            data-testid={`challenge-inspect-${lnk.id}`}
                          >
                            Inspect in viewer
                          </Button>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
                {inspectVersionId ? (
                  <div className="mt-5 overflow-x-auto border border-rule bg-paper/40 p-3">
                    <DocumentViewer versionId={inspectVersionId} workspaceId={ws} />
                  </div>
                ) : null}
              </div>
            </LedgerPanel>

          </div>

          <div className="space-y-6">
            <LedgerPanel aria-label="Challenge snapshot">
              <PanelHeader
                eyebrow="07 / Frozen state"
                title="Challenge snapshot"
                description="Freeze a snapshot before deciding. Freshness and status are read from the challenge API."
              />
              <div className="p-5 sm:p-6">
                <div className="flex flex-wrap gap-2">
                  <Button
                    onClick={() => void prepare()}
                    disabled={snapshotBusy || contextLoading || !claimId || !reviewStatus?.material_digest}
                    data-testid="snapshot-prepare"
                  >
                    Freeze snapshot
                  </Button>
                  <Button
                    variant="secondary"
                    onClick={() => {
                      if (snapshot) { setFreshness(null); void refreshSnapshotState(snapshot.id); }
                    }}
                    disabled={!snapshot}
                    data-testid="snapshot-refresh"
                  >
                    Check freshness
                  </Button>
                </div>
                {snapshotMessage ? (
                  <p
                    data-testid="snapshot-message"
                    className="mt-4 border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
                  >
                    {snapshotMessage}
                  </p>
                ) : null}
                {snapshotError ? (
                  <div className="mt-4">
                    <ApiErrorView error={snapshotError} />
                  </div>
                ) : null}
                {snapshot ? (
                  <dl
                    data-testid="snapshot-identity"
                    className="mt-5 grid grid-cols-2 gap-x-4 gap-y-3 border-y border-rule/70 py-4"
                  >
                    <div>
                      <dt className="ledger-kicker">Snapshot</dt>
                      <dd
                        data-testid="snapshot-id"
                        className="mt-1 break-all font-mono text-xs text-ink"
                      >
                        {snapshot.id}
                      </dd>
                    </div>
                    <div>
                      <dt className="ledger-kicker">Claim version</dt>
                      <dd data-testid="snapshot-version" className="mt-1 font-mono text-xs text-ink">
                        v{snapshot.version_no}
                      </dd>
                    </div>
                    <div>
                      <dt className="ledger-kicker">Status</dt>
                      <dd data-testid="snapshot-status" className="mt-1">
                        <Badge
                          tone={SNAPSHOT_STATUS_TONES[freshness ? freshness.status : snapshot.status] ?? "neutral"}
                        >
                          {freshness ? freshness.status : snapshot.status}
                        </Badge>
                      </dd>
                    </div>
                    <div>
                      <dt className="ledger-kicker">Fresh</dt>
                      <dd data-testid="snapshot-fresh" className="mt-1 font-mono text-xs text-ink">
                        {freshness ? (freshness.fresh ? "fresh" : "stale") : "unknown"}
                      </dd>
                    </div>
                  </dl>
                ) : (
                  <p className="mt-5 border border-dashed border-rule px-4 py-5 text-sm leading-6 text-ink-soft">
                    No snapshot is frozen for this claim yet.
                  </p>
                )}
                {freshness && freshness.reasons.length > 0 ? (
                  <ul className="mt-4 space-y-2 border-l-2 border-stamp/50 pl-3">
                    {freshness.reasons.map((r) => (
                      <li
                        key={r}
                        data-testid="snapshot-stale-reason"
                        className="text-sm leading-6 text-ink-soft"
                      >
                        {r}
                      </li>
                    ))}
                  </ul>
                ) : null}
              </div>
            </LedgerPanel>

            <LedgerPanel aria-label="Challenge decision" className="border-accent/35">
              <PanelHeader
                eyebrow="08 / Consequential action"
                title="Challenge decision"
                description="Recording a decision changes the claim through the backend. The reason is required, and the response is authoritative."
              />
              <div className="p-5 sm:p-6">
                {!snapshot ? (
                  <p
                    className="mb-5 border-l-2 border-stamp/50 pl-3 text-sm leading-6 text-ink-soft"
                    data-testid="decision-blocked"
                  >
                    Freeze a snapshot before deciding.
                  </p>
                ) : null}
                <div className="grid gap-4">
                  <Field label="Decision" htmlFor="challenge-decision-input">
                    <select
                      id="challenge-decision-input"
                      aria-label="challenge decision"
                      value={decision}
                      onChange={(e) => setDecision(e.target.value)}
                      data-testid="challenge-decision"
                      className={FIELD_CONTROL_CLASS}
                    >
                      {CHALLENGE_DECISIONS.map((d) => (
                        <option key={d} value={d}>
                          {d}
                        </option>
                      ))}
                    </select>
                  </Field>
                  <Field label="Reason" htmlFor="challenge-reason-input">
                    <input
                      id="challenge-reason-input"
                      aria-label="decision reason"
                      value={decisionReason}
                      onChange={(e) => setDecisionReason(e.target.value)}
                      data-testid="challenge-reason"
                      className={FIELD_CONTROL_CLASS}
                    />
                  </Field>
                  <label className="inline-flex items-center gap-2 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
                    <input
                      type="checkbox"
                      checked={conflictDeclared}
                      onChange={(e) => setConflictDeclared(e.target.checked)}
                      data-testid="challenge-conflict"
                      className="h-3.5 w-3.5 rounded-sm border border-rule accent-accent"
                    />
                    I declare a conflict
                  </label>
                  <div>
                    <Button
                      onClick={() => void decide()}
                      disabled={deciding || contextLoading || !snapshot || !reviewStatus?.material_digest || reviewStatus.snapshot_id !== snapshot.id || freshness?.fresh !== true}
                      data-testid="challenge-decide"
                    >
                      Record decision
                    </Button>
                  </div>
                </div>
                {decisionMessage ? (
                  <p
                    data-testid="decision-message"
                    className="mt-4 border-l-2 border-success/50 pl-3 text-sm leading-6 text-ink-soft"
                  >
                    {decisionMessage}
                  </p>
                ) : null}
                {decisionError ? (
                  <div className="mt-4">
                    <ApiErrorView error={decisionError} />
                  </div>
                ) : null}
                {decisions.length > 0 ? (
                  <div className="mt-6 border-t border-rule/70 pt-5">
                    <p className="ledger-kicker">Recorded decision history</p>
                    <p className="text-xs text-ink-soft">Legacy and superseded decisions may appear here. Only the current server quorum counts toward review.</p>
                    <ul className="mt-3 divide-y divide-rule/70 border-y border-rule/70">
                      {decisions.map((d) => (
                        <li
                          key={d.id}
                          data-testid={`decision-${d.id}`}
                          className="py-3 text-sm leading-6 text-ink"
                        >
                          {d.review_type}: {d.decision}
                          {d.reviewer ? ` by ${d.reviewer}` : ""}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            </LedgerPanel>

            <LedgerPanel aria-label="Further review actions">
              <PanelHeader
                eyebrow="09 / Further actions"
                title="Further review actions"
                description="These commands are explicit and server-authorized. No local transition is inferred."
              />
              <div className="divide-y divide-rule/70">
                <div className="p-5 sm:p-6">
                  <p className="font-display text-xl leading-7 text-ink">Mark unresolved</p>
                  <div className="mt-3 grid gap-4">
                    <Field label="Reason" htmlFor="unresolved-reason-input">
                      <input
                        id="unresolved-reason-input"
                        aria-label="unresolved reason"
                        value={unresolvedReason}
                        onChange={(e) => setUnresolvedReason(e.target.value)}
                        data-testid="unresolved-reason"
                        className={FIELD_CONTROL_CLASS}
                      />
                    </Field>
                    <div>
                      <Button
                        variant="secondary"
                        onClick={() => void markUnresolved()}
                        disabled={unresolvedBusy}
                        data-testid="unresolved-mark"
                      >
                        Mark unresolved
                      </Button>
                    </div>
                  </div>
                  {unresolvedMessage ? (
                    <p
                      data-testid="unresolved-message"
                      className="mt-3 text-sm leading-6 text-ink-soft"
                    >
                      {unresolvedMessage}
                    </p>
                  ) : null}
                  {unresolvedError ? (
                    <div className="mt-4">
                      <ApiErrorView error={unresolvedError} />
                    </div>
                  ) : null}
                </div>

                <div className="p-5 sm:p-6">
                  <p className="font-display text-xl leading-7 text-ink">Wording approval</p>
                  <div className="mt-3 grid gap-4">
                    <Field label="Reason" htmlFor="wording-reason-input">
                      <input
                        id="wording-reason-input"
                        aria-label="wording approval reason"
                        value={wordingReason}
                        onChange={(e) => setWordingReason(e.target.value)}
                        data-testid="wording-reason"
                        className={FIELD_CONTROL_CLASS}
                      />
                    </Field>
                    <div>
                      <Button
                        variant="secondary"
                        onClick={() => void approveWording()}
                        disabled={wordingBusy || contextLoading || !currentVersion || !reviewStatus?.material_digest}
                        data-testid="wording-approve"
                      >
                        Approve wording
                      </Button>
                    </div>
                  </div>
                  {wordingMessage ? (
                    <p
                      data-testid="wording-message"
                      className="mt-3 text-sm leading-6 text-ink-soft"
                    >
                      {wordingMessage}
                    </p>
                  ) : null}
                  {wordingError ? (
                    <div className="mt-4">
                      <ApiErrorView error={wordingError} />
                    </div>
                  ) : null}
                </div>
              </div>
            </LedgerPanel>
          </div>
        </div>

        <div className="grid items-start gap-6 lg:grid-cols-2">
          <LedgerPanel aria-label="Alternatives">
            <PanelHeader
              eyebrow="05 / Alternatives"
              title="Alternative explanations"
              description="Alternatives are proposed and decided through the review API; this workspace only renders the returned status."
              actions={<Badge tone="neutral">{alternatives.length} recorded</Badge>}
            />
            <div className="p-5 sm:p-6">
              {alternatives.length === 0 ? (
                <p
                  data-testid="alternatives-empty"
                  className="border border-dashed border-rule px-5 py-8 text-center text-sm leading-6 text-ink-soft"
                >
                  No alternative explanations recorded.
                </p>
              ) : (
                <ul className="grid gap-3">
                  {alternatives.map((a) => (
                    <AlternativeRow
                      key={a.id}
                      alternative={a}
                      ws={ws}
                      caseId={caseId}
                      onMutated={() => refreshAll(claimId)}
                    />
                  ))}
                </ul>
              )}

              <div className="mt-6 border-t border-rule/70 pt-5">
                <p className="ledger-kicker">Propose alternative</p>
                <div className="mt-3 grid gap-4 sm:grid-cols-2">
                  <Field label="Text" htmlFor="alternative-text-input">
                    <input
                      id="alternative-text-input"
                      aria-label="alternative text"
                      value={altText}
                      onChange={(e) => setAltText(e.target.value)}
                      data-testid="alternative-text"
                      className={FIELD_CONTROL_CLASS}
                    />
                  </Field>
                  <Field label="Category" htmlFor="alternative-category-input">
                    <input
                      id="alternative-category-input"
                      aria-label="alternative category"
                      value={altCategory}
                      onChange={(e) => setAltCategory(e.target.value)}
                      data-testid="alternative-category"
                      className={FIELD_CONTROL_CLASS}
                    />
                  </Field>
                </div>
                <div className="mt-4 flex flex-wrap items-center gap-3">
                  <Button
                    onClick={() => void addAlternative()}
                    disabled={altBusy}
                    data-testid="alternative-add"
                  >
                    Propose alternative
                  </Button>
                  {altMessage ? (
                    <p
                      data-testid="alternative-message"
                      className="text-sm leading-6 text-ink-soft"
                    >
                      {altMessage}
                    </p>
                  ) : null}
                </div>
                {altError ? (
                  <div className="mt-4">
                    <ApiErrorView error={altError} />
                  </div>
                ) : null}
              </div>
            </div>
          </LedgerPanel>

          <LedgerPanel aria-label="Disputes">
            <PanelHeader
              eyebrow="06 / Disputes"
              title="Disputes"
              description="Open and resolved disputes are returned by the review API. Resolution does not rewrite the record."
              actions={<Badge tone={disputes.some((d) => d.status === "open") ? "danger" : "neutral"}>
                {disputes.filter((d) => d.status === "open").length} open
              </Badge>}
            />
            <div className="p-5 sm:p-6">
              {disputes.length === 0 ? (
                <p
                  data-testid="disputes-empty"
                  className="border border-dashed border-rule px-5 py-8 text-center text-sm leading-6 text-ink-soft"
                >
                  No disputes recorded.
                </p>
              ) : (
                <ul className="grid gap-3">
                  {disputes.map((d) => (
                    <DisputeRow
                      key={d.id}
                      dispute={d}
                      ws={ws}
                      caseId={caseId}
                      onMutated={() => refreshAll(claimId)}
                    />
                  ))}
                </ul>
              )}

              <div className="mt-6 border-t border-rule/70 pt-5">
                <p className="ledger-kicker">Open dispute</p>
                <div className="mt-3 flex flex-col gap-4 sm:flex-row sm:items-end">
                  <Field label="Statement" htmlFor="dispute-statement-input" className="w-full">
                    <input
                      id="dispute-statement-input"
                      aria-label="dispute statement"
                      value={disputeStatement}
                      onChange={(e) => setDisputeStatement(e.target.value)}
                      data-testid="dispute-statement"
                      className={FIELD_CONTROL_CLASS}
                    />
                  </Field>
                  <Button
                    variant="secondary"
                    onClick={() => void openDispute()}
                    disabled={disputeBusy}
                    data-testid="dispute-open"
                  >
                    Open dispute
                  </Button>
                </div>
                {disputeMessage ? (
                  <p data-testid="dispute-message" className="mt-3 text-sm leading-6 text-ink-soft">
                    {disputeMessage}
                  </p>
                ) : null}
                {disputeError ? (
                  <div className="mt-4">
                    <ApiErrorView error={disputeError} />
                  </div>
                ) : null}
              </div>
            </div>
          </LedgerPanel>
        </div>
      </div>
      ) : null}
    </div>
  );
}

function AlternativeRow({
  alternative,
  ws,
  caseId,
  onMutated,
}: {
  alternative: AlternativeDto;
  ws: string;
  caseId: string;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [status, setStatus] = useState<string>("plausible");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const decidable = alternative.status === "proposed" || alternative.status === "under_review";

  async function decideAlternative(): Promise<void> {
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      // The backend owns the transition: only rejected | plausible |
      // unresolved are accepted, and already-decided alternatives cannot
      // be re-decided. The client never marks an alternative resolved.
      const body = await apiFetch<{ id: string; status: string }>(
        `/alternatives/${alternative.id}/decide?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { status, reason } },
      );
      setMessage(`alternative marked ${body.status}`);
      await onMutated();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      data-testid={`alternative-${alternative.id}`}
      className="border border-rule bg-paper/55 p-4 shadow-ledger"
    >
      <div data-testid={`alternative-status-${alternative.id}`} className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={ALTERNATIVE_STATUS_TONES[alternative.status] ?? "neutral"}>
            {alternative.status}
          </Badge>
          {alternative.category ? <Badge tone="neutral">{alternative.category}</Badge> : null}
        </div>
        <p className="mt-2 break-words text-sm leading-6 text-ink">{alternative.text}</p>
        {alternative.decided_by ? (
          <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
            decided by {alternative.decided_by}
          </p>
        ) : null}
      </div>
      {decidable ? (
        <div className="mt-4 border-t border-rule/70 pt-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field
              label="Decision"
              htmlFor={`alternative-decide-input-${alternative.id}`}
            >
              <select
                id={`alternative-decide-input-${alternative.id}`}
                aria-label={`alternative decision for ${alternative.id}`}
                value={status}
                onChange={(e) => setStatus(e.target.value)}
                data-testid={`alternative-decide-${alternative.id}`}
                className={FIELD_CONTROL_CLASS}
              >
                {ALTERNATIVE_DECISIONS.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </Field>
            <Field label="Reason" htmlFor={`alternative-reason-input-${alternative.id}`}>
              <input
                id={`alternative-reason-input-${alternative.id}`}
                aria-label={`alternative reason for ${alternative.id}`}
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                data-testid={`alternative-reason-${alternative.id}`}
                className={FIELD_CONTROL_CLASS}
              />
            </Field>
          </div>
          <div className="mt-4">
            <Button
              onClick={() => void decideAlternative()}
              disabled={busy}
              data-testid={`alternative-confirm-${alternative.id}`}
            >
              Decide alternative
            </Button>
          </div>
          {message ? (
            <p
              data-testid={`alternative-message-${alternative.id}`}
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
        </div>
      ) : null}
    </li>
  );
}

function DisputeRow({
  dispute,
  ws,
  caseId,
  onMutated,
}: {
  dispute: DisputeDto;
  ws: string;
  caseId: string;
  onMutated: () => Promise<void>;
}): React.JSX.Element {
  const [resolution, setResolution] = useState("");
  const [withdraw, setWithdraw] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);

  async function resolve(): Promise<void> {
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      const body = await apiFetch<{ id: string; status: string }>(
        `/disputes/${dispute.id}/resolve?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { resolution, withdraw } },
      );
      setMessage(`dispute ${body.status}`);
      await onMutated();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <li
      data-testid={`dispute-${dispute.id}`}
      className="border border-rule bg-paper/55 p-4 shadow-ledger"
    >
      <div data-testid={`dispute-status-${dispute.id}`} className="min-w-0">
        <Badge tone={DISPUTE_STATUS_TONES[dispute.status] ?? "neutral"}>{dispute.status}</Badge>
        <p className="mt-2 break-words text-sm leading-6 text-ink">{dispute.statement}</p>
        {dispute.raised_by ? (
          <p className="mt-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft">
            raised by {dispute.raised_by}
          </p>
        ) : null}
        {dispute.resolution ? (
          <p className="mt-2 border-l-2 border-rule pl-3 text-sm leading-6 text-ink-soft">
            resolution: {dispute.resolution}
          </p>
        ) : null}
      </div>
      {dispute.status === "open" ? (
        <div className="mt-4 border-t border-rule/70 pt-4">
          <Field label="Resolution" htmlFor={`dispute-resolution-input-${dispute.id}`}>
            <input
              id={`dispute-resolution-input-${dispute.id}`}
              aria-label={`dispute resolution for ${dispute.id}`}
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
              data-testid={`dispute-resolution-${dispute.id}`}
              className={FIELD_CONTROL_CLASS}
            />
          </Field>
          <div className="mt-4 flex flex-wrap items-center gap-4">
            <label className="inline-flex items-center gap-2 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
              <input
                type="checkbox"
                checked={withdraw}
                onChange={(e) => setWithdraw(e.target.checked)}
                data-testid={`dispute-withdraw-${dispute.id}`}
                className="h-3.5 w-3.5 rounded-sm border border-rule accent-accent"
              />
              Withdraw
            </label>
            <Button
              onClick={() => void resolve()}
              disabled={busy}
              data-testid={`dispute-resolve-${dispute.id}`}
            >
              Resolve dispute
            </Button>
          </div>
          {message ? (
            <p
              data-testid={`dispute-message-${dispute.id}`}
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
        </div>
      ) : null}
    </li>
  );
}
