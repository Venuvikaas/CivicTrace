"use client";
import { useState } from "react";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type ComputationResult = {
  state: string;
  outputs: { delta: string; delta_unit: string; exceeds_tolerance: boolean };
};

export default function ReconcilePage() {
  const [claimId, setClaimId] = useState("");
  const [claimVersionId, setClaimVersionId] = useState("");
  const [permitted, setPermitted] = useState("1200 m");
  const [invoiced, setInvoiced] = useState("1260 m");
  const [result, setResult] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();
  async function run() {
    setResult("computing…");
    setError(null);
    try {
      const body = await apiFetch<ComputationResult>(
        `/cases/${caseId}/computations?workspace_id=${ws}`,
        {
          method: "POST",
          body: {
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
          },
        },
      );
      setResult(
        `${body.state}: delta ${body.outputs.delta} ${body.outputs.delta_unit}, exceeds=${body.outputs.exceeds_tolerance}`,
      );
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setResult(`rejected: ${err.code} ${err.detail}`);
    }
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
      {error ? <ApiErrorView error={error} /> : null}
    </main>
  );
}
