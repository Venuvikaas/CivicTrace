"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type TimelineDoc = {
  id: string;
  source_version_id: string;
  role: string;
  asserted_effective_date: string;
};
type Relationship = {
  id: string;
  earlier: string;
  later: string;
  status: string;
  confidence: string;
};

export default function TimelinePage() {
  const [contractId, setContractId] = useState("");
  const [documents, setDocuments] = useState<TimelineDoc[]>([]);
  const [relationships, setRelationships] = useState<Relationship[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function load() {
    if (!contractId) return;
    setMessage("loading…");
    setError(null);
    try {
      const body = await apiFetch<{ documents: TimelineDoc[]; relationships: Relationship[] }>(
        `/contracts/${contractId}/timeline?workspace_id=${ws}`,
      );
      setDocuments(body.documents);
      setRelationships(body.relationships);
      setMessage(`case ${caseId}: ${body.documents.length} version(s), ${body.relationships.length} relationship(s)`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`load failed: ${err.status}`);
    }
  }
  return (
    <main>
      <h1>Amendment timeline</h1>
      <input
        aria-label="contract id"
        placeholder="contract id"
        value={contractId}
        onChange={(e) => setContractId(e.target.value)}
      />
      <button onClick={load}>Load timeline</button>
      <p data-testid="timeline-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
      <ul>
        {documents.map((d) => (
          <li key={d.id}>
            [{d.role}] {d.source_version_id.slice(0, 8)} — effective {d.asserted_effective_date || "unknown"}
          </li>
        ))}
      </ul>
      <ul>
        {relationships.map((r) => (
          <li key={r.id}>
            {r.earlier.slice(0, 8)} → {r.later.slice(0, 8)} — {r.status} ({r.confidence})
          </li>
        ))}
      </ul>
    </main>
  );
}
