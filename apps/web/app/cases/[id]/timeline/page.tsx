"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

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

export default function TimelinePage({ params }: { params: { id: string } }) {
  const [contractId, setContractId] = useState("");
  const [documents, setDocuments] = useState<TimelineDoc[]>([]);
  const [relationships, setRelationships] = useState<Relationship[]>([]);
  const [message, setMessage] = useState("");
  const ws = "demo";
  async function load() {
    if (!contractId) return;
    setMessage("loading…");
    const r = await fetch(`${base}/contracts/${contractId}/timeline?workspace_id=${ws}`);
    const body = await r.json();
    if (!r.ok) {
      setMessage(`load failed: ${r.status}`);
      return;
    }
    setDocuments(body.documents);
    setRelationships(body.relationships);
    setMessage(`case ${params.id}: ${body.documents.length} version(s), ${body.relationships.length} relationship(s)`);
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
