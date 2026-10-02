"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../lib/api";
import { ApiErrorView } from "../../../lib/api-state";
import { useWorkspaceId } from "../../../lib/workspace-context";

export default function NewCasePage() {
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const ws = useWorkspaceId();
  async function submit() {
    setError(null);
    try {
      await apiFetch(`/workspaces/${ws}/cases`, { method: "POST", body: { title } });
      setMessage("created");
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`failed: ${err.status}`);
    }
  }
  return (
    <main>
      <h1>New case</h1>
      <label>
        Title <input value={title} onChange={(e) => setTitle(e.target.value)} />
      </label>
      <button onClick={submit}>Create</button>
      <p data-testid="new-case-message">{message}</p>
      {error ? <ApiErrorView error={error} /> : null}
    </main>
  );
}
