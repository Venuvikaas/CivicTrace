"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export default function ExportPage({ params }: { params: { id: string } }) {
  const [claimId, setClaimId] = useState("");
  const [packageId, setPackageId] = useState("");
  const [message, setMessage] = useState("");
  const ws = "demo";
  async function request() {
    if (!claimId) return;
    const r = await fetch(
      `${base}/claims/${claimId}/exports/request?workspace_id=${ws}&case_id=${params.id}`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" },
    );
    const body = await r.json();
    if (r.ok) {
      setPackageId(body.id);
      setMessage(`requested ${body.id} (${body.profile})`);
    } else {
      setMessage(`request failed: ${body.code} ${body.detail}`);
    }
  }
  async function build() {
    if (!packageId) return;
    const r = await fetch(
      `${base}/exports/${packageId}/build?workspace_id=${ws}&case_id=${params.id}`,
      { method: "POST" },
    );
    const body = await r.json();
    setMessage(`build: ${body.status}${body.error_code ? ` (${body.error_code})` : ""}`);
  }
  async function verify() {
    if (!packageId) return;
    const dl = await fetch(
      `${base}/exports/${packageId}/download?workspace_id=${ws}&case_id=${params.id}`,
    );
    if (!dl.ok) {
      setMessage(`download failed: ${dl.status}`);
      return;
    }
    const bytes = await dl.arrayBuffer();
    const r = await fetch(`${base}/exports/verify?workspace_id=${ws}`, {
      method: "POST",
      headers: { "Content-Type": "application/zip" },
      body: bytes,
    });
    const body = await r.json();
    setMessage(body.ok ? "VERIFIED: integrity holds" : `FAILED: ${body.errors.join("; ")}`);
  }
  return (
    <main>
      <h1>Export package</h1>
      <input aria-label="claim id" placeholder="claim id" value={claimId} onChange={(e) => setClaimId(e.target.value)} />
      <button onClick={request}>Request</button>
      <button onClick={build}>Build</button>
      <button onClick={verify}>Download + verify</button>
      <p data-testid="export-message">{message}</p>
      {packageId && <p>package: {packageId}</p>}
    </main>
  );
}
