"use client";
import { useState } from "react";
import {
  Badge,
  Button,
  FIELD_CONTROL_CLASS,
  Field,
  LedgerPanel,
  PageHeader,
  PanelHeader,
} from "../../../../components/ui/ledger";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type ComputationResult = {
  state: string;
  outputs: { delta: string; delta_unit: string; exceeds_tolerance: boolean };
};

const RECIPE_KEY = "quantity_permitted_vs_invoiced";
const TOLERANCE = {
  absolute: "10",
  precedence: "absolute_first",
  rounding: "ROUND_HALF_UP",
} as const;
const ASSUMPTIONS = ["fixture tolerance 10 m absolute"] as const;
const INPUT_PROVENANCE = {
  source_version_id: "",
  target_type: "table_cell",
  target_id: "",
  verification: "manual",
  reviewer: "reviewer",
} as const;

export default function ReconcilePage() {
  const [claimId, setClaimId] = useState("");
  const [claimVersionId, setClaimVersionId] = useState("");
  const [permitted, setPermitted] = useState("1200 m");
  const [invoiced, setInvoiced] = useState("1260 m");
  const [result, setResult] = useState("");
  const [computation, setComputation] = useState<ComputationResult | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const { workspaceId: ws, caseId } = useCase();

  async function run() {
    setResult("computing…");
    setComputation(null);
    setError(null);
    try {
      const body = await apiFetch<ComputationResult>(
        `/cases/${caseId}/computations?workspace_id=${ws}`,
        {
          method: "POST",
          body: {
            recipe_key: RECIPE_KEY,
            claim_id: claimId,
            claim_version_id: claimVersionId,
            tolerance: TOLERANCE,
            assumptions: ASSUMPTIONS,
            inputs: {
              permitted: {
                raw: permitted,
                ...INPUT_PROVENANCE,
              },
              invoiced: {
                raw: invoiced,
                ...INPUT_PROVENANCE,
              },
            },
          },
        },
      );
      setComputation(body);
      setResult(
        `${body.state}: delta ${body.outputs.delta} ${body.outputs.delta_unit}, exceeds=${body.outputs.exceeds_tolerance}`,
      );
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setComputation(null);
      setResult(`rejected: ${err.code} ${err.detail}`);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Evidence tools / Reconciliation"
        title="Reconciliation"
        description="Run the existing deterministic quantity recipe and inspect its inputs, assumptions, tolerance, and returned output."
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.45fr)_minmax(19rem,1fr)]">
        <div className="space-y-6">
          <LedgerPanel>
            <PanelHeader
              eyebrow="01 / Inputs"
              title="Quantity variance inputs"
              description="Values are submitted as entered; this route does not normalize or validate them locally."
            />
            <div className="grid gap-5 p-5 sm:grid-cols-2 sm:p-6">
              <Field label="Claim ID" htmlFor="reconcile-claim-id">
                <input
                  id="reconcile-claim-id"
                  aria-label="claim id"
                  placeholder="claim id"
                  value={claimId}
                  onChange={(e) => setClaimId(e.target.value)}
                  className={FIELD_CONTROL_CLASS}
                />
              </Field>
              <Field label="Claim version ID" htmlFor="reconcile-claim-version-id">
                <input
                  id="reconcile-claim-version-id"
                  aria-label="claim version id"
                  placeholder="claim version id"
                  value={claimVersionId}
                  onChange={(e) => setClaimVersionId(e.target.value)}
                  className={FIELD_CONTROL_CLASS}
                />
              </Field>
              <Field label="Permitted quantity" htmlFor="reconcile-permitted">
                <input
                  id="reconcile-permitted"
                  aria-label="permitted"
                  value={permitted}
                  onChange={(e) => setPermitted(e.target.value)}
                  className={FIELD_CONTROL_CLASS}
                />
              </Field>
              <Field label="Invoiced quantity" htmlFor="reconcile-invoiced">
                <input
                  id="reconcile-invoiced"
                  aria-label="invoiced"
                  value={invoiced}
                  onChange={(e) => setInvoiced(e.target.value)}
                  className={FIELD_CONTROL_CLASS}
                />
              </Field>
            </div>
            <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 px-5 py-4 sm:px-6">
              <Button onClick={run}>Run quantity variance</Button>
              <p className="max-w-md text-xs leading-5 text-ink-soft">
                The backend recipe remains the authority for normalization, arithmetic, and rounding.
              </p>
            </div>
            <div className="border-t border-rule/70 px-5 py-4 sm:px-6">
              <p
                data-testid="reconcile-message"
                role="status"
                aria-live="polite"
                className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
              >
                {result}
              </p>
              {error ? <div className="mt-4"><ApiErrorView error={error} /></div> : null}
            </div>
          </LedgerPanel>

          <LedgerPanel>
            <PanelHeader
              eyebrow="02 / Deterministic output"
              title="Computation result"
              description="Delta and tolerance status are returned by the deterministic recipe."
              actions={
                computation ? <Badge tone="neutral">{computation.state}</Badge> : undefined
              }
            />
            <div className="p-5 sm:p-6">
              {computation ? (
                <div data-testid="reconcile-output" className="grid gap-4 sm:grid-cols-2">
                  <div className="border border-rule/80 bg-paper-deep/20 p-4">
                    <p className="ledger-kicker">State</p>
                    <p className="mt-2 break-words font-display text-2xl text-ink">
                      {computation.state}
                    </p>
                  </div>
                  <div className="border border-rule/80 bg-paper-deep/20 p-4">
                    <p className="ledger-kicker">Delta</p>
                    <p
                      data-testid="reconcile-delta"
                      className="mt-2 break-words font-display text-2xl text-ink"
                    >
                      {computation.outputs.delta} {computation.outputs.delta_unit}
                    </p>
                  </div>
                  <div className="border border-rule/80 bg-paper-deep/20 p-4 sm:col-span-2">
                    <p className="ledger-kicker">Tolerance result</p>
                    <p className="mt-2 font-mono text-sm text-ink">
                      exceeds tolerance: {String(computation.outputs.exceeds_tolerance)}
                    </p>
                  </div>
                </div>
              ) : (
                <p className="text-sm leading-6 text-ink-soft">
                  {error
                    ? "No computation output was returned."
                    : result === "computing…"
                      ? "Computation in progress."
                      : "Run the recipe to produce deterministic output."}
                </p>
              )}
            </div>
          </LedgerPanel>
        </div>

        <aside className="space-y-6">
          <LedgerPanel>
            <PanelHeader eyebrow="03 / Recipe context" title="Assumptions and tolerance" />
            <dl data-testid="reconcile-tolerance" className="space-y-4 p-5 sm:p-6">
              <div>
                <dt className="ledger-kicker">Recipe key</dt>
                <dd className="mt-1 break-all font-mono text-[0.68rem] text-ink">{RECIPE_KEY}</dd>
              </div>
              <div>
                <dt className="ledger-kicker">Tolerance</dt>
                <dd className="mt-1 text-sm leading-6 text-ink">
                  absolute {TOLERANCE.absolute}
                </dd>
              </div>
              <div>
                <dt className="ledger-kicker">Precedence</dt>
                <dd className="mt-1 font-mono text-[0.68rem] text-ink">{TOLERANCE.precedence}</dd>
              </div>
              <div>
                <dt className="ledger-kicker">Rounding</dt>
                <dd className="mt-1 font-mono text-[0.68rem] text-ink">{TOLERANCE.rounding}</dd>
              </div>
              <div className="border-t border-rule/70 pt-4">
                <dt className="ledger-kicker">Assumptions</dt>
                <dd data-testid="reconcile-assumptions" className="mt-2">
                  <ul className="space-y-2 text-sm leading-6 text-ink">
                    {ASSUMPTIONS.map((assumption) => (
                      <li key={assumption} className="border-l border-rule pl-3">
                        {assumption}
                      </li>
                    ))}
                  </ul>
                </dd>
              </div>
            </dl>
          </LedgerPanel>

          <LedgerPanel>
            <PanelHeader eyebrow="04 / Provenance" title="Request provenance" />
            <div data-testid="reconcile-provenance" className="p-5 sm:p-6">
              <dl className="grid gap-3 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft sm:grid-cols-2">
                <div>
                  <dt>Source version</dt>
                  <dd className="mt-1 text-ink">
                    {INPUT_PROVENANCE.source_version_id || "Not supplied"}
                  </dd>
                </div>
                <div>
                  <dt>Target type</dt>
                  <dd className="mt-1 text-ink">{INPUT_PROVENANCE.target_type}</dd>
                </div>
                <div>
                  <dt>Target ID</dt>
                  <dd className="mt-1 text-ink">{INPUT_PROVENANCE.target_id || "Not supplied"}</dd>
                </div>
                <div>
                  <dt>Verification</dt>
                  <dd className="mt-1 text-ink">{INPUT_PROVENANCE.verification}</dd>
                </div>
                <div className="sm:col-span-2">
                  <dt>Reviewer field</dt>
                  <dd className="mt-1 text-ink">{INPUT_PROVENANCE.reviewer}</dd>
                </div>
              </dl>
              <p className="mt-4 border-t border-rule/70 pt-4 text-xs leading-5 text-ink-soft">
                Provenance is shown as sent by the existing request. This route does not infer or
                verify source references.
              </p>
            </div>
          </LedgerPanel>
        </aside>
      </div>
    </div>
  );
}
