"use client";
import { useEffect, useRef, useState } from "react";
import {
  Badge,
  FIELD_CONTROL_CLASS,
  Field,
  LedgerPanel,
  PageHeader,
  PanelHeader,
  cx,
} from "../../../../components/ui/ledger";
import { DocumentViewer } from "../../../../components/viewer/DocumentViewer";
import { RecipeEvidenceReview } from "../../../../components/viewer/RecipeEvidenceReview";
import type {
  SourceSummary,
  SourceVersionSummary,
} from "../../../../components/viewer/types";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Diagnostic = { id: string; code: string; detail: string; acknowledged_by: string };
type SourceRow = SourceSummary & { duplicate_of_artifact?: boolean };
type VersionRow = SourceVersionSummary & {
  artifact_id?: string;
  asserted_effective_date?: string;
};

export default function SourceViewerPage() {
  const { workspaceId, caseId } = useCase();
  return <SourceViewer key={`${workspaceId}:${caseId}`} ws={workspaceId} caseId={caseId} />;
}

function SourceViewer({ ws, caseId }: { ws: string; caseId: string }) {
  const [sources, setSources] = useState<SourceRow[]>([]);
  const [sourcesLoading, setSourcesLoading] = useState(true);
  const [sourcesError, setSourcesError] = useState<ApiError | null>(null);
  const [sourceId, setSourceId] = useState("");
  const [versions, setVersions] = useState<VersionRow[]>([]);
  const [versionsLoading, setVersionsLoading] = useState(false);
  const [versionId, setVersionId] = useState("");
  const [openVersionId, setOpenVersionId] = useState("");
  const [diagnostics, setDiagnostics] = useState<Diagnostic[]>([]);
  const [message, setMessage] = useState("");
  const sourceRequestSeq = useRef(0);
  const sourceRequestAbort = useRef<AbortController | null>(null);
  const versionRequestSeq = useRef(0);
  const versionRequestAbort = useRef<AbortController | null>(null);

  useEffect(() => {
    return () => {
      sourceRequestAbort.current?.abort();
      versionRequestAbort.current?.abort();
    };
  }, []);

  useEffect(() => {
    let cancelled = false;
    apiFetch<{ items: SourceRow[] }>(`/cases/${caseId}/sources?workspace_id=${ws}`)
      .then((body) => {
        if (!cancelled) setSources(body.items);
      })
      .catch((e) => {
        if (!cancelled) setSourcesError(e as ApiError);
      })
      .finally(() => {
        if (!cancelled) setSourcesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [ws, caseId]);

  async function chooseSource(id: string) {
    sourceRequestSeq.current += 1;
    const requestId = sourceRequestSeq.current;
    sourceRequestAbort.current?.abort();
    const controller = new AbortController();
    sourceRequestAbort.current = controller;

    setSourceId(id);
    setVersions([]);
    setVersionId("");
    setOpenVersionId("");
    setDiagnostics([]);
    setMessage("");
    setSourcesError(null);
    versionRequestSeq.current += 1;
    versionRequestAbort.current?.abort();
    versionRequestAbort.current = null;
    if (!id) {
      setVersionsLoading(false);
      return;
    }
    setVersionsLoading(true);
    try {
      const body = await apiFetch<{ versions: VersionRow[] }>(
        `/sources/${id}?workspace_id=${ws}`,
        { signal: controller.signal },
      );
      if (requestId === sourceRequestSeq.current) setVersions(body.versions);
    } catch (e) {
      if (requestId === sourceRequestSeq.current && !controller.signal.aborted) {
        setSourcesError(e as ApiError);
      }
    } finally {
      if (requestId === sourceRequestSeq.current) setVersionsLoading(false);
    }
  }

  async function openVersion(id: string) {
    versionRequestSeq.current += 1;
    const requestId = versionRequestSeq.current;
    versionRequestAbort.current?.abort();
    const controller = new AbortController();
    versionRequestAbort.current = controller;

    setVersionId(id);
    setOpenVersionId(id);
    setDiagnostics([]);
    setMessage("");
    setSourcesError(null);
    if (!id) return;
    try {
      const dbody = await apiFetch<{ items: Diagnostic[] }>(
        `/sources/versions/${id}/diagnostics?workspace_id=${ws}`,
        { signal: controller.signal },
      );
      if (requestId === versionRequestSeq.current) {
        setDiagnostics(dbody.items);
        setMessage(`version ${id.slice(0, 8)}: ${dbody.items.length} diagnostic(s)`);
      }
    } catch (e) {
      if (requestId === versionRequestSeq.current && !controller.signal.aborted) {
        setSourcesError(e as ApiError);
        setMessage(`diagnostics failed: ${(e as ApiError).status}`);
      }
    }
  }

  const selectedSource = sources.find((source) => source.id === sourceId) ?? null;
  const selectedVersion = versions.find((version) => version.id === versionId) ?? null;

  if (sourcesLoading) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Evidence tools / Source library"
          title="Source viewer"
          description="Read an authorized source version in its canonical page frame and inspect processing diagnostics."
        />
        <LoadingState message="Loading sources…" />
      </div>
    );
  }

  if (sourcesError && sources.length === 0) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Evidence tools / Source library"
          title="Source viewer"
          description="Read an authorized source version in its canonical page frame and inspect processing diagnostics."
        />
        <ApiErrorView error={sourcesError} />
      </div>
    );
  }

  if (sources.length === 0) {
    return (
      <div className="space-y-8">
        <PageHeader
          eyebrow="Evidence tools / Source library"
          title="Source viewer"
          description="Read an authorized source version in its canonical page frame and inspect processing diagnostics."
        />
        <LedgerPanel className="px-6 py-14 text-center sm:px-10 sm:py-18">
          <p className="ledger-kicker">Corpus / Empty</p>
          <p data-testid="sources-empty" className="mt-3 font-display text-2xl text-ink">
            No sources in this case yet.
          </p>
          <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-ink-soft">
            Add a source from the upload route. Its immutable original and versions will then appear
            in this library.
          </p>
        </LedgerPanel>
      </div>
    );
  }

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Evidence tools / Source library"
        title="Source viewer"
        description="Read an authorized source version in its canonical page frame and inspect processing diagnostics."
      />

      {sourcesError ? <ApiErrorView error={sourcesError} /> : null}

      <LedgerPanel>
        <PanelHeader
          eyebrow="01 / Source library"
          title="Choose a source and version"
          description="The library lists only sources returned for this workspace and case."
        />
        <div className="grid gap-5 p-5 sm:p-6 lg:grid-cols-2">
          <Field label="Source" htmlFor="source-select">
            <select
              id="source-select"
              aria-label="source"
              value={sourceId}
              onChange={(e) => void chooseSource(e.target.value)}
              data-testid="source-select"
              className={FIELD_CONTROL_CLASS}
            >
              <option value="">Select a source…</option>
              {sources.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.original_filename || s.id.slice(0, 8)} ({s.source_type})
                </option>
              ))}
            </select>
          </Field>

          {sourceId ? (
            versionsLoading ? (
              <div>
                <p className="font-mono text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-ink">
                  Version
                </p>
                <div className="mt-2">
                  <LoadingState message="Loading versions…" />
                </div>
              </div>
            ) : (
              <Field label="Version" htmlFor="version-select">
                <select
                  id="version-select"
                  aria-label="source version"
                  value={versionId}
                  onChange={(e) => void openVersion(e.target.value)}
                  data-testid="version-select"
                  className={FIELD_CONTROL_CLASS}
                >
                  <option value="">Select a version…</option>
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      v{v.version_no} — {v.status}/{v.processing_status}
                    </option>
                  ))}
                </select>
              </Field>
            )
          ) : (
            <div className="flex items-end">
              <p className="text-sm leading-6 text-ink-soft">
                Choose a source to load its version lineage.
              </p>
            </div>
          )}
        </div>

        {selectedSource ? (
          <div className="grid gap-5 border-t border-rule/70 px-5 py-5 sm:px-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <p className="ledger-kicker">Selected source</p>
                {selectedSource.duplicate_of_artifact ? (
                  <Badge tone="warning">Duplicate artifact</Badge>
                ) : null}
              </div>
              <p className="mt-2 break-words font-display text-xl leading-7 text-ink">
                {selectedSource.original_filename || "Untitled source"}
              </p>
              <p className="mt-1 break-all font-mono text-[0.62rem] tracking-[0.08em] text-ink-soft">
                {selectedSource.id}
              </p>
            </div>
            <dl className="grid gap-3 font-mono text-[0.62rem] uppercase tracking-[0.1em] text-ink-soft sm:grid-cols-2">
              <div>
                <dt>Source type</dt>
                <dd className="mt-1 break-words text-ink">{selectedSource.source_type || "Not reported"}</dd>
              </div>
              <div>
                <dt>Access basis</dt>
                <dd className="mt-1 break-words text-ink">
                  {selectedSource.access_basis || "Not reported"}
                </dd>
              </div>
            </dl>
          </div>
        ) : null}

        {sourceId ? (
          <div className="border-t border-rule/70 px-5 py-5 sm:px-6">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="ledger-kicker">Version strip</p>
              <p className="font-mono text-[0.6rem] uppercase tracking-[0.12em] text-ink-soft">
                {versions.length} version(s)
              </p>
            </div>
            {versionsLoading ? (
              <p className="mt-3 font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft">
                Loading version lineage…
              </p>
            ) : versions.length === 0 ? (
              <p className="mt-3 text-sm leading-6 text-ink-soft">
                No versions returned for this source.
              </p>
            ) : (
              <ol
                aria-label="Version strip"
                data-testid="version-strip"
                className="mt-3 flex gap-2 overflow-x-auto pb-1"
              >
                {versions.map((version) => {
                  const active = version.id === versionId;
                  return (
                    <li
                      key={version.id}
                      data-selected={active ? "true" : undefined}
                      className={cx(
                        "min-w-[9.5rem] border-l-2 py-1 pl-3",
                        active ? "border-accent" : "border-rule",
                      )}
                    >
                      <p className="font-mono text-[0.62rem] font-semibold uppercase tracking-[0.12em] text-ink">
                        v{version.version_no}
                      </p>
                      <p className="mt-1 text-xs text-ink-soft">
                        {version.status} / {version.processing_status}
                      </p>
                      <p className="mt-1 text-[0.68rem] leading-5 text-ink-soft">
                        effective {version.asserted_effective_date || "not asserted"}
                      </p>
                      <p className="mt-1 break-all font-mono text-[0.56rem] text-ink-soft/80">
                        {version.id.slice(0, 8)}
                      </p>
                    </li>
                  );
                })}
              </ol>
            )}
          </div>
        ) : null}
      </LedgerPanel>

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.55fr)_minmax(18rem,1fr)]">
        <LedgerPanel className="min-w-0">
          <PanelHeader
            eyebrow="02 / Document"
            title={selectedVersion ? `Version ${selectedVersion.version_no}` : "Document viewer"}
            description={
              selectedVersion
                ? "Canonical page frame with the existing region overlay and fit-width controls."
                : "Open a version to inspect its pages, regions, and coordinates."
            }
          />
          <div className="min-w-0 overflow-x-auto p-4 sm:p-5">
            {openVersionId ? (
              <>
                <DocumentViewer versionId={openVersionId} workspaceId={ws} />
                <RecipeEvidenceReview key={openVersionId} versionId={openVersionId} ws={ws} caseId={caseId} />
              </>
            ) : (
              <div className="border border-dashed border-rule px-5 py-12 text-center">
                <p className="font-display text-xl text-ink">No version open</p>
                <p className="mx-auto mt-2 max-w-md text-sm leading-6 text-ink-soft">
                  Choose a source and version above. The viewer will load the authorized original
                  without changing its canonical page geometry.
                </p>
              </div>
            )}
          </div>
        </LedgerPanel>

        <LedgerPanel className="min-w-0">
          <PanelHeader
            eyebrow="03 / Processing"
            title="Diagnostics"
            description="Diagnostics are returned by the selected source version; acknowledgement state is shown as reported."
          />
          <div className="p-5 sm:p-6">
            <p
              data-testid="viewer-message"
              role="status"
              aria-live="polite"
              className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
            >
              {message}
            </p>
            {openVersionId ? (
              diagnostics.length === 0 ? (
                <p className="mt-4 text-sm leading-6 text-ink-soft">
                  No diagnostics returned for this version.
                </p>
              ) : (
                <ul data-testid="diagnostics-list" className="mt-4 space-y-3">
                  {diagnostics.map((d) => (
                    <li key={d.id} className="border-l-2 border-stamp/50 pl-3">
                      <p className="break-words font-mono text-[0.65rem] font-semibold uppercase tracking-[0.1em] text-ink">
                        {d.code}
                        <span className="font-normal normal-case tracking-normal text-ink-soft">
                          {d.acknowledged_by
                            ? ` (acked by ${d.acknowledged_by})`
                            : " (unacknowledged)"}
                        </span>
                      </p>
                      {d.detail ? (
                        <p className="mt-1 break-words text-sm leading-6 text-ink-soft">{d.detail}</p>
                      ) : null}
                    </li>
                  ))}
                </ul>
              )
            ) : (
              <p className="mt-4 text-sm leading-6 text-ink-soft">
                Select a version to load its processing diagnostics.
              </p>
            )}
          </div>
        </LedgerPanel>
      </div>
    </div>
  );
}
