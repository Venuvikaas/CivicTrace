# ADR 034 — Measure verified computation, replay and scope outcomes

Date: 10 November 2026. Supplements ADR023/027/033 and EXECUTION evaluation policy.

The evaluation harness previously trusted legacy extracted_verified flags, counted
a nonempty digest as digest equality, reported a constant zero for cross-case
leakage, and expected an auto-OCR profile unsupported by the isolated processor.
Both older failure causes were reproduced in the pre-optimization checkpoint.

Computation evaluation now resolves each gold source handle to its actual persisted
target. It checks numeric/unit/currency equivalence against gold before using the
target's literal extracted representation, then obtains durable visual proof and
an exact scoped control decision through current public APIs. Gold rows are deep
copied and never rewritten. Complete state and exact JSON value types are required
for the output metric. Digests count as equal only after the replay endpoint returns
matching stored/recomputed/current digests with no code drift. Digest presence or
a match flag alone is insufficient. Missing proof and mismatches fail the metrics.

The cross-case metric is measured with a valid persisted target, a positive
same-target request and a request from a different principal's authorized foreign
case. A structured pre-model invalid_input failure with zero tokens is a valid
scope denial. An accepted foreign target counts as a failed negative probe; an
unavailable/incomplete observation is not fabricated as zero. The report includes
the executed check. No product authorization or model authority changes occur.

The CLI is an isolated in-memory, filesystem-only test/fake identity harness.
Configuration is restored on return. Its optional unsafe-synthetic-fixtures flag
pins the frozen corpus bytes, never enables an application fallback and is refused
for the locked test split. Processing failures stop evaluation before a successful
verdict. Requested OCR and effective OCR/isolation profiles are reported separately;
an auto request does not turn unsupported OCR into an implemented feature.

The dataset, labels, predefined thresholds and held-out release ledger policy are
unchanged. Unconfigured real semantic models remain explicitly unmeasured/skipped,
not fake model performance or a promotion. This repairs the deterministic dev
baseline; real model comparison, independent review and production acceptance
remain separate gates. See evaluation-integrity-verification.md.
