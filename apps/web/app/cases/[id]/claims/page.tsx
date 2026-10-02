"use client";
import Link from "next/link";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Claim = {
  id: string;
  title: string;
  state: string;
  version_no: number;
  versions: { version_no: number; wording: string; reason: string }[];
};

export default function ClaimsBoardPage() {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function refresh() {
    setError(null);
    try {
      const body = await apiFetch<{ items: Claim[] }>(
        `/cases/${caseId}/claims?workspace_id=${ws}`,
      );
      setClaims(body.items);
    } catch (e) {
      setError(e as ApiError);
      setMessage(`load failed: ${(e as ApiError).status}`);
    }
  }
  async function create() {
    setMessage("creating…");
    setError(null);
    try {
      const body = await apiFetch<{ id: string }>(
        `/cases/${caseId}/claims?workspace_id=${ws}`,
        {
          method: "POST",
          body: {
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
          },
        },
      );
      setMessage(`created claim ${body.id}`);
      refresh();
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`rejected: ${err.code} ${err.detail}`);
    }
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
      {error ? <ApiErrorView error={error} /> : null}
      <ul>
        {claims.map((c) => (
          <li key={c.id}>
            <Link href={`/cases/${caseId}/claims/${c.id}`} data-testid={`claim-link-${c.id}`}>
              {c.title}
            </Link>{" "}
            — {c.state} (v{c.version_no})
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
