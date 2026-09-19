# ADR 015 — Deterministic reconciliation

**Implementation decision:** reconciliation is pure `Decimal`/date
arithmetic in `civictrace/domain/reconcile.py` (no DB, no network, no
models). Binary floats are rejected at the boundary (decimal strings only);
money carries explicit ISO 4217 currency with no implicit conversion;
quantities carry reviewed units; dates are `YYYY-MM-DD` with explicit
calendar (`calendar-day-v1`, `business-day-v1` Mon–Fri) and
inclusive/exclusive flags. Delta scale preserves max input scale (precision
tracking, e.g. mm inputs yield three-place deltas).

**Implementation decision:** conversions resolve invoiced into permitted
units through the reviewed unit registry (fixture authority recorded per
conversion); gaps need a human-supplied rule carrying authority and
reviewer, otherwise `unsupported_conversion`. Registry entries always win
over ad-hoc rules. Tolerance is absolute and/or relative with recorded
precedence; either leg satisfies.

**Implementation decision:** runs are immutable rows with canonical
input/output JSON, recipe + code versions and SHA-256 digests; reruns and
input verifications create new rows linked by `supersedes_id`. Complete
state requires confirmed, non-stale controlling decisions for every
controlled input role, verified required inputs, non-superseded citations
and no invalidated dependencies — anything else is provisional with
explicit reasons, and citations of duplicate/superseded sources warn.
New source versions invalidate citing computations through the Phase 7
hook. AI input-mapping proposals (Phase 9) enter only via the same verify
path with reviewer acceptance.
