"use client";
import { useState } from "react";
import {
  Badge,
  Button,
  LedgerPanel,
  PageHeader,
  PanelHeader,
} from "../../../../components/ui/ledger";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type FinalizeResult = {
  source_id: string;
  version_id: string;
  artifact_sha256: string;
  duplicate_within_case: boolean;
  job_id: string;
  status: string;
};

export default function UploadPage() {
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState<ApiError | null>(null);
  const [session, setSession] = useState<FinalizeResult | null>(null);
  const { workspaceId: ws, caseId } = useCase();

  async function submit() {
    if (!file) return;
    setMessage("creating session…");
    setError(null);
    setSession(null);
    try {
      const created = await apiFetch<{ session_id: string; upload_url: string }>(
        `/cases/${caseId}/upload-sessions?workspace_id=${ws}`,
        {
          method: "POST",
          body: {
            filename: file.name,
            declared_mime: file.type,
            declared_size: file.size,
            source_type: "uploaded",
            access_basis: "lawfully obtained upload",
            idempotency_key: `${file.name}-${file.size}`,
          },
        },
      );
      setMessage("uploading bytes…");
      await apiFetch(created.upload_url, { method: "PUT", body: file });
      const body = await apiFetch<FinalizeResult>(
        `/upload-sessions/${created.session_id}/finalize?workspace_id=${ws}&case_id=${caseId}`,
        { method: "POST", body: {} },
      );
      setSession(body);
      setMessage(`accepted: ${body.source_id}`);
    } catch (e) {
      const err = e as ApiError;
      setError(err);
      setSession(null);
      setMessage(`session failed: ${err.status}`);
    }
  }

  const idempotencyKey = file ? `${file.name}-${file.size}` : "Available after file selection.";

  return (
    <div className="space-y-8">
      <PageHeader
        eyebrow="Evidence tools / Ingest"
        title="Upload source"
        description="Create an upload session, send the selected bytes, and finalize the immutable source record."
      />

      <div className="grid gap-6 xl:grid-cols-[minmax(0,1.45fr)_minmax(19rem,1fr)]">
        <LedgerPanel>
          <PanelHeader
            eyebrow="01 / File selection"
            title="Choose the original"
            description="The original is uploaded once and retained by the existing ingestion workflow."
          />
          <div className="space-y-5 p-5 sm:p-6">
            <div>
              <label
                htmlFor="source-file"
                className="font-mono text-[0.65rem] font-semibold uppercase tracking-[0.16em] text-ink"
              >
                Source file
              </label>
              <input
                id="source-file"
                type="file"
                aria-label="source file"
                data-testid="upload-file-input"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
                className="mt-2 block w-full cursor-pointer rounded-sm border border-rule bg-paper/80 px-3 py-3 text-sm text-ink-soft file:mr-4 file:rounded-sm file:border file:border-rule file:bg-paper-deep/60 file:px-3 file:py-2 file:font-mono file:text-[0.62rem] file:font-semibold file:uppercase file:tracking-[0.12em] file:text-ink hover:file:border-ink-soft/60"
              />
            </div>

            <div className="border border-rule/80 bg-paper-deep/20 p-4">
              <p className="ledger-kicker">Selected file</p>
              {file ? (
                <dl className="mt-3 grid gap-3 font-mono text-[0.62rem] uppercase tracking-[0.1em] text-ink-soft sm:grid-cols-2">
                  <div className="min-w-0 sm:col-span-2">
                    <dt>Filename</dt>
                    <dd className="mt-1 break-all text-sm normal-case tracking-normal text-ink">
                      {file.name}
                    </dd>
                  </div>
                  <div>
                    <dt>Declared MIME</dt>
                    <dd className="mt-1 break-all text-ink">{file.type || "Not reported"}</dd>
                  </div>
                  <div>
                    <dt>Declared size</dt>
                    <dd className="mt-1 text-ink">{file.size} bytes</dd>
                  </div>
                </dl>
              ) : (
                <p className="mt-2 text-sm leading-6 text-ink-soft">No file selected.</p>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-4 border-t border-rule/70 pt-5">
              <Button onClick={submit}>Upload + finalize</Button>
              <p className="max-w-sm text-xs leading-5 text-ink-soft">
                This action uses the existing create, byte-upload, and finalize sequence.
              </p>
            </div>

            {error ? <ApiErrorView error={error} /> : null}
          </div>
        </LedgerPanel>

        <aside className="space-y-6">
          <LedgerPanel>
            <PanelHeader
              eyebrow="02 / Provenance"
              title="Declared context"
              description="Request metadata sent with the existing upload session."
            />
            <dl className="space-y-4 p-5 sm:p-6">
              <div>
                <dt className="ledger-kicker">Source type</dt>
                <dd className="mt-1 font-mono text-[0.68rem] text-ink">uploaded</dd>
              </div>
              <div>
                <dt className="ledger-kicker">Access basis</dt>
                <dd className="mt-1 text-sm leading-6 text-ink">lawfully obtained upload</dd>
              </div>
              <div>
                <dt className="ledger-kicker">Idempotency key</dt>
                <dd className="mt-1 break-all font-mono text-[0.65rem] leading-6 text-ink-soft">
                  {idempotencyKey}
                </dd>
              </div>
              <p className="border-t border-rule/70 pt-4 text-xs leading-5 text-ink-soft">
                These values describe the upload request. They do not assert a review or verification
                outcome.
              </p>
            </dl>
          </LedgerPanel>

          <LedgerPanel>
            <PanelHeader eyebrow="03 / Session" title="Upload-session status" />
            <div className="p-5 sm:p-6">
              <p
                data-testid="upload-message"
                role="status"
                aria-live="polite"
                className="min-h-5 break-words font-mono text-[0.65rem] uppercase tracking-[0.14em] text-ink-soft"
              >
                {message}
              </p>

              {session ? (
                <div data-testid="upload-session-status" className="mt-4 border-t border-rule/70 pt-4">
                  <div className="flex flex-wrap items-center gap-2">
                    <Badge tone="success">Session accepted</Badge>
                    {session.duplicate_within_case ? (
                      <Badge tone="warning">Duplicate within case</Badge>
                    ) : null}
                  </div>
                  <dl className="mt-4 space-y-3 font-mono text-[0.62rem] uppercase tracking-[0.1em] text-ink-soft">
                    <div>
                      <dt>Source ID</dt>
                      <dd className="mt-1 break-all text-ink">{session.source_id}</dd>
                    </div>
                    {session.version_id ? (
                      <div>
                        <dt>Version ID</dt>
                        <dd className="mt-1 break-all text-ink">{session.version_id}</dd>
                      </div>
                    ) : null}
                    {session.job_id ? (
                      <div>
                        <dt>Processing job</dt>
                        <dd className="mt-1 break-all text-ink">{session.job_id}</dd>
                      </div>
                    ) : null}
                    {session.status ? (
                      <div>
                        <dt>Status</dt>
                        <dd className="mt-1 text-ink">{session.status}</dd>
                      </div>
                    ) : null}
                    {session.artifact_sha256 ? (
                      <div>
                        <dt>Artifact SHA-256</dt>
                        <dd className="mt-1 break-all text-ink">{session.artifact_sha256}</dd>
                      </div>
                    ) : null}
                  </dl>
                </div>
              ) : (
                <p className="mt-4 border-t border-rule/70 pt-4 text-sm leading-6 text-ink-soft">
                  No accepted session yet. The API result appears here after finalization.
                </p>
              )}
            </div>
          </LedgerPanel>
        </aside>
      </div>
    </div>
  );
}
