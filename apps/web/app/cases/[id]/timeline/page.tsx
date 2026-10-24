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

type TimelineDoc = {
  id: string;
  source_version_id: string;
  role: string;
  asserted_effective_date: string;
};
type Relationship = {
  id: string;
  earlier: string;
  later: string;
  status: string;
  confidence: string;
};
type TimelineResult = {
  contract?: { id: string; identifier: string };
  documents: TimelineDoc[];
  relationships: Relationship[];
};

export default function TimelinePage() {
  const [contractId, setContractId] = useState("");
  const [documents, setDocuments] = useState<TimelineDoc[]>([]);
  const [relationships, setRelationships] = useState<Relationship[]>([]);
  const [contract, setContract] = useState<{ id: string; identifier: string } | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [hasLoaded, setHasLoaded] = useState(false);
  const { workspaceId: ws, caseId } = useCase();

  async function load() {
    if (!contractId) return;
    setMessage("loading…");
    setError(null);
    setHasLoaded(false);
    try {
      const body = await apiFetch<TimelineResult>(
        `/contracts/${contractId}/timeline?workspace_id=${ws}`,
      );
      setDocuments(body.documents);
      setRelationships(body.relationships);
      setContract(body.contract ?? null);
      setHasLoaded(true);
      setMessage(
        `case ${caseId}: ${body.documents.length} version(s), ${body.relationships.length} relationship(s)`,
      );
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`load failed: ${err.status}`);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Evidence tools / Amendment control"
        title="Amendment timeline"
        description="Read the contract document assertions and supersession relationships returned for the selected contract."
      />

      <LedgerPanel>
        <PanelHeader
          eyebrow="01 / Contract scope"
          title="Load a contract timeline"
          description="The contract identifier is supplied by the reviewer; no date or relationship is inferred."
        />
        <div className="space-y-5 p-5 sm:p-6">
          <Field
            label="Contract ID"
            htmlFor="timeline-contract"
            className="max-w-2xl"
          >
            <input
              id="timeline-contract"
              aria-label="contract id"
              placeholder="contract id"
              value={contractId}
              onChange={(e) => setContractId(e.target.value)}
              className={FIELD_CONTROL_CLASS}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 pt-5">
            <Button onClick={load}>Load timeline</Button>
            <p className="max-w-md text-xs leading-5 text-ink-soft">
              Effective dates are displayed exactly as returned; an empty value is shown as unknown.
            </p>
          </div>
          <p
            data-testid="timeline-message"
            role="status"
            aria-live="polite"
            className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
          >
            {message}
          </p>
          {error ? <ApiErrorView error={error} /> : null}
        </div>
      </LedgerPanel>

      {hasLoaded ? (
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1.3fr)_minmax(19rem,1fr)]">
          <LedgerPanel className="min-w-0">
            <PanelHeader
              eyebrow="02 / Amendment ledger"
              title="Document assertions"
              description={
                contract
                  ? `Contract ${contract.identifier || contract.id}`
                  : "Records in the order returned by the contract timeline endpoint."
              }
              actions={<Badge>{documents.length} version(s)</Badge>}
            />
            {documents.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm leading-6 text-ink-soft sm:px-6">
                No version records returned for this contract.
              </p>
            ) : (
              <ol className="divide-y divide-rule/70">
                {documents.map((d, index) => {
                  const effectiveDate = d.asserted_effective_date || "unknown";
                  return (
                    <li
                      key={d.id}
                      data-testid={`timeline-document-${d.id}`}
                      className="grid gap-4 px-5 py-5 sm:grid-cols-[3rem_minmax(0,1fr)] sm:px-6"
                    >
                      <div className="flex items-start gap-2 sm:flex-col sm:gap-1">
                        <span className="font-mono text-[0.62rem] tracking-[0.14em] text-ink-soft/70">
                          {String(index + 1).padStart(2, "0")}
                        </span>
                        <span aria-hidden="true" className="mt-1 h-2 w-2 rounded-full bg-accent" />
                      </div>
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <Badge tone="neutral">{d.role}</Badge>
                          {effectiveDate === "unknown" ? (
                            <Badge tone="warning">unknown date</Badge>
                          ) : null}
                        </div>
                        <p className="mt-2 break-words font-display text-xl leading-7 text-ink">
                          [{d.role}] {d.source_version_id.slice(0, 8)} — effective {effectiveDate}
                        </p>
                        <dl className="mt-3 grid gap-3 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
                          <div>
                            <dt>Source version</dt>
                            <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                              {d.source_version_id}
                            </dd>
                          </div>
                          <div>
                            <dt>Assertion record</dt>
                            <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                              {d.id}
                            </dd>
                          </div>
                        </dl>
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </LedgerPanel>

          <LedgerPanel className="min-w-0 self-start">
            <PanelHeader
              eyebrow="03 / Relationships"
              title="Supersession records"
              description="Relationship status and confidence are displayed as returned, not interpreted as truth."
              actions={<Badge>{relationships.length} relationship(s)</Badge>}
            />
            {relationships.length === 0 ? (
              <p className="px-5 py-12 text-center text-sm leading-6 text-ink-soft sm:px-6">
                No supersession relationships returned for this contract.
              </p>
            ) : (
              <ul data-testid="timeline-relationships" className="divide-y divide-rule/70">
                {relationships.map((r) => (
                  <li key={r.id} className="space-y-3 px-5 py-5 sm:px-6">
                    <p className="break-words font-mono text-[0.68rem] leading-6 text-ink">
                      {r.earlier.slice(0, 8)} → {r.later.slice(0, 8)} — {r.status} ({r.confidence})
                    </p>
                    <div className="flex flex-wrap gap-2">
                      <Badge tone="accent">{r.status}</Badge>
                      <Badge tone="neutral">confidence: {r.confidence}</Badge>
                    </div>
                    <dl className="space-y-2 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft">
                      <div>
                        <dt>Earlier version</dt>
                        <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                          {r.earlier}
                        </dd>
                      </div>
                      <div>
                        <dt>Later version</dt>
                        <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                          {r.later}
                        </dd>
                      </div>
                      <div>
                        <dt>Relationship record</dt>
                        <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                          {r.id}
                        </dd>
                      </div>
                    </dl>
                  </li>
                ))}
              </ul>
            )}
          </LedgerPanel>
        </div>
      ) : null}
    </div>
  );
}
