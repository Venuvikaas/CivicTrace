# ADR 011 — Claims, coverage ledger, manual citations

**Implementation decision:** claims are append-only version chains
(`Claim` + immutable `ClaimVersion`, optimistic concurrency via `version_no`
with 409 on stale edits). Template adaptation creates a new version with a
mandatory reason and adds missing requirements without deleting history.
Coverage entries carry state + search scope + request linkage with full
history; `not_present_in_corpus` requires a recorded search scope and is
never rendered as nonexistence.

**Implementation decision:** evidence links are manual in Phase 4 (propose
with `source_write`, confirm with `review`, reject with `source_write`).
Each link cites an exact in-case `SourceVersion` plus exactly one
region / table cell / image region / metadata field; cross-version targets
are rejected. Confirming low-confidence extraction requires an explicit
`visual_verified` flag. AI-proposed links arrive in Phase 9 behind the same
confirm gate.

**Implementation decision:** `ready_for_challenge` is unreachable in Phase 4
by construction — `readiness_gates()` always reports the Phase 10 gate —
so no claim can present a challenge-ready snapshot before review workflow
exists. The demo jurisdiction pack is a YAML fixture (explicitly non-legal,
`dev-unsigned` signature recorded at activation) loading four deterministic
templates.

Alternative: reuse correction-annotation machinery for claim edits
(rejected: claim wording needs first-class version identity for challenge
snapshots in Phase 10).
