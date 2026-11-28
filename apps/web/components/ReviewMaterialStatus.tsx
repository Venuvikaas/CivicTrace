import { ApiError } from "../lib/api";
import { ApiErrorView } from "../lib/api-state";

/** Server-owned review metadata (not an approval decision). */
export type ReviewStatus = {
  material_digest?: string | null;
  snapshot_id?: string | null;
  snapshot_status?: string;
  quorum?: { required: number; eligible: number; reviewers: string[] };
};
export type ReviewMetadata = ReviewStatus & { review_status?: ReviewStatus | null };
export type FullReadiness = ReviewMetadata & { unmet_gates: string[]; ready: boolean };

export function readReviewStatus(response: ReviewMetadata | null): ReviewStatus | null {
  if (!response) return null;
  // Prefer the explicit envelope, including unavailable/null status. Older
  // readiness/freshness routers spread these fields onto the response itself.
  if ("review_status" in response) return response.review_status ?? null;
  return "material_digest" in response ? response : null;
}

export function ReviewMaterialStatus({ status, error }: { status: ReviewStatus | null; error?: ApiError | null }) {
  return <div data-testid="review-material-status" className="space-y-2 break-words border-t border-rule/70 p-5 text-xs leading-5 text-ink-soft">
    <p className="ledger-kicker">Current review material</p>
    {error ? <ApiErrorView error={error} /> : null}
    {!status?.material_digest ? <p>P1 material integrity unavailable / legacy. Authority actions are blocked; historical workflow labels are not current approval.</p> : <>
      <p>Material digest: <span className="break-all">{status.material_digest}</span></p>
      <p>Current material snapshot: {status.snapshot_id ?? "none — stale or not prepared"}{status.snapshot_status ? ` · ${status.snapshot_status}` : ""}</p>
      <p>Material freshness: {status.snapshot_id ? "server matched a current snapshot; check snapshot freshness before deciding" : "no current snapshot reported"}</p>
    </>}
    {status?.quorum ? <>
      <p data-testid="review-quorum">Eligible distinct reviewers: {status.quorum.eligible} / {status.quorum.required} required</p>
      <p>Current qualifying reviewers: {status.quorum.reviewers.join(", ") || "none"}</p>
    </> : <p>Current reviewer quorum unavailable.</p>}
    <p>Preparation readiness and historical decisions do not establish approval. The server checks exact material and current reviewer eligibility.</p>
  </div>;
}
