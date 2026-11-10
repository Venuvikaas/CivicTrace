"use client";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  Badge,
  Button,
  ButtonLink,
  FIELD_CONTROL_CLASS,
  Field,
  LedgerPanel,
  PageHeader,
  PanelHeader,
  type BadgeTone,
} from "../../../../components/ui/ledger";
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

const CLAIM_STATE_TONES: Record<string, BadgeTone> = {
  draft: "neutral",
  evidence_gathering: "neutral",
  ready_for_challenge: "accent",
  reviewed: "accent",
  disputed: "warning",
  unresolved: "warning",
  approved_for_export: "success",
  corrected: "accent",
  retracted: "danger",
};

export default function ClaimsBoardPage() {
  const { workspaceId, caseId } = useCase();
  return <ClaimsBoard key={`${workspaceId}:${caseId}`} ws={workspaceId} caseId={caseId} />;
}

function ClaimsBoard({ ws, caseId }: { ws: string; caseId: string }) {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [hasLoaded, setHasLoaded] = useState(false);

  const requestSequence = useRef(0);
  const refresh = useCallback((signal?: AbortSignal) => {
    const sequence = ++requestSequence.current;
    return apiFetch<{ items: Claim[] }>(
      `/cases/${caseId}/claims?workspace_id=${ws}`, { signal },
    ).then((body) => {
      if (signal?.aborted || sequence !== requestSequence.current) return;
      setError(null);
      setClaims(body.items);
      setHasLoaded(true);
    }).catch((e) => {
      if (signal?.aborted || sequence !== requestSequence.current) return;
      setError(e as ApiError);
      setMessage(`load failed: ${(e as ApiError).status}`);
    });
  }, [ws, caseId]);

  useEffect(() => {
    const controller = new AbortController();
    void refresh(controller.signal);
    return () => { requestSequence.current += 1; controller.abort(); };
  }, [refresh]);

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
      await refresh();
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`rejected: ${err.code} ${err.detail}`);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Case workspace / Claims"
        title="Claim board"
        description="Assertions under review in this case, with their authoritative workflow state and version trail."
        actions={
          <div className="flex flex-wrap gap-3">
          <ButtonLink href={`/cases/${caseId}`} variant="quiet">Case overview</ButtonLink>
          <Button variant="secondary" onClick={() => void refresh()}>
            Refresh
          </Button>
          </div>
        }
      />

      <div className="flex flex-wrap items-start gap-4">
        <p
          data-testid="claims-message"
          role="status"
          aria-live="polite"
          className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
        >
          {message}
        </p>
        {error ? <ApiErrorView error={error} /> : null}
      </div>

      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(19rem,1fr)]">
        <LedgerPanel className="min-w-0">
          <PanelHeader
            eyebrow="01 / Register"
            title="Claims"
            description="Each row links to the claim dossier. State and version values are shown as returned."
            actions={<Badge tone="neutral">{claims.length} claim(s)</Badge>}
          />
          {claims.length === 0 ? (
            <div className="px-6 py-14 text-center sm:py-16">
              <p className="font-display text-2xl text-ink">
                {hasLoaded ? "No claims in this case yet" : "The claim register is not loaded"}
              </p>
              <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-ink-soft">
                {hasLoaded
                  ? "Create a claim to start its evidence requirements and review trail."
                  : "Use Refresh to read the claims returned for this case."}
              </p>
            </div>
          ) : (
            <ol className="divide-y divide-rule/70">
              {claims.map((c, index) => {
                const current =
                  c.versions.find((v) => v.version_no === c.version_no) ??
                  c.versions[c.versions.length - 1] ??
                  null;
                return (
                  <li key={c.id}>
                    <Link
                      href={`/cases/${caseId}/claims/${c.id}`}
                      data-testid={`claim-link-${c.id}`}
                      className="group grid gap-4 px-5 py-5 transition-colors hover:bg-paper-deep/35 sm:grid-cols-[2.5rem_minmax(0,1fr)] sm:px-6"
                    >
                      <span
                        aria-hidden="true"
                        className="font-mono text-[0.62rem] tracking-[0.14em] text-ink-soft/70"
                      >
                        {String(index + 1).padStart(2, "0")}
                      </span>
                      <span className="min-w-0">
                        <span className="flex flex-wrap items-start justify-between gap-3">
                          <span className="min-w-0 font-display text-xl leading-7 text-ink transition-colors group-hover:text-accent sm:text-2xl">
                            {c.title}
                          </span>
                          <span className="flex flex-wrap items-center gap-2">
                            <Badge tone={CLAIM_STATE_TONES[c.state] ?? "neutral"}>{c.state}</Badge>
                            <Badge tone="neutral">v{c.version_no}</Badge>
                          </span>
                        </span>

                        {current ? (
                          <span className="mt-3 block border-l-2 border-accent/30 pl-3">
                            <span className="block text-sm leading-6 text-ink-soft">
                              {current.wording}
                            </span>
                            {current.reason ? (
                              <span className="mt-1 block font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft/80">
                                reason: {current.reason}
                              </span>
                            ) : null}
                          </span>
                        ) : null}

                        <span className="mt-4 block">
                          <span className="ledger-kicker">Version trail</span>
                          <span className="mt-2 flex flex-wrap gap-2">
                            {c.versions.map((v) => (
                              <span
                                key={v.version_no}
                                className="inline-flex items-center rounded-sm border border-rule bg-paper-deep/30 px-2 py-1 font-mono text-[0.58rem] uppercase tracking-[0.1em] text-ink-soft"
                              >
                                v{v.version_no}
                              </span>
                            ))}
                          </span>
                        </span>

                        <span className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-rule/60 pt-3 font-mono text-[0.58rem] uppercase tracking-[0.12em] text-ink-soft">
                          <span>Claim ID: {c.id}</span>
                          <span className="inline-flex items-center gap-2 text-accent">
                            Open dossier
                            <span aria-hidden="true" className="transition-transform group-hover:translate-x-1">
                              →
                            </span>
                          </span>
                        </span>
                      </span>
                    </Link>
                  </li>
                );
              })}
            </ol>
          )}
        </LedgerPanel>

        <aside className="space-y-6">
          <LedgerPanel>
            <PanelHeader
              eyebrow="02 / New claim"
              title="Create a claim"
              description="Start a claim from the quantity-variance template, then continue in its dossier."
            />
            <div className="space-y-5 p-5 sm:p-6">
              <Field label="Claim title" htmlFor="claim-title-input">
                <input
                  id="claim-title-input"
                  aria-label="claim title"
                  placeholder="claim title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className={FIELD_CONTROL_CLASS}
                />
              </Field>
              <div className="border-t border-rule/70 pt-5">
                <Button onClick={() => void create()}>New quantity-variance claim</Button>
              </div>
              <p className="text-xs leading-5 text-ink-soft">
                The server owns claim creation, template versioning, and workflow transitions.
              </p>
            </div>
          </LedgerPanel>

          <LedgerPanel>
            <PanelHeader eyebrow="03 / Register notes" title="Review context" />
            <div className="space-y-3 p-5 text-sm leading-6 text-ink-soft sm:p-6">
              <p>Only claims returned for this case and workspace are shown.</p>
              <p>
                Workflow state is a record of server-owned review progress, not a local approval
                decision.
              </p>
            </div>
          </LedgerPanel>
        </aside>
      </div>
    </div>
  );
}
