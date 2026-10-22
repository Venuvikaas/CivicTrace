"use client";
import { useState } from "react";
import {
  Button,
  ButtonLink,
  LedgerPanel,
  PageHeader,
} from "../../../components/ui/ledger";
import { ApiError, apiFetch } from "../../../lib/api";
import { ApiErrorView } from "../../../lib/api-state";
import { useWorkspaceId } from "../../../lib/workspace-context";

type CreatedCase = { id: string; title?: string };

export default function NewCasePage() {
  const [title, setTitle] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [createdCase, setCreatedCase] = useState<CreatedCase | null>(null);
  const ws = useWorkspaceId();

  async function submit() {
    setError(null);
    setCreatedCase(null);
    try {
      const created = await apiFetch<{ id?: string; title?: string } | undefined>(
        `/workspaces/${ws}/cases`,
        { method: "POST", body: { title } },
      );
      setMessage("created");
      if (created && typeof created.id === "string" && created.id) {
        setCreatedCase({
          id: created.id,
          title: typeof created.title === "string" ? created.title : undefined,
        });
      }
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setMessage(`failed: ${err.status}`);
    }
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Case register / New entry"
        title="New case"
        description="Open a bounded record for a matter. Its scope, sources, claims, and review trail stay attached to this case."
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1.55fr)_minmax(17rem,1fr)]">
        <LedgerPanel>
          <div className="border-b border-rule px-5 py-4 sm:px-6">
            <p className="ledger-kicker">Case identity</p>
            <h2 className="mt-1 font-display text-2xl text-ink">Name the record</h2>
            <p className="mt-1 text-sm leading-6 text-ink-soft">
              Use a short, neutral name that identifies the matter.
            </p>
          </div>

          <div className="space-y-5 p-5 sm:p-6">
            <div>
              <label
                htmlFor="case-title"
                className="font-mono text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-ink"
              >
                Title
              </label>
              <input
                id="case-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                aria-describedby="case-title-hint"
                placeholder="e.g. 2026 procurement review"
                className="mt-2 w-full rounded-sm border border-rule bg-paper/80 px-3.5 py-3 font-display text-lg text-ink placeholder:font-sans placeholder:text-sm placeholder:text-ink-soft/60"
              />
              <p id="case-title-hint" className="mt-2 text-xs leading-5 text-ink-soft">
                A title is required. Scope and disclosure details can be set after creation.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 pt-5">
              <Button onClick={submit}>Create</Button>
              <ButtonLink href="/cases" variant="quiet">
                Back to register
              </ButtonLink>
            </div>

            <p
              data-testid="new-case-message"
              role="status"
              aria-live="polite"
              className="min-h-5 font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
            >
              {message}
            </p>

            {createdCase ? (
              <div
                data-testid="new-case-created"
                className="border-l-2 border-success bg-success/5 px-4 py-4"
              >
                <p className="ledger-kicker text-success">Case created</p>
                <p className="mt-1 text-sm leading-6 text-ink-soft">
                  The case is now in the register. Open it to add sources and claims.
                </p>
                <ButtonLink
                  href={`/cases/${createdCase.id}/claims`}
                  variant="secondary"
                  className="mt-4"
                >
                  Open case
                </ButtonLink>
              </div>
            ) : null}

            {message === "created" && !createdCase ? (
              <p className="text-sm leading-6 text-ink-soft">
                The API did not return a case identifier, so no case link is available.
              </p>
            ) : null}

            {error ? <ApiErrorView error={error} /> : null}
          </div>
        </LedgerPanel>

        <aside className="space-y-5">
          <LedgerPanel className="p-5 sm:p-6">
            <p className="ledger-kicker">Entry rules</p>
            <ul className="mt-4 space-y-3 text-sm leading-6 text-ink-soft">
              <li className="border-l border-rule pl-3">
                New cases enter the register as <strong className="text-ink">draft</strong>.
              </li>
              <li className="border-l border-rule pl-3">
                The creating principal is recorded as case lead.
              </li>
              <li className="border-l border-rule pl-3">
                Only a title is required to open the case.
              </li>
            </ul>
          </LedgerPanel>

          <LedgerPanel className="p-5 sm:p-6">
            <p className="ledger-kicker">After creation</p>
            <p className="mt-3 text-sm leading-6 text-ink-soft">
              The case receives its own workspace navigation. Add sources and claims from there;
              every action remains permission-gated.
            </p>
            <p className="mt-3 text-sm leading-6 text-ink-soft">
              No evidence is uploaded on this screen.
            </p>
          </LedgerPanel>
        </aside>
      </div>
    </div>
  );
}
