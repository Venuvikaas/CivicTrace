# ADR 014 — Amendment control and invalidation

**Implementation decision:** deterministic rules (`amendment-rules-v1`)
evaluate explicit structured facts extracted from regions/cells/metadata
(contract identifiers, line-item rows, milestones, effective dates with
extracted-vs-asserted provenance, amendment markers, readability). Rules
emit proposals with confidence (`exact`/`inferred`/`ambiguous`) or refuse
(`no_auto_proposal` for unrelated contracts and scan errors); reviewer
confirmation (capability `controlling_source_confirm`, mandatory reason,
exact basis citations, applicability scope) is the only thing that gives a
relationship effect. Conflict/ambiguity is a first-class relationship state,
not a failed proposal.

**Implementation decision:** controlling decisions are append-only rows per
(claim, input role) with candidate sets and rejected lists. A selection is
confirmed only when no overlapping confirmed relationship marks the selected
source superseded, no party relationship is ambiguous/conflicted, and no
competing later version touches the selection. Selections that are not party
to any relationship (e.g., an invoice version for invoiced quantity) are not
blocked by schedule amendments on the same line item. An empty selection
records explicit `ambiguous` (`no_controlling_source_confirmed`), which
Phase 8 treats as blocking complete computation.

**Implementation decision:** new source versions invalidate through
`invalidate_on_new_version` (called from ingestion finalization, same
transaction): confirmed decisions depending on the superseded version go
`stale`, dependency records mark affected decisions/links `invalidated`,
and link rows themselves are untouched. Impact preview unions
confirmed/stale decisions and dependency records by cause or dependent, so
reviewers see the full blast radius. Outdated-computation blocking is owned
by Phase 8, which consumes decision status plus dependency records.
