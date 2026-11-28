"use client";
import { useEffect, useState } from "react";
import { ButtonLink, PageHeader, StatusBadge } from "../../components/ui/ledger";
import { ApiError, apiFetch } from "../../lib/api";
import { ApiErrorView, LoadingState } from "../../lib/api-state";
import { useWorkspaceId } from "../../lib/workspace-context";

type CaseRow = {
  id: string;
  title: string;
  status: string;
  disclosure_status?: string;
};

export default function CasesPage() {
  const ws = useWorkspaceId();
  return <CaseRegister key={ws} ws={ws} />;
}

function CaseRegister({ ws }: { ws: string }) {
  const [items, setItems] = useState<CaseRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ items: CaseRow[] }>(`/workspaces/${ws}/cases`)
      .then((body) => {
        if (!cancelled) setItems(body.items);
      })
      .catch((e) => {
        if (!cancelled) setError(e as ApiError);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [ws]);

  if (loading) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Workspace register"
          title="Cases"
          description="Bounded investigations visible to your principal."
        />
        <LoadingState message="Loading cases…" />
      </div>
    );
  }

  if (error) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Workspace register"
          title="Cases"
          description="Bounded investigations visible to your principal."
        />
        <ApiErrorView error={error} />
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Workspace register"
        title="Cases"
        description="Bounded investigations visible to your principal. Open a case to work its sources, claims, and review trail."
        actions={<ButtonLink href="/cases/new">New case</ButtonLink>}
      />

      <section
        aria-labelledby="case-register-heading"
        className="overflow-hidden rounded-sm border border-rule bg-paper/60 shadow-ledger"
      >
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-rule bg-paper-deep/45 px-4 py-3 sm:px-6">
          <h2
            id="case-register-heading"
            className="font-mono text-[0.65rem] font-semibold uppercase tracking-[0.2em] text-ink"
          >
            Case register
          </h2>
          <p
            data-testid="cases-empty"
            className="font-mono text-[0.62rem] uppercase tracking-[0.14em] text-ink-soft"
          >
            {items.length === 0
              ? "No cases visible to your principal (Phase 1: membership-gated)."
              : `${items.length} case(s)`}
          </p>
        </div>

        {items.length === 0 ? (
          <div className="px-6 py-16 text-center sm:px-10 sm:py-20">
            <p className="font-display text-3xl tracking-[-0.01em] text-ink sm:text-4xl">
              The register is empty
            </p>
            <p className="mx-auto mt-3 max-w-md text-sm leading-6 text-ink-soft">
              Open a new case to create the bounded record that will hold its sources, claims, and
              review decisions.
            </p>
            <ButtonLink href="/cases/new" className="mt-6">
              New case
            </ButtonLink>
          </div>
        ) : (
          <ol className="divide-y divide-rule/70">
            {items.map((c, index) => (
              <li key={c.id}>
                <a
                  href={`/cases/${c.id}/claims`}
                  data-testid={`case-row-${c.id}`}
                  className="group grid gap-4 px-4 py-5 transition-colors hover:bg-paper-deep/35 sm:grid-cols-[2.5rem_minmax(0,1fr)_auto] sm:items-center sm:px-6"
                >
                  <span
                    aria-hidden="true"
                    className="font-mono text-[0.65rem] tracking-[0.14em] text-ink-soft/70"
                  >
                    {String(index + 1).padStart(2, "0")}
                  </span>
                  <span className="min-w-0">
                    <span className="block font-display text-xl leading-7 text-ink transition-colors group-hover:text-accent sm:text-2xl">
                      {c.title}
                    </span>
                    <span className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft">
                      <span>Case ID: {c.id}</span>
                      {c.disclosure_status ? <span>Disclosure: {c.disclosure_status}</span> : null}
                    </span>
                  </span>
                  <span className="flex items-center gap-4">
                    <StatusBadge status={c.status} />
                    <span
                      aria-hidden="true"
                      className="text-lg text-ink-soft transition-transform group-hover:translate-x-1 group-hover:text-accent"
                    >
                      →
                    </span>
                  </span>
                </a>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}
