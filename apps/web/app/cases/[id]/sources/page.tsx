"use client";
import { useEffect, useRef, useState } from "react";
import { DocumentViewer } from "../../../../components/viewer/DocumentViewer";
import type {
  SourceSummary,
  SourceVersionSummary,
} from "../../../../components/viewer/types";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Diagnostic = { id: string; code: string; detail: string; acknowledged_by: string };

export default function SourceViewerPage() {
  const { workspaceId: ws, caseId } = useCase();
  const [sources, setSources] = useState<SourceSummary[]>([]);
  const [sourcesLoading, setSourcesLoading] = useState(true);
  const [sourcesError, setSourcesError] = useState<ApiError | null>(null);
  const [sourceId, setSourceId] = useState("");
  const [versions, setVersions] = useState<SourceVersionSummary[]>([]);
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
    setSourcesLoading(true);
    setSourcesError(null);
    apiFetch<{ items: SourceSummary[] }>(`/cases/${caseId}/sources?workspace_id=${ws}`)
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
      const body = await apiFetch<{ versions: SourceVersionSummary[] }>(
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

  return (
    <main>
      <h1>Source viewer</h1>
      {sourcesLoading ? (
        <LoadingState message="Loading sources…" />
      ) : sourcesError ? (
        <ApiErrorView error={sourcesError} />
      ) : sources.length === 0 ? (
        <p data-testid="sources-empty">No sources in this case yet.</p>
      ) : (
        <label>
          Source{" "}
          <select
            aria-label="source"
            value={sourceId}
            onChange={(e) => void chooseSource(e.target.value)}
            data-testid="source-select"
          >
            <option value="">Select a source…</option>
            {sources.map((s) => (
              <option key={s.id} value={s.id}>
                {s.original_filename || s.id.slice(0, 8)} ({s.source_type})
              </option>
            ))}
          </select>
        </label>
      )}
      {sourceId ? (
        versionsLoading ? (
          <LoadingState message="Loading versions…" />
        ) : (
          <label>
            Version{" "}
            <select
              aria-label="source version"
              value={versionId}
              onChange={(e) => void openVersion(e.target.value)}
              data-testid="version-select"
            >
              <option value="">Select a version…</option>
              {versions.map((v) => (
                <option key={v.id} value={v.id}>
                  v{v.version_no} — {v.status}/{v.processing_status}
                </option>
              ))}
            </select>
          </label>
        )
      ) : null}
      <p data-testid="viewer-message">{message}</p>
      {openVersionId ? (
        <DocumentViewer versionId={openVersionId} workspaceId={ws} />
      ) : null}
      <ul>
        {diagnostics.map((d) => (
          <li key={d.id}>
            {d.code}
            {d.acknowledged_by ? ` (acked by ${d.acknowledged_by})` : " (unacknowledged)"}
          </li>
        ))}
      </ul>
    </main>
  );
}
