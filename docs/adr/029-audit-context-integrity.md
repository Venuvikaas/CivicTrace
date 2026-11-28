# ADR 029 — versioned audit context and database-issued append positions

Extends ADR 026/028. New audit rows bind event identity, case, reason, request and
trace metadata through a reserved v2 object inside the existing hashed payload.
The historical hash algorithm and v1 rows remain unchanged. Verification reports
legacy coverage explicitly; callers can require full context coverage.

Use graph linkage to identify the head. Serialize append under the existing
workspace lock and advance timestamps beyond the greatest persisted instant.
PostgreSQL issues a single-use append position in the existing private scope grant,
bound to backend, transaction and workspace. The audit trigger consumes it and
checks exact metadata, head and timestamp. Runtime cannot invent future positions
or reuse an aborted grant. SQLite follows the same application contract without
claiming PostgreSQL's SQL-level protection.

Introduce only forward migration 0016. Preflight rejects corrupt/forked history
without repair or ledger advancement. Preserve frozen 0015 and valid history;
recognize only its LF/CRLF representations. Contract 16 is required at runtime.
Privileged owners remain inside the database trust boundary; hash chains alone
cannot authenticate a wholesale privileged rewrite. No historical attestation,
human approval or role expansion is implied.

See [executed verification](../audit-context-verification.md). Remaining nested
command atomicity, independent review and production acceptance stay explicit.
