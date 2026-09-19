"use client";
import { useState } from "react";

const base = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";

export default function ReconcilePage({ params }: { params: { id: string } }) {
  const [claimId, setClaimId] = useState("");
  const [claimVersionId, setClaimVersionId] = useState("");
  const [permitted, setPermitted] = useState("1200 m");
  const [invoiced, setInvoiced] = useState("1260 m");
  const [result, setResult] = useState("");
  const ws = "demo";
  async function run() {
    setResult("computing…");
    const r = await fetch(`${base}/cases/${params.id}/computations?workspace_id=${ws}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        recipe_key: "quantity_permitted_vs_invoiced",
        claim_id: claimId,
        claim_version_id: claimVersionId,
        tolerance: { absolute: "10", precedence: "absolute_first", rounding: "ROUND_HALF_UP" },
        assumptions: ["fixture tolerance 10 m absolute"],
        inputs: {
          permitted: {
            raw: permitted,
            source_version_id: "",
            target_type: "table_cell",
            target_id: "",
            verification: "manual",
            reviewer: "reviewer",
          },
          invoiced: {
            raw: invoiced,
            source_version_id: "",
            target_type: "table_cell",
            target_id: "",
            verification: "manual",
            reviewer: "reviewer",
          },
        },
      }),
    });
    const body = await r.json();
    setResult(
      r.ok
        ? `${body.state}: delta ${body.outputs.delta} ${body.outputs.delta_unit}, exceeds=${body.outputs.exceeds_tolerance}`
        : `rejected: ${body.code} ${body.detail}`,
    );
  }
  return (
    <main>
      <h1>Reconciliation</h1>
      <input aria-label="claim id" placeholder="claim id" value={claimId} onChange={(e) => setClaimId(e.target.value)} />
      <input
        aria-label="claim version id"
        placeholder="claim version id"
        value={claimVersionId}
        onChange={(e) => setClaimVersionId(e.target.value)}
      />
      <input aria-label="permitted" value={permitted} onChange={(e) => setPermitted(e.target.value)} />
      <input aria-label="invoiced" value={invoiced} onChange={(e) => setInvoiced(e.target.value)} />
      <button onClick={run}>Run quantity variance</button>
      <p data-testid="reconcile-message">{result}</p>
    </main>
  );
}
