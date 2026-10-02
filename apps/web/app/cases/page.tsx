"use client";
import { useEffect, useState } from "react";
import { ApiError, apiFetch } from "../../lib/api";
import { ApiErrorView, LoadingState } from "../../lib/api-state";
import { useWorkspaceId } from "../../lib/workspace-context";

type CaseRow = { id: string; title: string; status: string };

export default function CasesPage() {
  const ws = useWorkspaceId();
  const [items, setItems] = useState<CaseRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<ApiError | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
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

  if (loading) return <LoadingState message="Loading cases…" />;
  if (error) return <ApiErrorView error={error} />;

  return (
    <main>
      <h1>Cases</h1>
      <p data-testid="cases-empty">
        {items.length === 0
          ? "No cases visible to your principal (Phase 1: membership-gated)."
          : `${items.length} case(s)`}
      </p>
      <ul>
        {items.map((c) => (
          <li key={c.id}>
            {c.title} — {c.status}
          </li>
        ))}
      </ul>
      <a href="/cases/new">New case</a>
    </main>
  );
}
