# Security policy

Report vulnerabilities privately to the maintainers (security contact to be
published at first release). Do not open public issues for sensitive findings.

Phase 0 controls: strict workspace/case isolation (RLS + app checks from Phase 1),
sandboxed parsing (Phase 3), no secrets in repo/images/logs, SOPS + age for
deployment config, pinned deps + SBOM + scans in `make security`.
