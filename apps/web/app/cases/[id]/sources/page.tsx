"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

type Page = {
  id: string;
  page_index: number;
  label: string;
  width_pt: number;
  height_pt: number;
  readability: string;
  run_id: string;
};

type Region = {
  id: string;
  bbox: number[];
  normalized_text: string;
  effective_text: string;
  confidence: number;
  needs_visual_verification: boolean;
};

type Diagnostic = { id: string; code: string; detail: string; acknowledged_by: string };

export default function SourceViewerPage({ params }: { params: { id: string } }) {
  const [versionId, setVersionId] = useState("");
  const [pages, setPages] = useState<Page[]>([]);
  const [regions, setRegions] = useState<Region[]>([]);
  const [diagnostics, setDiagnostics] = useState<Diagnostic[]>([]);
  const [message, setMessage] = useState("");
  const ws = "demo";
  async function load() {
    if (!versionId) return;
    setMessage("loading…");
    const p = await fetch(`${base}/sources/versions/${versionId}/pages?workspace_id=${ws}`);
    if (!p.ok) {
      setMessage(`pages failed: ${p.status}`);
      return;
    }
    const pbody = await p.json();
    setPages(pbody.items);
    if (pbody.items.length > 0) {
      const r = await fetch(`${base}/pages/${pbody.items[0].id}/regions?workspace_id=${ws}`);
      if (r.ok) setRegions((await r.json()).items);
    }
    const d = await fetch(
      `${base}/sources/versions/${versionId}/diagnostics?workspace_id=${ws}`,
    );
    if (d.ok) setDiagnostics((await d.json()).items);
    setMessage(`case ${params.id}: ${pbody.items.length} page(s) loaded`);
  }
  return (
    <main>
      <h1>Source viewer</h1>
      <input
        aria-label="source version id"
        placeholder="source version id"
        value={versionId}
        onChange={(e) => setVersionId(e.target.value)}
      />
      <button onClick={load}>Load pages</button>
      <p data-testid="viewer-message">{message}</p>
      <ul>
        {pages.map((p) => (
          <li key={p.id}>
            page {p.label} — {p.width_pt}×{p.height_pt}pt, {p.readability}
          </li>
        ))}
      </ul>
      <ul>
        {regions.map((r) => (
          <li key={r.id}>
            [{r.bbox.join(", ")}] {r.effective_text || "—"} (conf {r.confidence}
            {r.needs_visual_verification ? ", needs visual verification" : ""})
          </li>
        ))}
      </ul>
      <ul>
        {diagnostics.map((d) => (
          <li key={d.id}>
            {d.code}
            {d.acknowledged_by ? ` (acked by ${d.acknowledged_by})` : " (unacknowledged)"}
          </li>
        ))}
      </ul>
    </main>
  );
}
