"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Candidate = {
  id: string;
  route: string;
  source_version_id: string;
  target_type: string;
  target_id: string;
  route_rank: number;
  fused_rank: number;
  fused_score: number;
  matched_text: string;
  superseded_warning: boolean;
  reason: { route_ranks: Record<string, number> };
};

type SearchResult = {
  candidates: Candidate[];
  routes: string[];
  errors?: { route: string; detail: string }[];
};

export default function SearchPage() {
  const [query, setQuery] = useState("LI-042");
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [routes, setRoutes] = useState<string[]>([]);
  const [errors, setErrors] = useState<{ route: string; detail: string }[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function search() {
    setMessage("searching…");
    setError(null);
    try {
      const body = await apiFetch<SearchResult>(
        `/cases/${caseId}/retrieval-runs?workspace_id=${ws}`,
        { method: "POST", body: { query_text: query } },
      );
      setCandidates(body.candidates);
      setRoutes(body.routes);
      setErrors(body.errors ?? []);
      setMessage(`${body.candidates.length} candidate(s) via ${body.routes.join("+")}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`search failed: ${err.code}`);
    }
  }
  return (
    <main>
      <h1>Evidence search</h1>
      <input aria-label="query" value={query} onChange={(e) => setQuery(e.target.value)} />
      <button onClick={search}>Search</button>
      <p data-testid="search-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
      <ul>
        {candidates.map((c) => (
          <li key={c.id}>
            [{c.route} #{c.fused_rank}] {c.target_type}:{c.target_id.slice(0, 8)} —{" "}
            {c.matched_text || "—"}
            {c.superseded_warning ? " (superseded warning)" : ""}
          </li>
        ))}
      </ul>
      {errors.map((e) => (
        <p key={e.route}>
          route {e.route} unavailable: {e.detail}
        </p>
      ))}
      <p>routes: {routes.join(", ")}</p>
    </main>
  );
}
