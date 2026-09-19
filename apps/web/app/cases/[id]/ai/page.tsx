"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

type Proposal = {
  id: string;
  operation: string;
  model: string;
  status: string;
  uncertainty: string;
  abstention_reason: string;
};

export default function AIPage({ params }: { params: { id: string } }) {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [message, setMessage] = useState("AI unavailable/private mode: manual workflows remain usable.");
  const ws = "demo";
  async function refresh() {
    const r = await fetch(`${base}/cases/${params.id}/ai/proposals?workspace_id=${ws}`);
    if (r.ok) {
      const body = await r.json();
      setProposals(body.items);
      setMessage(`${body.items.length} proposal(s); each needs reviewer disposition.`);
    } else {
      setMessage(`AI unavailable (status ${r.status}); manual workflows remain usable.`);
    }
  }
  return (
    <main>
      <h1>AI proposals</h1>
      <button onClick={refresh}>Refresh</button>
      <p data-testid="ai-message">{message}</p>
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
