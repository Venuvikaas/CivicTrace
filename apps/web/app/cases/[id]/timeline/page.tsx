"use client";
import { useEffect, useState } from "react";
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
type Contract = {
  id: string;
  identifier: string;
  title: string;
  status: string;
};
type Relationship = {
  id: string;
  earlier: string;
  later: string;
  status: string;
  confidence: string;
  applicability: Record<string, unknown>;
};
type TimelineResult = {
  contract: { id: string; identifier: string };
  documents: TimelineDoc[];
  clauses: {
    id: string;
    clause_ref: string;
    line_item_ref: string;
    asserted_value: string;
    milestone: string;
  }[];
  relationships: Relationship[];
  decisions: { id: string; status: string; selected: string; scope: string }[];
};

export default function TimelinePage() {
  const { workspaceId: ws, caseId } = useCase();
  return <TimelineWorkspace key={`${ws}:${caseId}`} ws={ws} caseId={caseId} />;
}

function TimelineWorkspace({ ws, caseId }: { ws: string; caseId: string }) {
  const [contracts, setContracts] = useState<Contract[]>([]);
  const [listing, setListing] = useState(true);
  const [contractsLoaded, setContractsLoaded] = useState(false);
  const [contractId, setContractId] = useState("");
  const [timeline, setTimeline] = useState<TimelineResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [reload, setReload] = useState(0);
  const [message, setMessage] = useState("loading contracts…");
  const [error, setError] = useState<ApiError | null>(null);
  const selectedContract = contracts.find((item) => item.id === contractId);
  const selectedId = selectedContract?.id;

  useEffect(() => {
    let active = true;
    async function listContracts() {
      try {
        const body = await apiFetch<{ items: Contract[] }>(
          `/cases/${caseId}/contracts?workspace_id=${ws}`,
        );
        if (!active) return;
        setContracts(body.items);
        setContractsLoaded(true);
        setContractId(body.items[0]?.id ?? "");
        setMessage(body.items.length ? "loading…" : "No contracts returned for this case.");
      } catch (e) {
        if (!active) return;
        const err = e as ApiError;
        setError(err);
        setMessage(`load failed: ${err.status}`);
      } finally {
        if (active) setListing(false);
      }
    }
    void listContracts();
    return () => { active = false; };
  }, [ws, caseId]);

  useEffect(() => {
    if (!selectedId) return;
    let active = true;
    async function loadTimeline() {
      setLoading(true);
      setMessage("loading…");
      setError(null);
      setTimeline(null);
      try {
        const body = await apiFetch<TimelineResult>(
          `/contracts/${selectedId}/timeline?workspace_id=${ws}`,
        );
        if (!active) return;
        setTimeline(body);
        setMessage(
          `case ${caseId}: ${body.documents.length} version(s), ${body.relationships.length} relationship(s)`,
        );
      } catch (e) {
        if (!active) return;
        const err = e as ApiError;
        setError(err);
        setMessage(`load failed: ${err.status}`);
      } finally {
        if (active) setLoading(false);
      }
    }
    void loadTimeline();
    return () => { active = false; };
  }, [selectedId, ws, caseId, reload]);

  const { contract, documents = [], relationships = [], clauses = [], decisions = [] } = timeline ?? {};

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
          description="Select a contract returned for this case. Its timeline loads automatically; selection does not confirm a controlling source."
        />
        <div className="space-y-5 p-5 sm:p-6">
          <Field
            label="Contract"
            htmlFor="timeline-contract"
            className="max-w-2xl"
          >
            <select
              id="timeline-contract"
              data-testid="timeline-contract-select"
              value={contractId}
              disabled={listing || !contracts.length}
              onChange={(e) => {
                if (!contracts.some((item) => item.id === e.target.value)) return;
                setTimeline(null);
                setError(null);
                setContractId(e.target.value);
              }}
              className={FIELD_CONTROL_CLASS}
            >
              <option value="" disabled>
                {listing ? "Loading contracts…" : "Select a contract"}
              </option>
              {contracts.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.identifier || item.id}{item.title ? ` — ${item.title}` : ""} ({item.status})
                </option>
              ))}
            </select>
          </Field>
          {selectedContract ? (
            <p className="flex flex-wrap items-center gap-2 text-sm text-ink-soft">
              Contract status: <Badge>{selectedContract.status}</Badge>
              <span className="break-all font-mono text-xs">{selectedContract.id}</span>
            </p>
          ) : null}
          {contractsLoaded && !contracts.length ? (
            <p data-testid="timeline-no-contracts" className="text-sm leading-6 text-ink-soft">
              No contracts returned for this case. A contract must be recorded before its timeline can be loaded.
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 pt-5">
            <Button
              onClick={() => { setTimeline(null); setReload((value) => value + 1); }}
              disabled={!selectedId || listing || loading}
            >
              Load timeline
            </Button>
            <p className="max-w-md text-xs leading-5 text-ink-soft">
              Records retain API assertion order. Asserted effective dates are shown as returned;
              an empty value is unknown. Dates alone do not establish precedence.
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

      {timeline ? (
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
                      <Badge tone={r.status === "confirmed" ? "success" : "warning"}>
                        {r.status}
                      </Badge>
                      <Badge tone="neutral">confidence: {r.confidence}</Badge>
                    </div>
                    {r.status === "proposed" ? (
                      <p className="text-sm leading-6 text-ink-soft">
                        Proposed relationship — requires human review; it does not confirm a controlling source.
                      </p>
                    ) : null}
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
                        <dt>Applicability</dt>
                        <dd className="mt-1 break-words normal-case tracking-normal text-ink">
                          {Object.keys(r.applicability).length ? JSON.stringify(r.applicability) : "Not specified"}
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

      {timeline ? (
        <div className="grid gap-6 xl:grid-cols-2">
          <LedgerPanel className="min-w-0 self-start">
            <PanelHeader
              eyebrow="04 / Clauses"
              title="Clause assertions"
              description="Asserted values are displayed as returned; they are not verified by timeline selection."
            />
            {clauses.length ? (
              <ul data-testid="timeline-clauses" className="divide-y divide-rule/70">
                {clauses.map((clause) => (
                  <li key={clause.id} className="space-y-2 p-5 text-sm leading-6 text-ink sm:p-6">
                    <p className="break-words font-mono">{clause.clause_ref || "No clause reference"}</p>
                    <p className="break-words">Asserted value: {clause.asserted_value || "Not specified"}</p>
                    <p className="break-words text-ink-soft">Line item: {clause.line_item_ref || "Not specified"}</p>
                    <p className="break-words text-ink-soft">Milestone: {clause.milestone || "Not specified"}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="p-5 text-sm text-ink-soft sm:p-6">No clause assertions returned.</p>
            )}
          </LedgerPanel>
          <LedgerPanel className="min-w-0 self-start">
            <PanelHeader
              eyebrow="05 / Human decisions"
              title="Case controlling decisions"
              description="The endpoint returns decisions for the case. Read each scope and current status; selecting a contract does not confirm or refresh a decision."
            />
            {decisions.length ? (
              <ul data-testid="timeline-decisions" className="divide-y divide-rule/70">
                {decisions.map((decision) => (
                  <li key={decision.id} className="space-y-3 p-5 text-sm leading-6 sm:p-6">
                    <Badge tone={decision.status === "confirmed" ? "success" : "warning"}>
                      {decision.status}
                    </Badge>
                    <p className="break-words text-ink">Scope: {decision.scope || "Not specified"}</p>
                    <p className="break-all font-mono text-xs text-ink-soft">
                      Selected source version: {decision.selected || "No source selected"}
                    </p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="p-5 text-sm text-ink-soft sm:p-6">No controlling decisions returned.</p>
            )}
          </LedgerPanel>
        </div>
      ) : null}
    </div>
  );
}
