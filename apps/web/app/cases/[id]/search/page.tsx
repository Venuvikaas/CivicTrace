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

type Candidate = {
  id: string;
  route: string;
  source_version_id: string;
  target_type: string;
  target_id: string;
  route_rank: number;
  fused_rank: number;
  fused_score: number;
  matched_text: string;
  superseded_warning: boolean;
  reason?: { route_ranks?: Record<string, number> };
};

type SearchResult = {
  candidates: Candidate[];
  routes: string[];
  errors?: { route: string; detail: string }[];
};

export default function SearchPage() {
  const [query, setQuery] = useState("LI-042");
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [routes, setRoutes] = useState<string[]>([]);
  const [errors, setErrors] = useState<{ route: string; detail: string }[]>([]);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [hasSearched, setHasSearched] = useState(false);
  const { workspaceId: ws, caseId } = useCase();

  async function search() {
    setHasSearched(true);
    setMessage("searching…");
    setError(null);
    try {
      const body = await apiFetch<SearchResult>(
        `/cases/${caseId}/retrieval-runs?workspace_id=${ws}`,
        { method: "POST", body: { query_text: query } },
      );
      setCandidates(body.candidates);
      setRoutes(body.routes);
      setErrors(body.errors ?? []);
      setMessage(`${body.candidates.length} candidate(s) via ${body.routes.join("+")}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`search failed: ${err.code}`);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Evidence tools / Retrieval"
        title="Evidence search"
        description="Run the existing retrieval contract and inspect candidate provenance, route ranks, and source versions separately."
      />

      <LedgerPanel>
        <PanelHeader
          eyebrow="01 / Query"
          title="Compose the query"
          description="The request sends the query text unchanged; route selection remains a backend concern."
        />
        <div className="space-y-5 p-5 sm:p-6">
          <Field label="Query" htmlFor="search-query">
            <input
              id="search-query"
              aria-label="query"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Identifier, clause, term, or table value"
              className={FIELD_CONTROL_CLASS}
            />
          </Field>
          <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 pt-5">
            <Button onClick={search}>Search</Button>
            <p className="max-w-md text-xs leading-5 text-ink-soft">
              Results are candidates for review, not confirmed evidence.
            </p>
          </div>
          <p
            data-testid="search-message"
            role="status"
            aria-live="polite"
            className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
          >
            {message}
          </p>
          {error ? <ApiErrorView error={error} /> : null}
        </div>
      </LedgerPanel>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(18rem,1fr)]">
        <LedgerPanel className="min-w-0">
          <PanelHeader
            eyebrow="02 / Candidate ledger"
            title="Retrieved candidates"
            description="Each row preserves the returned route, ranks, match text, and source-version identity."
            actions={
              <Badge tone="neutral">
                {candidates.length} candidate(s)
              </Badge>
            }
          />
          {!hasSearched ? (
            <p className="px-5 py-12 text-center text-sm leading-6 text-ink-soft sm:px-6">
              Run a query to populate the candidate ledger.
            </p>
          ) : candidates.length === 0 ? (
            <p className="px-5 py-12 text-center text-sm leading-6 text-ink-soft sm:px-6">
              No candidates returned for this query.
            </p>
          ) : (
            <ol className="divide-y divide-rule/70">
              {candidates.map((c) => {
                const routeRanks = Object.entries(c.reason?.route_ranks ?? {});
                return (
                  <li
                    key={c.id}
                    data-testid={`search-candidate-${c.id}`}
                    className="space-y-3 px-5 py-5 sm:px-6"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone="accent">{c.route}</Badge>
                      <span className="font-mono text-[0.62rem] uppercase tracking-[0.12em] text-ink-soft">
                        fused rank #{c.fused_rank}
                      </span>
                      <span className="font-mono text-[0.62rem] uppercase tracking-[0.12em] text-ink-soft">
                        score {String(c.fused_score)}
                      </span>
                      {c.superseded_warning ? (
                        <Badge tone="warning">superseded warning</Badge>
                      ) : null}
                    </div>

                    <p className="break-words font-display text-lg leading-7 text-ink">
                      [{c.route} #{c.fused_rank}] {c.target_type}:{c.target_id.slice(0, 8)} —{" "}
                      {c.matched_text || "—"}
                      {c.superseded_warning ? " (superseded warning)" : ""}
                    </p>

                    {c.matched_text ? (
                      <blockquote className="border-l-2 border-accent/40 bg-accent/5 px-4 py-3 text-sm leading-6 text-ink-soft">
                        {c.matched_text}
                      </blockquote>
                    ) : null}

                    <dl className="grid gap-3 font-mono text-[0.6rem] uppercase tracking-[0.1em] text-ink-soft sm:grid-cols-2">
                      <div className="min-w-0 sm:col-span-2">
                        <dt>Source version</dt>
                        <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                          {c.source_version_id}
                        </dd>
                      </div>
                      <div className="min-w-0">
                        <dt>Target</dt>
                        <dd className="mt-1 break-all normal-case tracking-normal text-ink">
                          {c.target_type} / {c.target_id}
                        </dd>
                      </div>
                      <div>
                        <dt>Route rank</dt>
                        <dd className="mt-1 text-ink">{c.route_rank}</dd>
                      </div>
                      {routeRanks.length > 0 ? (
                        <div className="min-w-0 sm:col-span-2">
                          <dt>Route ranks</dt>
                          <dd className="mt-1 flex flex-wrap gap-x-4 gap-y-1">
                            {routeRanks.map(([route, rank]) => (
                              <span key={route}>
                                {route} #{rank}
                              </span>
                            ))}
                          </dd>
                        </div>
                      ) : null}
                    </dl>
                  </li>
                );
              })}
            </ol>
          )}
        </LedgerPanel>

        <LedgerPanel className="min-w-0 self-start">
          <PanelHeader
            eyebrow="03 / Route diagnostics"
            title="Retrieval routes"
            description="Routes and failures reported by the run; unavailable routes remain visible."
          />
          <div className="space-y-4 p-5 sm:p-6">
            <ul className="flex flex-wrap gap-2" aria-label="Routes returned">
              {routes.map((route) => (
                <li key={route}>
                  <Badge tone="accent">{route}</Badge>
                </li>
              ))}
            </ul>
            <p className="font-mono text-[0.62rem] uppercase tracking-[0.12em] text-ink-soft">
              routes: {routes.join(", ")}
            </p>

            {errors.length > 0 ? (
              <div className="border-t border-rule/70 pt-4">
                <p className="ledger-kicker">Unavailable routes</p>
                <ul data-testid="route-errors" className="mt-2 space-y-2">
                  {errors.map((e) => (
                    <li
                      key={e.route}
                      className="border-l-2 border-stamp/50 pl-3 text-sm leading-6 text-ink-soft"
                    >
                      route {e.route} unavailable: {e.detail}
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="border-t border-rule/70 pt-4 text-sm leading-6 text-ink-soft">
                {hasSearched ? "No route failures returned." : "Run a query to inspect route failures."}
              </p>
            )}
          </div>
        </LedgerPanel>
      </div>
    </div>
  );
}
