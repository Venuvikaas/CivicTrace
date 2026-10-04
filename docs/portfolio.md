# CivicTrace — Portfolio

## One-line pitch

A trust-oriented evidence workbench where AI stays advisory and deterministic software plus human authorization stay authoritative — validated end to end in hosted CI.

## 100-word description

CivicTrace is a claim-centric workbench for investigating public contracts: sources ingest as immutable originals, evidence extracts into citable regions and table cells, claims link to exact document locations, deterministic rules check amendment precedence and arithmetic, reviewers challenge and approve through a recorded workflow, and exports are signed packages verifiable offline. AI may propose; it can never confirm, approve, or compute. The stack is FastAPI + Next.js + Postgres (RLS) + Redis workers, with a locked-dataset evaluation harness, and the release is fully green in hosted CI: 344 tests, clean lint/typecheck/security scans, live browser E2E, container deploy probes, and nightly drills.

## 250-word description

CivicTrace helps small public-interest teams answer a hard question — "what does the evidence actually support?" — for post-award contract oversight. Documents (contracts, amendments, invoices, measurements, photos) ingest once as immutable, hashed originals; a layered extraction pipeline (real parsers with deterministic heuristic fallback) produces citable regions, table cells, and image regions; claims link to those targets with explicit roles; deterministic domain code (never an LLM) evaluates amendment control, reconciliation math, retrieval fusion, and review state transitions; human reviewers challenge, dispute, and approve; redactions are approval-gated; and exports are Ed25519-signed packages anyone can verify offline with `scripts/verify_package.py`.

The architecture's defining choice is the AI boundary: model output enters only as proposals through validated commands, while authorization (workspace/case capabilities, roles, Postgres RLS, Keycloak OIDC), audit (hash-chained), and computation stay deterministic and tested — including adversarial security tests with real cross-case fixtures. Quality is enforced the same way: a canonical evaluation harness with hash-pinned datasets, quality gates, a one-run-per-release locked-split ledger, and per-report extraction provenance. Retrieval itself is deterministic by construction — equal-score candidates resolve by stable corpus order, a property proven by a regression test after a Python-version UUID-ordering flake was found and fixed. The release commit is green across the entire hosted matrix (344 tests, ruff, mypy, Semgrep 0 findings, secret-scan clean, SBOM, live browser E2E, container deploy probes, nightly load/chaos/backup drills), and every known limitation — RLS policy semantics, migration wiring, model inference, the intentionally unexecuted locked split — stays explicitly documented rather than claimed away.

## 5 technical talking points

1. **Advisory-only AI with teeth** — not a slogan: there is literally no code path from model output to authoritative state, plus fail-closed `model_unavailable` behavior and a fully working no-AI manual path.
2. **Deterministic retrieval** — equal-score ties resolve by stable corpus order (found and fixed a Python 3.12-vs-3.14 UUID-ordering flake with a mutation-proven regression test).
3. **Evidence provenance by construction** — immutable originals, versioned sources, region/cell citations with confirmer identity, hash-chained audit, signed offline-verifiable exports.
4. **Evaluation honesty** — locked datasets, one-run-per-release ledger, per-report extraction profile, deterministic OCR profile for gates; docs state what results do *not* prove.
5. **Defense in depth, verified** — capability authz + Postgres RLS + OIDC, non-root read-only containers, SHA-pinned CI actions, checksum-verified installers, secret scanning that was proven to actually execute.

## 5 interview questions (with answers)

**Q1: How do you prevent the LLM from corrupting authoritative state?**
There is no code path from model output to durable state. Adapters return proposals into validated application commands; confirmations, approvals, redactions, exports, and all arithmetic run in pure domain functions behind capability checks. Tests assert the negative (e.g., unauthorized transitions rejected, model outage degrades to manual flow).

**Q2: Tell me about a flaky test you fixed properly.**
An eval gate passed locally, failed in CI. I first hypothesized OCR differences and disproved it with marker-file experiments, then found the real cause: ranking tie-breaks on UUIDs that are time-ordered on Python 3.14 but random on CI's 3.12 — top-5 membership was nondeterministic. Fixed with stable score-only ordering plus a regression test verified to fail on old keys and pass on new, then confirmed with repeated runs simulating 3.12 ID behavior.

**Q3: How do you know your security scanners actually run?**
I don't trust step existence: I read the logs, found gitleaks was silently never installed (404'd installer URL piped to an empty shell that exited 0), and fixed it with a pinned release tarball plus checksum verification. Semgrep went 27→0 with real fixes (non-root users, pinned actions), each verified by re-running the pinned scanner version locally.

**Q4: How does the system stay correct when parsers fail?**
Layered extraction: real PyMuPDF results when present, deterministic heuristic fallback otherwise — with tests proving byte-identical output across environments. Failures degrade explicitly (`partial` states, `ocr_engine_error` diagnostics, low-confidence markers), never silently.

**Q5: What doesn't this system prove, and why leave it that way?**
The RLS job proves execution against Postgres, not full policy semantics; migration upgrades aren't wired; model inference is unvalidated by design; the locked test split is intentionally never run casually. Each is documented as deferred with its reason — claiming them without evidence would be the actual integrity violation for a trust-oriented system.
