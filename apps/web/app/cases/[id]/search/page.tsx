"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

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

export default function SearchPage({ params }: { params: { id: string } }) {
  const [query, setQuery] = useState("LI-042");
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [routes, setRoutes] = useState<string[]>([]);
  const [errors, setErrors] = useState<{ route: string; detail: string }[]>([]);
  const [message, setMessage] = useState("");
  const ws = "demo";
  async function search() {
    setMessage("searching…");
    const r = await fetch(`${base}/cases/${params.id}/retrieval-runs?workspace_id=${ws}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query_text: query }),
    });
    const body = await r.json();
    if (!r.ok) {
      setMessage(`search failed: ${body.code}`);
      return;
    }
    setCandidates(body.candidates);
    setRoutes(body.routes);
    setErrors(body.errors ?? []);
    setMessage(`${body.candidates.length} candidate(s) via ${body.routes.join("+")}`);
  }
  return (
    <main>
      <h1>Evidence search</h1>
      <input aria-label="query" value={query} onChange={(e) => setQuery(e.target.value)} />
      <button onClick={search}>Search</button>
      <p data-testid="search-message">{message}</p>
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
