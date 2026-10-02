"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Proposal = {
  id: string;
  operation: string;
  model: string;
  status: string;
  uncertainty: string;
  abstention_reason: string;
};

export default function AIPage() {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [message, setMessage] = useState("AI unavailable/private mode: manual workflows remain usable.");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function refresh() {
    setError(null);
    try {
      const body = await apiFetch<{ items: Proposal[] }>(
        `/cases/${caseId}/ai/proposals?workspace_id=${ws}`,
      );
      setProposals(body.items);
      setMessage(`${body.items.length} proposal(s); each needs reviewer disposition.`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`AI unavailable (status ${err.status}); manual workflows remain usable.`);
    }
  }
  return (
    <main>
      <h1>AI proposals</h1>
      <button onClick={refresh}>Refresh</button>
      <p data-testid="ai-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
      <ul>
        {proposals.map((p) => (
          <li key={p.id}>
            [{p.operation}] {p.model} — {p.status} (uncertainty {p.uncertainty}
            {p.abstention_reason ? `, abstained: ${p.abstention_reason}` : ""})
          </li>
        ))}
      </ul>
    </main>
  );
}
