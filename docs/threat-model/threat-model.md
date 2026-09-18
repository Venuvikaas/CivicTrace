# Threat model (skeleton — Phase 0; completed Phase 12 per EXECUTION.md §10)

Trust boundaries: browser→API (OIDC, case authz), API→object storage
(pre-signed short-TTL), artifact→sandbox (no net/secrets), retrieval/model
(authz-filtered candidates), export (approved snapshot + disclosure review).

Top risks carried forward: cross-case leak via cache/index/model context;
insecure object links; parser/archive bombs; prompt injection via document
bytes; unredacted hidden text/metadata in exports; audit tamper; supply
chain. Each gets abuse case + control + test in its phase (§10.2).
