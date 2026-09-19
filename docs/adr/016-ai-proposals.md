# ADR 016 — AI proposal layer and visual gate

**Implementation decision:** twelve operations behind one registry with
per-operation contracts (schemas, prompt version, allowlist, modalities,
evidence budget, egress, timeout/retry, fallback, eval task, acceptance).
The deterministic fake provider is pure functions over sanitized,
handle-keyed evidence: it never follows embedded instructions, never emits
forbidden wording (word-boundary match), and abstains when evidence is
insufficient. Evidence text is quoted untrusted input; citation handles are
opaque per-proposal nonces validated against authorized inputs.

**Implementation decision:** proposing writes exactly one `AIProposal` row.
Validation fails closed (schema, unknown citations, unsupported claims,
sentence-level citation coverage for summaries, prohibited observable
conclusions, length, forbidden wording). Verbatim OCR transcriptions are
exempt from the wording scan — they quote the source — but acceptance still
needs review. Acceptance runs the normal domain command (proposed links,
draft claims, records requests, comments, proposed relationships,
reviewer-gated summaries/annotations); advisory operations terminate at
reviewer disposition. AI never confirms links, claims, control or review
state.

**Implementation decision:** visual retrieval stays closed until an
operator opens the benchmark gate after a passing duplicate/false-positive
probe; activation without a report is rejected. Observable attributes are
literal descriptors with uncertainty; quantity/location/time/completion
assertions are rejected unless supplied metadata states them. The committed
report (`evals/reports/ai_proposals_v1.json`) records all-operations
contracts, the ten-check evaluation and the visual benchmark.
