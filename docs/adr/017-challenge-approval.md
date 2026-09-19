# ADR 017 — Challenge, approval, corrections

**Implementation decision:** claims run the full lifecycle
(draft → evidence_gathering → ready_for_challenge → reviewed →
disputed/unresolved/approved_for_export, with corrected/retracted as
append-only overlays). Generic transitions own only the non-consequential
edges (draft → gathering, gathering → challenge with full gates,
correction/unresolved resumption); every consequential edge runs through a
review command with capability, reason and audit. Challenge snapshots freeze
claim version, evidence set, coverage, corpus snapshot and computation
digests; any material change (version edits, link/coverage/computation
mutations, new source versions) supersedes active snapshots eagerly and is
re-checked lazily at decision time — review invalidates back to evidence
gathering, never silently updates.

**Implementation decision:** separation of duties is server-side: authors
cannot challenge or export-approve their own claims, conflicted reviewers
cannot decide, and export approval needs the separate `export_approve`
capability held by neither author nor challenger. Wording approval gates
challenge and export decisions; the policy blocks accusation and
unsupported-certainty wording without rewriting. Disputed claims can never
be approved as findings. Corrections append versions with backward links;
retractions are terminal history markers.

**Implementation decision:** readiness is one validator (basic coverage
plus contradictory review, template-declared control, computation
completeness/duplicates, decided alternatives, citation-support
disposition, open disputes, wording) consumed by transitions, challenge
approval and export approval alike.
