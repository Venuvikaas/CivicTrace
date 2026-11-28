"use client";

import { useEffect, useState } from "react";
import { Badge, ButtonLink, LedgerPanel, PageHeader, PanelHeader } from "../../../components/ui/ledger";
import { ApiError, apiFetch } from "../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../lib/api-state";
import { useCase } from "../../../lib/workspace-context";

type Case = { id: string; title: string; purpose: string; access_basis: string; period_start: string; period_end: string; status: string };
type Source = { id: string; original_filename: string; access_basis: string };
type Claim = { id: string; title: string; state: string; version_no: number; versions: { wording: string; version_no: number }[] };
type Computation = { id: string; state: string; outputs: { delta?: string; delta_unit?: string }; provisional_reasons: string[] };
type CaseData = { case: Case; sources: Source[]; claims: Claim[]; computations: Computation[] };

export default function CaseOverview(): React.JSX.Element {
  const { workspaceId, caseId } = useCase();
  return <CaseOverviewContent key={`${workspaceId}:${caseId}`} workspaceId={workspaceId} caseId={caseId} />;
}

function CaseOverviewContent({ workspaceId, caseId }: { workspaceId: string; caseId: string }) {
  const [data, setData] = useState<CaseData | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([
      apiFetch<Case>(`/cases/${caseId}?workspace_id=${workspaceId}`, options),
      apiFetch<{ items: Source[] }>(`/cases/${caseId}/sources?workspace_id=${workspaceId}`, options),
      apiFetch<{ items: Claim[] }>(`/cases/${caseId}/claims?workspace_id=${workspaceId}`, options),
      apiFetch<{ items: Computation[] }>(`/cases/${caseId}/computations?workspace_id=${workspaceId}`, options),
    ]).then(([caseRecord, sources, claims, computations]) => {
      if (!controller.signal.aborted) setData({ case: caseRecord, sources: sources.items, claims: claims.items, computations: computations.items });
    }).catch((error) => {
      if (!controller.signal.aborted) setError(error as ApiError);
    });
    return () => controller.abort();
  }, [caseId, workspaceId]);

  if (error) return <ApiErrorView error={error} />;
  if (!data) return <LoadingState message="Loading case overview…" />;
  const base = `/cases/${caseId}`;
  const synthetic = data.case.access_basis.toLowerCase().includes("synthetic");
  return (
    <div className="space-y-7" data-testid="case-overview">
      <PageHeader eyebrow="Investigation / Overview" title={data.case.title}
        description={`${data.case.period_start || "Period unspecified"} — ${data.case.period_end || "ongoing"}`}
        actions={<Badge tone="neutral">{data.case.status}</Badge>} />
      {synthetic ? (
        <section className="border-l-4 border-stamp bg-stamp/10 p-5" data-testid="synthetic-demo-notice">
          <h2 className="font-display text-2xl">Synthetic demonstration — not public records</h2>
          <p className="mt-2 text-sm">Documents and organizations are fictional. Search results and reproducible arithmetic do not establish wrongdoing.</p>
        </section>
      ) : null}
      <LedgerPanel>
        <PanelHeader eyebrow="01 / Investigation question" title="Scope and limits" />
        <div className="space-y-4 p-6">
          <p data-testid="case-purpose" className="whitespace-pre-line leading-7">{data.case.purpose || "No investigation purpose recorded."}</p>
          <p className="text-sm text-ink-soft">Access basis: {data.case.access_basis || "Not recorded"}</p>
          <div className="flex flex-wrap gap-3">
            <ButtonLink href={`${base}/sources`}>Inspect source PDFs</ButtonLink>
            <ButtonLink href={`${base}/search`} variant="secondary">Search evidence</ButtonLink>
            <ButtonLink href={`${base}/claims`} variant="secondary">Open claim board</ButtonLink>
          </div>
        </div>
      </LedgerPanel>
      <div className="grid gap-6 lg:grid-cols-2">
        <LedgerPanel>
          <PanelHeader eyebrow="02 / Collected corpus" title={`${data.sources.length} stored sources`} />
          <ul className="space-y-4 p-6" data-testid="overview-sources">
            {data.sources.map((source) => <li key={source.id} className="border-l border-rule pl-3">
              <p className="font-semibold">{source.original_filename}</p>
              <p className="mt-1 text-xs text-ink-soft">{source.access_basis}</p>
            </li>)}
          </ul>
          {data.sources.length === 0 ? <p className="p-6">No collected sources. <a href={`${base}/upload`} className="underline">Upload a source</a>.</p> : null}
        </LedgerPanel>
        <LedgerPanel>
          <PanelHeader eyebrow="03 / Claims under review" title={`${data.claims.length} stored claims`} />
          <ul className="space-y-5 p-6">
            {data.claims.map((claim) => <li key={claim.id}>
              <a className="font-display text-xl underline" href={`${base}/claims/${claim.id}`}>{claim.title}</a>
              <p className="mt-2 font-mono text-xs">{claim.state} · v{claim.version_no}</p>
              <p className="mt-2 text-sm leading-6">{claim.versions.find((version) => version.version_no === claim.version_no)?.wording}</p>
            </li>)}
          </ul>
        </LedgerPanel>
      </div>
      <LedgerPanel>
        <PanelHeader eyebrow="04 / Reproducible comparisons" title="Computation is separate from approval" />
        <div className="space-y-4 p-6" data-testid="overview-computations">
          {data.computations.map((computation) => <article key={computation.id} className="border border-rule p-4">
            <Badge tone={computation.state === "provisional" ? "warning" : "neutral"}>{computation.state}</Badge>
            <p className="mt-2 font-display text-3xl">{computation.outputs.delta ?? "See result"} {computation.outputs.delta_unit ?? ""}</p>
            <ul className="mt-3 list-disc space-y-1 pl-5 text-sm">
              {(computation.provisional_reasons ?? []).map((reason, index) => <li key={index}>{reason}</li>)}
            </ul>
          </article>)}
          {data.computations.length === 0 ? <p>No persisted computations.</p> : null}
          <div className="flex flex-wrap gap-3">
            <ButtonLink href={`${base}/reconcile`} variant="secondary">Inspect inputs and results</ButtonLink>
            <ButtonLink href={`${base}/timeline`} variant="secondary">Amendment timeline</ButtonLink>
            <ButtonLink href={`${base}/challenge`} variant="secondary">Review readiness</ButtonLink>
            <ButtonLink href={`${base}/ai`} variant="secondary">AI proposals</ButtonLink>
          </div>
        </div>
      </LedgerPanel>
      {synthetic ? <section className="border border-danger/30 bg-danger/5 p-5" data-testid="demo-export-limitations">
        <h2 className="font-display text-xl">Not disclosure-ready</h2>
        <p className="mt-2 text-sm leading-6">No human approval is implied. This demonstration leaves unverified inputs and unconfirmed control visible. The audit&apos;s redaction coverage and trusted-signature defects remain unresolved; packages must not be presented as secure, independently authenticated findings.</p>
      </section> : null}
    </div>
  );
}
