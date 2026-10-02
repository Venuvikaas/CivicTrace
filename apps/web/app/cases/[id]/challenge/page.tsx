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
import { DocumentViewer } from "../../../../components/viewer/DocumentViewer";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

/** Backend challenge-decision vocabulary (domain/review.py CHALLENGE_DECISIONS). */
const CHALLENGE_DECISIONS = ["challenge_approved", "request_evidence"] as const;
/** Backend alternative-decision vocabulary (application/review.py decide_alternative). */
const ALTERNATIVE_DECISIONS = ["rejected", "plausible", "unresolved"] as const;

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
    (typeof region.confidence === "number" && region.confidence < 0.5);
}

export default function ChallengePage(): React.JSX.Element {
  const { workspaceId: ws, caseId } = useCase();
  const [claimInput, setClaimInput] = useState("");
  const [claimId, setClaimId] = useState("");

  const [queue, setQueue] = useState<QueueDto | null>(null);
  const [queueError, setQueueError] = useState<ApiError | null>(null);

  const [claim, setClaim] = useState<ClaimDto | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [contextError, setContextError] = useState<ApiError | null>(null);
  const [gates, setGates] = useState<string[]>([]);
  const [ready, setReady] = useState(false);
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
      try {
        const fresh = await apiFetch<FreshnessDto>(
          `/challenge/${snapshotId}/freshness?workspace_id=${ws}&case_id=${caseId}`,
        );
        if (my !== requestSeq.current) return;
        if (activeSnapshotId.current !== snapshotId) return;
        setFreshness(fresh);
        setSnapshot((prev) => (prev && prev.id === snapshotId ? { ...prev, status: fresh.status } : prev));
      } catch {
        // Freshness is advisory; the authoritative snapshot status is
        // reloaded with the claim context below.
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
      // NOTE (M1): snapshot/freshness/decision state is intentionally NOT
      // cleared here. Same-claim refreshes after mutations must preserve the
      // frozen snapshot context; only openClaim (a different claim) clears it.
      try {
        const [detail, full, reqs, decs, alts, dsps] = await Promise.all([
          apiFetch<ClaimDto>(`/claims/${id}?workspace_id=${ws}`),
          apiFetch<{ unmet_gates: string[]; ready: boolean }>(
            `/claims/${id}/readiness/full?workspace_id=${ws}&case_id=${caseId}`,
          ),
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
        setGates(full.unmet_gates);
        setReady(full.ready);
        setRequirements(reqs.items);
        setDecisions(decs.items);
        setAlternatives(alts.items);
        setDisputes(dsps.items);
        const current =
          detail.versions.find((v) => v.version_no === detail.version_no) ??
          detail.versions[detail.versions.length - 1];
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
      } catch (e) {
        if (my !== requestSeq.current) return;
        setContextError(e as ApiError);
        setClaim(null);
      } finally {
        if (my === requestSeq.current) setContextLoading(false);
      }
    },
    [ws, caseId],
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
    void loadContext(trimmed);
  }

  async function prepare(): Promise<void> {
    if (!claimId) return;
    setSnapshotBusy(true);
    setSnapshotError(null);
    setSnapshotMessage("");
    try {
      const body = await apiFetch<SnapshotDto>(
        `/claims/${claimId}/challenge/prepare?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST" },
      );
      setSnapshot(body);
      activeSnapshotId.current = body.id;
      setSnapshotMessage(`frozen snapshot ${shortId(body.id)} (claim v${body.version_no}, ${body.status})`);
      await refreshSnapshotState(body.id);
    } catch (e) {
      setSnapshotError(e as ApiError);
    } finally {
      setSnapshotBusy(false);
    }
  }

  async function decide(): Promise<void> {
    if (!snapshot) return;
    setDeciding(true);
    setDecisionError(null);
    setDecisionMessage("");
    try {
      const body = await apiFetch<{ id: string; decision: string }>(
        `/challenge/${snapshot.id}/decide?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: { decision, reason: decisionReason, conflict_declared: conflictDeclared } },
      );
      await refreshSnapshotState(snapshot.id);
      await refreshAll(claimId);
      // Set after the authoritative refresh: the recorded outcome must
      // remain visible and can never be erased by the context reload.
      setDecisionMessage(`recorded ${body.decision} (${shortId(body.id)})`);
    } catch (e) {
      // A failed decision (stale snapshot, unmet gates, self-review,
      // missing reason) must never look successful: the error is set after
      // the authoritative snapshot/claim reload, and no success message
      // is ever written on this path.
      await refreshSnapshotState(snapshot.id);
      await refreshAll(claimId);
      setDecisionError(e as ApiError);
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
    if (!currentVersion) return;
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
    <main>
      <h1>Challenge pane</h1>

      <section aria-label="Review queue">
        <h2>Review queue</h2>
        {queueError ? <ApiErrorView error={queueError} /> : null}
        {!queue && !queueError ? <LoadingState message="Loading review queue…" /> : null}
        {queue && queue.claims.length === 0 ? (
          <p data-testid="queue-empty">No claims awaiting review in this case.</p>
        ) : null}
        {queue && queue.claims.length > 0 ? (
          <ul>
            {queue.claims.map((q) => (
              <li key={q.id} data-testid={`queue-claim-${q.id}`}>
                {q.title} — {q.state} (v{q.version_no}){" "}
                <button
                  onClick={() => {
                    setClaimInput(q.id);
                    openClaim(q.id);
                  }}
                  data-testid={`queue-open-${q.id}`}
                >
                  Open
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        {queue && (queue.disputes.length > 0 || queue.alternatives.length > 0 || queue.snapshots.length > 0) ? (
          <div>
            <h3>Attention</h3>
            <ul>
              {queue.disputes.map((d) => (
                <li key={d.id} data-testid={`queue-dispute-${d.id}`}>
                  open dispute on claim {shortId(d.claim_id)}: {d.statement}{" "}
                  <button
                    onClick={() => {
                      setClaimInput(d.claim_id);
                      openClaim(d.claim_id);
                    }}
                    data-testid={`queue-open-dispute-${d.id}`}
                  >
                    Open claim
                  </button>
                </li>
              ))}
              {queue.alternatives.map((a) => (
                <li key={a.id} data-testid={`queue-alternative-${a.id}`}>
                  undecided alternative ({a.status}) on claim {shortId(a.claim_id)}{" "}
                  <button
                    onClick={() => {
                      setClaimInput(a.claim_id);
                      openClaim(a.claim_id);
                    }}
                    data-testid={`queue-open-alternative-${a.id}`}
                  >
                    Open claim
                  </button>
                </li>
              ))}
              {queue.snapshots.map((s) => (
                <li key={s.id} data-testid={`queue-snapshot-${s.id}`}>
                  active snapshot {shortId(s.id)} on claim {shortId(s.claim_id)} (v{s.version_no})
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </section>

      <section aria-label="Claim context">
        <h2>Claim context</h2>
        <input
          aria-label="claim id"
          placeholder="claim id"
          value={claimInput}
          onChange={(e) => setClaimInput(e.target.value)}
          data-testid="challenge-claim-id"
        />{" "}
        <button onClick={() => openClaim(claimInput)} data-testid="challenge-load">
          Load claim
        </button>
        {contextLoading ? <LoadingState message="Loading claim context…" /> : null}
        {contextError ? <ApiErrorView error={contextError} /> : null}
        {claim ? (
          <div data-testid="challenge-claim">
            <p data-testid="challenge-claim-title">{claim.title}</p>
            <p data-testid="challenge-claim-meta">
              state: {claim.state} · version {claim.version_no}
            </p>
            {currentVersion ? (
              <p data-testid="challenge-wording">
                v{currentVersion.version_no}: {currentVersion.wording} [{currentVersion.reason || "no reason recorded"}]
              </p>
            ) : null}
          </div>
        ) : null}
      </section>

      {claim ? (
        <>
          <section aria-label="Readiness">
            <h2>Readiness</h2>
            <p data-testid="readiness-state">{ready ? "ready for challenge" : "blocked"}</p>
            {gates.length > 0 ? (
              <ul>
                {gates.map((g) => (
                  <li key={g} data-testid={`gate-${g.slice(0, 24)}`}>
                    {g}
                  </li>
                ))}
              </ul>
            ) : (
              <p data-testid="gates-clear">No unmet readiness gates reported.</p>
            )}
            <h3>Requirements</h3>
            <ul>
              {requirements.map((req) => (
                <li key={req.id} data-testid={`challenge-requirement-${req.requirement_key}`}>
                  <strong>{req.requirement_key}</strong> ({req.expected_class})
                  {req.required ? " — required" : " — optional"} · coverage:{" "}
                  {req.coverage ? req.coverage.state : "not_searched"}
                </li>
              ))}
            </ul>
          </section>

          <section aria-label="Challenge snapshot">
            <h2>Challenge snapshot</h2>
            <button onClick={() => void prepare()} disabled={snapshotBusy || !claimId} data-testid="snapshot-prepare">
              Freeze snapshot
            </button>{" "}
            <button
              onClick={() => {
                if (snapshot) void refreshSnapshotState(snapshot.id);
              }}
              disabled={!snapshot}
              data-testid="snapshot-refresh"
            >
              Check freshness
            </button>
            {snapshotMessage ? <p data-testid="snapshot-message">{snapshotMessage}</p> : null}
            {snapshotError ? <ApiErrorView error={snapshotError} /> : null}
            {snapshot ? (
              <dl data-testid="snapshot-identity">
                <dt>Snapshot</dt>
                <dd data-testid="snapshot-id">{snapshot.id}</dd>
                <dt>Claim version</dt>
                <dd data-testid="snapshot-version">v{snapshot.version_no}</dd>
                <dt>Status</dt>
                <dd data-testid="snapshot-status">{freshness ? freshness.status : snapshot.status}</dd>
                <dt>Fresh</dt>
                <dd data-testid="snapshot-fresh">
                  {freshness ? (freshness.fresh ? "fresh" : "stale") : "unknown"}
                </dd>
              </dl>
            ) : null}
            {freshness && freshness.reasons.length > 0 ? (
              <ul>
                {freshness.reasons.map((r) => (
                  <li key={r} data-testid="snapshot-stale-reason">
                    {r}
                  </li>
                ))}
              </ul>
            ) : null}
          </section>

          <section aria-label="Challenge decision">
            <h2>Challenge decision</h2>
            {!snapshot ? <p>Freeze a snapshot before deciding.</p> : null}
            <label>
              Decision{" "}
              <select
                aria-label="challenge decision"
                value={decision}
                onChange={(e) => setDecision(e.target.value)}
                data-testid="challenge-decision"
              >
                {CHALLENGE_DECISIONS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </label>{" "}
            <label>
              Reason{" "}
              <input
                aria-label="decision reason"
                value={decisionReason}
                onChange={(e) => setDecisionReason(e.target.value)}
                data-testid="challenge-reason"
              />
            </label>{" "}
            <label>
              <input
                type="checkbox"
                checked={conflictDeclared}
                onChange={(e) => setConflictDeclared(e.target.checked)}
                data-testid="challenge-conflict"
              />{" "}
              I declare a conflict
            </label>{" "}
            <button
              onClick={() => void decide()}
              disabled={deciding || !snapshot}
              data-testid="challenge-decide"
            >
              Record decision
            </button>
            {decisionMessage ? <p data-testid="decision-message">{decisionMessage}</p> : null}
            {decisionError ? <ApiErrorView error={decisionError} /> : null}
            {decisions.length > 0 ? (
              <div>
                <h3>Recorded decisions</h3>
                <ul>
                  {decisions.map((d) => (
                    <li key={d.id} data-testid={`decision-${d.id}`}>
                      {d.review_type}: {d.decision}
                      {d.reviewer ? ` by ${d.reviewer}` : ""}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
          </section>

          <section aria-label="Side-by-side evidence">
            <h2>Side-by-side evidence</h2>
            {links.length === 0 ? (
              <p data-testid="challenge-links-empty">No evidence links on the current version.</p>
            ) : null}
            <ul>
              {links.map((lnk) => {
                const meta = linkRegions[lnk.id] ?? null;
                const low = isLowConfidence(meta);
                return (
                  <li key={lnk.id} data-testid={`challenge-link-${lnk.id}`}>
                    <strong>{lnk.status}</strong> · role: {lnk.role} · target: {lnk.target_type}:
                    {shortId(lnk.target_id)}
                    {lnk.role === "contradicts" ? " — contradictory evidence" : ""}
                    <br />
                    source version: {shortId(lnk.source_version_id)}
                    {meta ? ` · page: ${shortId(meta.page_id)} · confidence: ${meta.confidence ?? "—"}` : ""}
                    {typeof lnk.visual_verified === "boolean"
                      ? ` · visually verified: ${lnk.visual_verified ? "yes" : "no"}`
                      : ""}
                    {lnk.reviewer ? ` · reviewer: ${lnk.reviewer}` : ""}
                    {low ? " — low-confidence extraction" : ""}
                    {meta?.normalized_text ? ` · “${meta.normalized_text}”` : ""}{" "}
                    {lnk.target_type === "region" ? (
                      <button
                        onClick={() => setInspectVersionId(lnk.source_version_id)}
                        data-testid={`challenge-inspect-${lnk.id}`}
                      >
                        Inspect in viewer
                      </button>
                    ) : null}
                  </li>
                );
              })}
            </ul>
            {inspectVersionId ? (
              <DocumentViewer versionId={inspectVersionId} workspaceId={ws} />
            ) : null}
          </section>

          <section aria-label="Alternatives">
            <h2>Alternatives</h2>
            {alternatives.length === 0 ? (
              <p data-testid="alternatives-empty">No alternative explanations recorded.</p>
            ) : null}
            <ul>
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
            <h3>Propose alternative</h3>
            <label>
              Text{" "}
              <input
                aria-label="alternative text"
                value={altText}
                onChange={(e) => setAltText(e.target.value)}
                data-testid="alternative-text"
              />
            </label>{" "}
            <label>
              Category{" "}
              <input
                aria-label="alternative category"
                value={altCategory}
                onChange={(e) => setAltCategory(e.target.value)}
                data-testid="alternative-category"
              />
            </label>{" "}
            <button onClick={() => void addAlternative()} disabled={altBusy} data-testid="alternative-add">
              Propose alternative
            </button>
            {altMessage ? <p data-testid="alternative-message">{altMessage}</p> : null}
            {altError ? <ApiErrorView error={altError} /> : null}
          </section>

          <section aria-label="Disputes">
            <h2>Disputes</h2>
            {disputes.length === 0 ? (
              <p data-testid="disputes-empty">No disputes recorded.</p>
            ) : null}
            <ul>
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
            <h3>Open dispute</h3>
            <label>
              Statement{" "}
              <input
                aria-label="dispute statement"
                value={disputeStatement}
                onChange={(e) => setDisputeStatement(e.target.value)}
                data-testid="dispute-statement"
              />
            </label>{" "}
            <button onClick={() => void openDispute()} disabled={disputeBusy} data-testid="dispute-open">
              Open dispute
            </button>
            {disputeMessage ? <p data-testid="dispute-message">{disputeMessage}</p> : null}
            {disputeError ? <ApiErrorView error={disputeError} /> : null}
          </section>

          <section aria-label="Further review actions">
            <h2>Further review actions</h2>
            <h3>Mark unresolved</h3>
            <label>
              Reason{" "}
              <input
                aria-label="unresolved reason"
                value={unresolvedReason}
                onChange={(e) => setUnresolvedReason(e.target.value)}
                data-testid="unresolved-reason"
              />
            </label>{" "}
            <button onClick={() => void markUnresolved()} disabled={unresolvedBusy} data-testid="unresolved-mark">
              Mark unresolved
            </button>
            {unresolvedMessage ? <p data-testid="unresolved-message">{unresolvedMessage}</p> : null}
            {unresolvedError ? <ApiErrorView error={unresolvedError} /> : null}
            <h3>Wording approval</h3>
            <label>
              Reason{" "}
              <input
                aria-label="wording approval reason"
                value={wordingReason}
                onChange={(e) => setWordingReason(e.target.value)}
                data-testid="wording-reason"
              />
            </label>{" "}
            <button
              onClick={() => void approveWording()}
              disabled={wordingBusy || !currentVersion}
              data-testid="wording-approve"
            >
              Approve wording
            </button>
            {wordingMessage ? <p data-testid="wording-message">{wordingMessage}</p> : null}
            {wordingError ? <ApiErrorView error={wordingError} /> : null}
          </section>
        </>
      ) : null}
    </main>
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
    <li data-testid={`alternative-${alternative.id}`}>
      <p data-testid={`alternative-status-${alternative.id}`}>
        {alternative.status}: {alternative.text}
        {alternative.category ? ` [${alternative.category}]` : ""}
        {alternative.decided_by ? ` — decided by ${alternative.decided_by}` : ""}
      </p>
      {decidable ? (
        <div>
          <label>
            Decision{" "}
            <select
              aria-label={`alternative decision for ${alternative.id}`}
              value={status}
              onChange={(e) => setStatus(e.target.value)}
              data-testid={`alternative-decide-${alternative.id}`}
            >
              {ALTERNATIVE_DECISIONS.map((s) => (
                <option key={s} value={s}>
                  {s}
                </option>
              ))}
            </select>
          </label>{" "}
          <label>
            Reason{" "}
            <input
              aria-label={`alternative reason for ${alternative.id}`}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              data-testid={`alternative-reason-${alternative.id}`}
            />
          </label>{" "}
          <button
            onClick={() => void decideAlternative()}
            disabled={busy}
            data-testid={`alternative-confirm-${alternative.id}`}
          >
            Decide alternative
          </button>
          {message ? <p data-testid={`alternative-message-${alternative.id}`}>{message}</p> : null}
          {error ? <ApiErrorView error={error} /> : null}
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
    <li data-testid={`dispute-${dispute.id}`}>
      <p data-testid={`dispute-status-${dispute.id}`}>
        {dispute.status}: {dispute.statement}
        {dispute.raised_by ? ` — raised by ${dispute.raised_by}` : ""}
        {dispute.resolution ? ` — resolution: ${dispute.resolution}` : ""}
      </p>
      {dispute.status === "open" ? (
        <div>
          <label>
            Resolution{" "}
            <input
              aria-label={`dispute resolution for ${dispute.id}`}
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
              data-testid={`dispute-resolution-${dispute.id}`}
            />
          </label>{" "}
          <label>
            <input
              type="checkbox"
              checked={withdraw}
              onChange={(e) => setWithdraw(e.target.checked)}
              data-testid={`dispute-withdraw-${dispute.id}`}
            />{" "}
            Withdraw
          </label>{" "}
          <button onClick={() => void resolve()} disabled={busy} data-testid={`dispute-resolve-${dispute.id}`}>
            Resolve dispute
          </button>
          {message ? <p data-testid={`dispute-message-${dispute.id}`}>{message}</p> : null}
          {error ? <ApiErrorView error={error} /> : null}
        </div>
      ) : null}
    </li>
  );
}
