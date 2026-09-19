"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

type Gate = string;

export default function ChallengePage({ params }: { params: { id: string } }) {
  const [claimId, setClaimId] = useState("");
  const [gates, setGates] = useState<Gate[]>([]);
  const [snapshotId, setSnapshotId] = useState("");
  const [message, setMessage] = useState("");
  const ws = "demo";
  async function check() {
    if (!claimId) return;
    const r = await fetch(
      `${base}/claims/${claimId}/readiness?workspace_id=${ws}&case_id=${params.id}`,
    );
    const body = await r.json();
    setGates(body.unmet_gates ?? []);
    setMessage(r.ok ? (body.ready ? "ready for challenge" : "blocked") : `failed: ${r.status}`);
  }
  async function prepare() {
    if (!claimId) return;
    const r = await fetch(
      `${base}/claims/${claimId}/challenge/prepare?workspace_id=${ws}&case_id=${params.id}`,
      { method: "POST" },
    );
    const body = await r.json();
    if (r.ok) {
      setSnapshotId(body.id);
      setMessage(`frozen snapshot ${body.id}`);
    } else {
      setMessage(`prepare failed: ${body.code} ${body.detail}`);
    }
  }
  return (
    <main>
      <h1>Challenge pane</h1>
      <input aria-label="claim id" placeholder="claim id" value={claimId} onChange={(e) => setClaimId(e.target.value)} />
      <button onClick={check}>Gate checklist</button>
      <button onClick={prepare}>Freeze snapshot</button>
      <p data-testid="challenge-message">{message}</p>
      {snapshotId && <p>snapshot: {snapshotId}</p>}
      <ul>
        {gates.map((g) => (
          <li key={g}>{g}</li>
        ))}
      </ul>
    </main>
  );
}
