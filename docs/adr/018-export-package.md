# ADR 018 — Redacted reproducible export

**Implementation decision:** the package (`civictrace-evidence-package-v1`)
contains a canonical snapshot, accessible HTML report, PDF report
(WeasyPrint when installed, otherwise a deterministic minimal writer —
recorded in the manifest; HTML stays authoritative), embedded schema copy
and manifest. All packaged timestamps are normalized to a constant and ZIP
entries are fixed/sorted, so two builds from one snapshot are byte-identical
(proven by test). Originals never enter the package; only hashes travel.

**Implementation decision:** redaction is detector-proposes /
disclosure-reviewer-approves over derivative copies, with rescan proof at
build time and originals untouched. The detector skips date-shaped and
bare-quantity digit runs so schedule data is never flagged as phone
numbers. Open proposals on cited targets, stale approval freezes, failed
cited processing and out-of-case citations all fail the build explicitly.

**Implementation decision:** Ed25519 signatures cover the snapshot digest
with an operator-held key (env, never in repo/DB/images); registered public
keys pin key IDs. Without a key, packages are labeled unsigned development
artifacts and the verifier reports a warning, not an error. The offline
verifier checks ZIP safety/layout, file hashes, snapshot digest, schema,
signature, citation-target existence, source lineage, pure computation-digest
replay, correction linkage and redaction rescan — integrity only, with an
explicit no-truth-claim disclaimer. Export-machinery audit events are
excluded from the packaged excerpt to keep builds reproducible; they remain
in the full log.

**Implementation decision:** disputed/unresolved claims export only as
labeled profiles when the approval policy explicitly permits; corrected
claims export as standard with backward correction linkage that supersedes
(not rewrites) prior packages.
