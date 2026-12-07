"use client";

import { useEffect, useState } from "react";
import {
  EvidenceValueVerification,
  type BoundQuantitySpan,
  type VerificationTarget,
} from "../../../../components/EvidenceValueVerification";
import {
  Badge, Button, ButtonLink, FIELD_CONTROL_CLASS, Field, LedgerPanel, PageHeader,
} from "../../../../components/ui/ledger";
import { DocumentViewer } from "../../../../components/viewer/DocumentViewer";
import { ApiError, apiFetch } from "../../../../lib/api";
import { ApiErrorView, LoadingState } from "../../../../lib/api-state";
import { useCase } from "../../../../lib/workspace-context";

type Role = "permitted" | "invoiced";

const ROLE_LABEL = { permitted: "Schedule or permit", invoiced: "Invoice" };

type Source = {
  id: string;
  source_id: string;
  filename: string;
  version_no: number;
  processing_status: string;
};

type Reading = VerificationTarget & {
  filename: string;
  page_index: number;
  text: string;
  value: string;
  span: BoundQuantitySpan | null;
  correction_id: string;
  low_confidence: boolean;
};

type Candidate = Record<Role, Reading> & {
  id: string;
  item_ref: string;
  unit: string;
  delta: string;
};

type Preview = { items: Candidate[]; limited: boolean; can_save_draft: boolean };

export default function QuantityComparisonPage() {
  const { workspaceId, caseId } = useCase();
  return <QuantityComparison key={workspaceId + ":" + caseId} workspaceId={workspaceId} caseId={caseId} />;
}

function QuantityComparison({ workspaceId, caseId }: { workspaceId: string; caseId: string }) {
  const path = "/cases/" + encodeURIComponent(caseId) + "/quantity-comparisons";
  const query = new URLSearchParams({ workspace_id: workspaceId });
  const [sources, setSources] = useState<Source[] | null>(null);
  const [sourcesLimited, setSourcesLimited] = useState(false);
  const [permitted, setPermitted] = useState("");
  const [invoiced, setInvoiced] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const [message, setMessage] = useState("");
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const selection = { permitted_version_id: permitted, invoiced_version_id: invoiced };
  const distinct = sources?.find((source) => source.id === permitted)?.source_id !==
    sources?.find((source) => source.id === invoiced)?.source_id;

  useEffect(() => {
    const controller = new AbortController();
    const suffix = new URLSearchParams({ workspace_id: workspaceId });
    apiFetch<{ items: Source[]; limited: boolean }>(path + "/sources?" + suffix, { signal: controller.signal })
      .then((body) => {
        if (controller.signal.aborted) return;
        setSources(body.items);
        setSourcesLimited(body.limited);
      })
      .catch((err: ApiError) => { if (!controller.signal.aborted) setError(err); });
    return () => controller.abort();
  }, [path, workspaceId]);

  function change(role: Role, value: string) {
    if (role === "permitted") setPermitted(value);
    else setInvoiced(value);
    setPreview(null);
    setError(null);
    setMessage("");
  }

  async function loadPreview() {
    const result = await apiFetch<Preview>(path + "/preview?" + query, { method: "POST", body: selection });
    setPreview(result);
  }

  async function perform(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError(null);
    setMessage("");
    try {
      await action();
    } catch (err) {
      setError(err as ApiError);
    } finally {
      setBusy(false);
    }
  }

  function save(candidateId: string) {
    return perform(async () => {
      const result = await apiFetch<{ claim_id: string }>(path + "/draft?" + query, {
        method: "POST", body: { ...selection, candidate_id: candidateId },
      });
      setDrafts((current) => ({ ...current, [candidateId]: result.claim_id }));
      setMessage("Draft saved with both evidence links.");
    });
  }

  function correct(candidateId: string, role: Role, value: string, reason: string) {
    return perform(async () => {
      await apiFetch(path + "/correction?" + query, {
        method: "POST", body: { ...selection, candidate_id: candidateId, role, value, reason },
      });
      setPreview(null);
      setMessage("Correction recorded.");
      await loadPreview();
    });
  }

  return <div className="space-y-6">
    <PageHeader title="Compare quantities" description="Find potential differences between a processed schedule or permit and an invoice." />
    <LedgerPanel className="space-y-4 p-5">
      {!sources && !error ? <LoadingState message="Loading processed PDFs…" /> : null}
      {sources && new Set(sources.map((source) => source.source_id)).size < 2
        ? <p className="text-sm text-ink-soft">Upload and process two distinct PDFs to compare them.</p> : null}
      {sources?.length ? <div className="grid gap-4 sm:grid-cols-2">
        {(["permitted", "invoiced"] as const).map((role) => (
          <Field key={role} label={ROLE_LABEL[role]} htmlFor={"comparison-" + role}>
            <select id={"comparison-" + role} className={FIELD_CONTROL_CLASS}
              value={role === "permitted" ? permitted : invoiced} disabled={busy}
              onChange={(event) => change(role, event.target.value)}>
              <option value="">Choose a processed PDF</option>
              {sources.map((source) => <option key={source.id} value={source.id}>
                {source.filename || source.id} · v{source.version_no}{source.processing_status === "partial" ? " · partial extraction" : ""}
              </option>)}
            </select>
          </Field>
        ))}
      </div> : null}
      <div className="flex flex-wrap gap-2">
        {sources?.length ? <Button onClick={() => void perform(loadPreview)}
          disabled={busy || !permitted || !invoiced || !distinct}>
          Compare quantities
        </Button> : null}
        <ButtonLink href={"/cases/" + caseId + "/upload"} variant="quiet">Upload a source</ButtonLink>
      </div>
      {sourcesLimited ? <p className="text-sm text-ink-soft">Showing the 200 most recent processed PDF versions.</p> : null}
    </LedgerPanel>
    {busy ? <p role="status" className="text-sm text-ink-soft">Working…</p> : null}
    {message ? <p role="status" className="text-sm text-ink-soft">{message}</p> : null}
    {error ? <ApiErrorView error={error} /> : null}
    {preview && preview.items.length === 0 ? <LedgerPanel className="p-5">
      <p className="text-sm text-ink-soft">No unambiguous quantity differences found in the extracted text. Check the originals for values that extraction missed.</p>
    </LedgerPanel> : null}
    {preview?.limited ? <p className="text-sm text-ink-soft">Showing the first 20 matching differences.</p> : null}
    {preview?.items.map((candidate) => <LedgerPanel key={candidate.id} className="space-y-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h2 className="font-display text-xl">{candidate.item_ref || "Labeled quantities"}</h2>
          <p className="text-sm text-ink-soft">Invoice minus schedule {candidate.delta} {candidate.unit}</p>
        </div>
        <Badge tone="warning">Candidate · review required</Badge>
      </div>
      <div className="grid gap-4 lg:grid-cols-2">
        {(["permitted", "invoiced"] as const).map((role) => <EvidenceReading
          key={role} reading={candidate[role]} role={role} workspaceId={workspaceId} caseId={caseId} busy={busy}
          onCorrect={(value, reason) => correct(candidate.id, role, value, reason)} />)}
      </div>
      {drafts[candidate.id] ? <ButtonLink href={"/cases/" + caseId + "/claims/" + drafts[candidate.id]}>Open draft claim</ButtonLink>
        : preview.can_save_draft ? <Button variant="secondary" disabled={busy} onClick={() => void save(candidate.id)}>
          Save as draft claim
        </Button> : <p className="text-sm text-ink-soft">To save a draft, ask your workspace administrator to configure the quantity-variance claim template.</p>}
    </LedgerPanel>)}
  </div>;
}

function EvidenceReading({ reading, role, workspaceId, caseId, busy, onCorrect }: {
  reading: Reading;
  role: Role;
  workspaceId: string;
  caseId: string;
  busy: boolean;
  onCorrect: (value: string, reason: string) => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [correcting, setCorrecting] = useState(false);
  const [replacement, setReplacement] = useState("");
  const [reason, setReason] = useState("");
  const [verified, setVerified] = useState(false);
  const id = role + "-" + reading.target_id;
  const label = ROLE_LABEL[role];
  const characters = Array.from(reading.text);

  return <section className="min-w-0 space-y-3 border border-rule p-4" aria-label={label + " evidence"}>
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <h3 className="font-semibold">{label}</h3>
        <p className="break-words text-sm text-ink-soft">{reading.filename} · page {reading.page_index + 1}</p>
      </div>
      <p className="font-mono text-lg">{reading.value}</p>
    </div>
    <blockquote className="break-words border-l-2 border-rule pl-3 text-sm">
      {reading.span ? <>
        {characters.slice(0, reading.span.start).join("")}
        <mark className="bg-amber-100 text-ink">{reading.value}</mark>
        {characters.slice(reading.span.end).join("")}
      </> : reading.text}
    </blockquote>
    {reading.correction_id ? <Badge tone="neutral">Accepted quantity correction</Badge> : null}
    {verified ? <Badge tone="success">Current verification selected</Badge> : null}
    <Button variant="secondary" onClick={() => setOpen(!open)} aria-expanded={open}>
      {open ? "Hide source review" : "Open source and review"}
    </Button>
    {open ? <div className="space-y-4">
      <DocumentViewer versionId={reading.source_version_id} workspaceId={workspaceId}
        initialPageIndex={reading.page_index} highlightRegionId={reading.target_id} />
      <EvidenceValueVerification workspaceId={workspaceId} caseId={caseId}
        target={reading} initialValue={reading.value} initialSpan={reading.span ?? undefined}
        initialCorrectionId={reading.correction_id} lowConfidence={reading.low_confidence}
        label={id} disabled={busy} onSelect={(record) => setVerified(Boolean(
          record?.current && record.confirmed_value === reading.value &&
          (record.correction_annotation_id ?? "") === reading.correction_id &&
          record.text_span?.start === reading.span?.start && record.text_span?.end === reading.span?.end
        ))} />
      <Button variant="quiet" onClick={() => setCorrecting(!correcting)} aria-expanded={correcting}>
        Correct extracted quantity
      </Button>
      {correcting ? <form className="space-y-3 border-t border-rule pt-3" onSubmit={(event) => {
        event.preventDefault();
        void onCorrect(replacement, reason);
      }}>
        <Field label="Quantity and unit from the original" htmlFor={id + "-replacement"}>
          <input id={id + "-replacement"} required maxLength={48} value={replacement}
            onChange={(event) => setReplacement(event.target.value)} className={FIELD_CONTROL_CLASS} />
        </Field>
        <Field label="Why the extraction needs correction" htmlFor={id + "-reason"}>
          <input id={id + "-reason"} required maxLength={2000} value={reason}
            onChange={(event) => setReason(event.target.value)} className={FIELD_CONTROL_CLASS} />
        </Field>
        <Button type="submit" variant="secondary" disabled={busy || !replacement.trim() || !reason.trim()}>
          Record reviewed correction
        </Button>
      </form> : null}
    </div> : null}
  </section>;
}
