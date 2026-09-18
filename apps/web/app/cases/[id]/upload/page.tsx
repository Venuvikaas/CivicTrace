"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export default function UploadPage({ params }: { params: { id: string } }) {
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  async function submit() {
    if (!file) return;
    setMessage("creating session…");
    const ws = "demo";
    const created = await fetch(`${base}/cases/${params.id}/upload-sessions?workspace_id=${ws}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name,
        declared_mime: file.type,
        declared_size: file.size,
        source_type: "uploaded",
        access_basis: "lawfully obtained upload",
        idempotency_key: `${file.name}-${file.size}`,
      }),
    });
    if (!created.ok) {
      setMessage(`session failed: ${created.status}`);
      return;
    }
    const { session_id, upload_url } = await created.json();
    setMessage("uploading bytes…");
    const put = await fetch(`${base}${upload_url}`, { method: "PUT", body: file });
    if (!put.ok) {
      setMessage(`bytes failed: ${put.status}`);
      return;
    }
    const done = await fetch(
      `${base}/upload-sessions/${session_id}/finalize?workspace_id=${ws}&case_id=${params.id}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
    );
    const body = await done.json();
    setMessage(done.ok ? `accepted: ${body.source_id}` : `rejected: ${body.code} ${body.detail}`);
  }
  return (
    <main>
      <h1>Upload source</h1>
      <input type="file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
      <button onClick={submit}>Upload + finalize</button>
      <p data-testid="upload-message">{message}</p>
    </main>
  );
}
