# ADR 023 — P1 evidence and exact-review integrity

**Implementation contract.** AI output and caller flags are never evidence
verification. New append-only `evidence_value_verifications` bind the authenticated
review-capable actor, time/reason, original and confirmed value, immutable source
hash, exact region/cell and processing run to a canonical target fingerprint.
Values must equal extraction, or an accepted correction on that exact region.
Low confidence requires explicit visual confirmation. Unsupported targets and
missing/legacy verification remain provisional. No migration invents records.

`integrity_bindings` adds versioned, server-owned bindings for controls,
computations, evidence confirmations, challenge snapshots and review decisions.
It is not an API accepting arbitrary payloads. Existing tables/immutable history
are retained; migration 0013 only adds the two sidecars. Old databases remain
readable; missing sidecars block trust-establishing commands, not source browsing.
Never apply the migration to Riverside without explicit authorization.

Controls require a current, scoped claim version, exact selected target, and
explicit applicability dimensions. Quantity line-item identity must match the
claim assertion. Partial amendments only affect matching declared scope; unknown
or conflicting applicability fails closed. A controlled input must match the
decision's source, target, processing fingerprint, role, claim version and scope.
Legacy decisions without a binding cannot authorize complete computations.

`review-material-v1` hashes canonical material: current claim wording/assertion/
scope/template, requirements/coverage/policy, all relevant evidence states and
target provenance, controls, value verifications used by current computations,
canonical computation inputs/outputs/rules, accepted corrections, alternatives,
disputes, case/corpus changes and disclosure/redaction state. Review decisions,
audit events and workflow labels are excluded from the material itself to avoid
self-invalidating approval cycles. Their bindings name the material digest.
Unscoped new corpus evidence is conservatively material; unrelated claims and
uncited correction targets are excluded where dependencies are established.

Preparation gates are distinct from approval eligibility. Approval requires the
configured number of distinct, currently eligible, unconflicted principals with
qualifying decisions for the same material. Current-version authors/editors
cannot independently challenge it. Decisions remain immutable when superseded;
material changes revoke applicability and require renewed review. Dispute closure
is not a challenge. Export request/approval/build consume the same current review
eligibility; disclosure approval cannot substitute for investigation review.

Modified commands authorize scope before mutation, serialize through a
transactional workspace/claim guard, and commit records, binding, audit and state
once. Failures roll back; duplicate/conflicting decisions return explicit conflict.
No authorization is inferred from a submitted reviewer name. Snapshot helpers and
policy queries never commit. Migrations/concurrency tests use disposable databases.

This decision excludes RLS/OIDC/worker redesign, comprehensive redaction, signing
verification and infrastructure deployment. Those audit limitations remain.
