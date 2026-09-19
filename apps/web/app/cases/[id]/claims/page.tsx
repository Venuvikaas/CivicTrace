"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

type Claim = {
  id: string;
  title: string;
  state: string;
  version_no: number;
  versions: { version_no: number; wording: string; reason: string }[];
};

export default function ClaimsBoardPage({ params }: { params: { id: string } }) {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const ws = "demo";
  async function refresh() {
    const r = await fetch(`${base}/cases/${params.id}/claims?workspace_id=${ws}`);
    if (r.ok) setClaims((await r.json()).items);
    else setMessage(`load failed: ${r.status}`);
  }
  async function create() {
    setMessage("creating…");
    const r = await fetch(`${base}/cases/${params.id}/claims?workspace_id=${ws}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        template_key: "quantity-variance-v1",
        title,
        wording: "Neutral wording under review.",
        assertion: {
          line_item_ref: "LI-042",
          permitted_quantity: "1200 m",
          invoiced_quantity: "1260 m",
          unit: "m",
        },
        scope: "M-04 / LI-042",
      }),
    });
    const body = await r.json();
    setMessage(r.ok ? `created claim ${body.id}` : `rejected: ${body.code} ${body.detail}`);
    if (r.ok) refresh();
  }
  return (
    <main>
      <h1>Claim board</h1>
      <button onClick={refresh}>Refresh</button>
      <input
        aria-label="claim title"
        placeholder="claim title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <button onClick={create}>New quantity-variance claim</button>
      <p data-testid="claims-message">{message}</p>
      <ul>
        {claims.map((c) => (
          <li key={c.id}>
            {c.title} — {c.state} (v{c.version_no})
            <ul>
              {c.versions.map((v) => (
                <li key={v.version_no}>
                  v{v.version_no}: {v.wording} [{v.reason}]
                </li>
              ))}
            </ul>
          </li>
        ))}
      </ul>
    </main>
  );
}
