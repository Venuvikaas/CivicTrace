# ADR 001 — Modular monolith with async workers

**Implementation decision:** one repository, one relational source of truth, one
versioned API (`/api/v1`), shared domain contracts. Separate worker processes
import the same application packages for untrusted document stages/model jobs.

Alternatives: microservices (rejected: premature distribution, distributed
transactions over evidence state), serverless-only (rejected: local/private
deployment requirement). Reversal: extract a module behind its port interface
if measured load/isolation demands it.
