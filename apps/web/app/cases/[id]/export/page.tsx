"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

export default function ExportPage() {
  const [claimId, setClaimId] = useState("");
  const [packageId, setPackageId] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function request() {
    if (!claimId) return;
    setError(null);
    try {
      const body = await apiFetch<{ id: string; profile: string }>(
        `/claims/${claimId}/exports/request?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: {} },
      );
      setPackageId(body.id);
      setMessage(`requested ${body.id} (${body.profile})`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`request failed: ${err.code} ${err.detail}`);
    }
  }
  async function build() {
    if (!packageId) return;
    setError(null);
    try {
      const body = await apiFetch<{ status: string; error_code?: string }>(
        `/exports/${packageId}/build?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST" },
      );
      setMessage(`build: ${body.status}${body.error_code ? ` (${body.error_code})` : ""}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`build failed: ${err.code} ${err.detail}`);
    }
  }
  async function verify() {
    if (!packageId) return;
    setError(null);
    try {
      const bytes = await apiFetch<ArrayBuffer>(
        `/exports/${packageId}/download?workspace_id=${ws}&case_id=${caseId}`,
        { raw: "arrayBuffer" },
      );
      const body = await apiFetch<{ ok: boolean; errors: string[] }>(
        `/exports/verify?workspace_id=${ws}`,
        {
          method: "POST",
          headers: { "Content-Type": "application/zip" },
          body: bytes,
        },
      );
      setMessage(body.ok ? "VERIFIED: integrity holds" : `FAILED: ${body.errors.join("; ")}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`download failed: ${err.status}`);
    }
  }
  return (
    <main>
      <h1>Export package</h1>
      <input aria-label="claim id" placeholder="claim id" value={claimId} onChange={(e) => setClaimId(e.target.value)} />
      <button onClick={request}>Request</button>
      <button onClick={build}>Build</button>
      <button onClick={verify}>Download + verify</button>
      <p data-testid="export-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
      {packageId && <p>package: {packageId}</p>}
    </main>
  );
}
