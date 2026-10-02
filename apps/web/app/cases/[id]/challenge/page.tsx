"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Gate = string;

export default function ChallengePage() {
  const [claimId, setClaimId] = useState("");
  const [gates, setGates] = useState<Gate[]>([]);
  const [snapshotId, setSnapshotId] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function check() {
    if (!claimId) return;
    setError(null);
    try {
      const body = await apiFetch<{ ready: boolean; unmet_gates?: Gate[] }>(
        `/claims/${claimId}/readiness?workspace_id=${ws}&case_id=${caseId}`,
      );
      setGates(body.unmet_gates ?? []);
      setMessage(body.ready ? "ready for challenge" : "blocked");
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`failed: ${err.status}`);
    }
  }
  async function prepare() {
    if (!claimId) return;
    setError(null);
    try {
      const body = await apiFetch<{ id: string }>(
        `/claims/${claimId}/challenge/prepare?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST" },
      );
      setSnapshotId(body.id);
      setMessage(`frozen snapshot ${body.id}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`prepare failed: ${err.code} ${err.detail}`);
    }
  }
  return (
    <main>
      <h1>Challenge pane</h1>
      <input aria-label="claim id" placeholder="claim id" value={claimId} onChange={(e) => setClaimId(e.target.value)} />
      <button onClick={check}>Gate checklist</button>
      <button onClick={prepare}>Freeze snapshot</button>
      <p data-testid="challenge-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
      {snapshotId && <p>snapshot: {snapshotId}</p>}
      <ul>
        {gates.map((g) => (
          <li key={g}>{g}</li>
        ))}
      </ul>
    </main>
  );
}
