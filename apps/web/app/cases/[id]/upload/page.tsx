"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

export default function UploadPage() {
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function submit() {
    if (!file) return;
    setMessage("creating session…");
    setError(null);
    try {
      const created = await apiFetch<{ session_id: string; upload_url: string }>(
        `/cases/${caseId}/upload-sessions?workspace_id=${ws}`,
        {
          method: "POST",
          body: {
            filename: file.name,
            declared_mime: file.type,
            declared_size: file.size,
            source_type: "uploaded",
            access_basis: "lawfully obtained upload",
            idempotency_key: `${file.name}-${file.size}`,
          },
        },
      );
      setMessage("uploading bytes…");
      await apiFetch(created.upload_url, { method: "PUT", body: file });
      const body = await apiFetch<{ source_id: string }>(
        `/upload-sessions/${created.session_id}/finalize?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: {} },
      );
      setMessage(`accepted: ${body.source_id}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`session failed: ${err.status}`);
    }
  }
  return (
    <main>
      <h1>Upload source</h1>
      <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      <button onClick={submit}>Upload + finalize</button>
      <p data-testid="upload-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
    </main>
  );
}
