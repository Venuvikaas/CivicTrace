# ADR 030 — one outer transaction for composed guarded commands

Extends ADR 028/029. Track active synchronous command depth and aborted state in
the SQLAlchemy session. Existing explicit command commit sites call a common
helper: nested commands flush; the outer command commits. Existing scope locks,
freshness checks, capability rechecks and audit/outbox writes stay inside that
transaction. An exception aborts the composition, including when caught by a
parent; a new explicitly authorized command may subsequently reuse the session.

This repairs AI acceptance creating authoritative records before its disposition
and audit could succeed. It also applies to the other established guarded command
boundaries. Preserve intentional processing prepare/execute/import transactions;
do not hold a workspace lock while executing native parsers. Raw Session commits,
external storage and unguarded long-running legacy helpers are outside this
composition contract. No implicit retry or savepoint-based partial success.

See [executed verification](../nested-command-verification.md). Synthetic workflow
fixtures now use durable reviewed proof through public commands; application
approval and denial rules remain authoritative. Independent review and production
acceptance are separate gates.
