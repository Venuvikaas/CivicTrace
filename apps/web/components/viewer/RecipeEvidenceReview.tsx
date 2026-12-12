"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ApiError, apiFetch } from "../../lib/api";
import { ApiErrorView } from "../../lib/api-state";
import { Button, FIELD_CONTROL_CLASS, Field } from "../ui/ledger";

interface Quote {
  handle: string;
  text: string;
  page: number;
  box: [number, number, number, number];
}

interface RecipeResponse {
  fields: { status: "found" | "not_found" | "assisted"; citations?: Quote[] }[];
  assisted: { page: number; ocr: Quote[] }[];
  unavailable_selections: number[];
}

export function RecipeEvidenceReview({
  ws, caseId, versionId,
}: {
  ws: string;
  caseId: string;
  versionId: string;
}) {
  const prefix = useId();
  const [form, setForm] = useState("bid_tabulation");
  const [page, setPage] = useState("1");
  const [kind, setKind] = useState("amount");
  const [label, setLabel] = useState("");
  const [context, setContext] = useState("");
  const [result, setResult] = useState<RecipeResponse | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(false);
  const request = useRef<AbortController | null>(null);

  useEffect(() => () => request.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const controller = new AbortController();
    request.current?.abort();
    request.current = controller;
    setLoading(true);
    setError(null);
    setResult(null);
    const query = new URLSearchParams({ workspace_id: ws, case_id: caseId });
    try {
      const response = await apiFetch<RecipeResponse>(`/sources/versions/${versionId}/recipe-evidence?${query}`, {
        method: "POST",
        signal: controller.signal,
        body: {
          form,
          selections: [{ page: Number(page) }],
          fields: [{
            id: "field",
            kind,
            selection: 0,
            printed_label: label.trim(),
            context_labels: context.split("\n").map((part) => part.trim()).filter(Boolean),
          }],
        },
      });
      if (!controller.signal.aborted) setResult(response);
    } catch (cause) {
      if (!controller.signal.aborted) setError(cause as ApiError);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  const field = result?.fields[0];
  return (
    <details className="mt-5 border-t border-rule pt-4">
      <summary className="cursor-pointer font-semibold">Find reconciliation evidence</summary>
      <form className="mt-4 grid gap-3" onSubmit={submit}>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Document form" htmlFor={prefix + "-form"}>
            <select id={prefix + "-form"} className={FIELD_CONTROL_CLASS} value={form} onChange={(event) => setForm(event.target.value)}>
              <option value="bid_tabulation">Bid tabulation</option>
              <option value="pay_application">Pay application</option>
              <option value="change_order">Change order</option>
            </select>
          </Field>
          <Field label="Page" htmlFor={prefix + "-page"}>
            <input id={prefix + "-page"} className={FIELD_CONTROL_CLASS} type="number" min="1" max="100" required value={page} onChange={(event) => setPage(event.target.value)} />
          </Field>
          <Field label="Field type" htmlFor={prefix + "-kind"}>
            <select id={prefix + "-kind"} className={FIELD_CONTROL_CLASS} value={kind} onChange={(event) => setKind(event.target.value)}>
              <option value="amount">Amount</option>
              <option value="quantity">Quantity</option>
              <option value="unit">Unit</option>
              <option value="identifier">Identifier</option>
              <option value="date">Date</option>
            </select>
          </Field>
        </div>
        <Field label="Printed field or column label" htmlFor={prefix + "-label"}>
          <input id={prefix + "-label"} className={FIELD_CONTROL_CLASS} maxLength={200} required value={label} onChange={(event) => setLabel(event.target.value)} />
        </Field>
        <Field label="Printed row and group labels, one per line" htmlFor={prefix + "-context"}>
          <textarea id={prefix + "-context"} className={FIELD_CONTROL_CLASS} rows={2} value={context} onChange={(event) => setContext(event.target.value)} />
        </Field>
        <div><Button type="submit" disabled={loading || !label.trim()}>{loading ? "Finding evidence…" : "Find evidence"}</Button></div>
      </form>
      {error ? <ApiErrorView error={error} /> : null}
      {result && field ? (
        <section className="mt-4 border-t border-rule pt-3" aria-live="polite">
          {field.status === "found" ? (
            <>
              <p className="text-sm">These excerpts come from the original extraction. Compare them with the source before verifying the field.</p>
              <ul className="mt-2 space-y-2">
                {field.citations?.map((quote) => (
                  <li key={quote.handle}>
                    <blockquote className="whitespace-pre-wrap border-l-2 border-rule pl-2">{quote.text}</blockquote>
                    <span className="text-xs text-ink-soft">Page {quote.page} · {quote.box.map((point) => point.toFixed(1)).join(", ")}</span>
                  </li>
                ))}
              </ul>
            </>
          ) : field.status === "assisted" ? (
            <>
              <p className="text-sm">Compare this OCR with the original page in the viewer.</p>
              {result.assisted.flatMap((scan) => scan.ocr).map((quote) => (
                <p key={quote.handle} className="whitespace-pre-wrap text-sm">{quote.text}</p>
              ))}
            </>
          ) : (
            <p className="text-sm">{result.unavailable_selections.length ? "Prepared evidence is unavailable for this page." : "Not found, check the source."}</p>
          )}
        </section>
      ) : null}
    </details>
  );
}
