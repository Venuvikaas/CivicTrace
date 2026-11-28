# ADR 024 — Secure disclosure and exhaustive package authentication

Implementation contract, extending ADR 023 and superseding ADR 018's weak
signature, partial-redaction and title-only fallback policies. GPT-6.1 Sol is
explicitly authorized for design/build/self-review; this is not independent-model
security certification.

## Disclosure inventory

`civictrace-evidence-package-v2` uses `disclosure-inventory-v2` and a strict,
versioned schema shared by builder and verifier. Only the explicit projection is
included: bounded case scope, source/version acquisition metadata and original
hashes, current claim wording, requirements/coverage, exact citation targets,
current computation heads, control decisions, alternatives, review decisions and
reasons, disputes, corrections/retractions, limitations and provenance. Each JSON
leaf is inventoried deterministically with a stable field handle and fingerprint.

Narrative fields are redactable whole fields. Identity/hash/enum fields and
arithmetic inputs/outputs/rules are operational: if protected information occurs
there, disclosure blocks rather than silently corrupting references, hashes or
arithmetic. Untyped assertion blobs, internal audit before/after payloads, raw OCR
engine output, internal storage paths, original documents, images, attachments,
redaction literals and private keys are excluded. ZIP names are fixed ASCII,
never user filenames. New fields must enter the explicit projection/schema.

Approved redactions bind a real scoped target/current extraction or inventoried
field, its content/provenance fingerprint, authenticated disclosure reviewer and
decision. Approved protected values are enforced throughout all included
narrative representations; entire matching fields become `[REDACTED]` with an
explicit transformation summary. Values are compared using bounded Unicode NFKC,
case folding, HTML entity, percent, supported JSON-string escapes and one textual
base64 layer. Excessive nested encoding fails closed. No blanket
substring replacement of serialized packages is allowed. Unapproved sensitive
findings, pending decisions, stale/unbound decisions and protected operational
content fail closed. Internal protected values and decision rationale are retained
only in scoped database/audit records, never the public transformation ledger.

## Approval and persistence

An additive append-only `disclosure_bindings` sidecar stores redaction proofs,
approved internal/public snapshots and terminal retraction/supersession
dispositions. Withdrawal cannot be undone by resetting a legacy status label.
Revision 0014 also adds identity/revocation guards to `export_keys`: identities
cannot change, deletes/REPLACE/duplicates are blocked and inactive keys cannot
become active. No legacy columns, data or digests are backfilled or promoted.
The explicit runner is check-only by default; Riverside is not migrated. Missing
schema blocks disclosure, not source/manual browsing.

Use ADR 023 scope locks/current material/review eligibility without weakening
quorum, independence or dispute gates. Package approval freezes the exact content
projection, transformed public snapshot, protected-value policy and applicable
redaction proof IDs. Build and download recheck current review, approver grant,
redaction applicability and current disclosure projection. They use the immutable
approved snapshot; later content is never silently incorporated. Old packages
without a v2 freeze remain historical and cannot be newly disclosed.

## Rendering and artifact inspection

All text is escaped into fixed passive HTML structure; user text is never markup
or a resource URL. Rendering accepts only that structure and denies resource
attributes, active tags and network/local-file fetches. A bounded child process
creates the complete multipage native-text report using installed PyMuPDF;
optional WeasyPrint is not an implicit alternate/fallback path. Unsupported
glyphs, oversized input/output, timeout, unavailable renderer or failure block the
package instead of producing a title-only substitute. Renderer output is checked
against the exact wrapped line plan, metadata, links, attachments and protected
content. Bounded decoded streams must follow the generated text grammar; comments,
orphan streams, unknown operators and unused payloads are rejected. Canonical
reconstruction checks otherwise hidden object and framing channels.

Process lifetime, page/text/byte limits are portable; POSIX resource limits are
additional defense where available. Windows lacks the same OS-level memory and
network sandbox guarantee; strong container/kernel isolation remains a stated
deployment limitation. No untrusted uploaded binary is rendered or embedded.

## Cryptographic envelope

Exactly six ZIP entries: `manifest.json`, `signature.json`, `snapshot.json`,
`report.html`, `report.pdf`, `schemas/disclosure-v2.json`. The four content members
have exact path/media/length/SHA-256 entries in the manifest. The manifest names
the fixed two-file authentication envelope; neither a manifest nor its signature
can hash itself. The detached signature authenticates every content digest plus
schema/inventory/policy versions, snapshot/material/review identity, renderer and
signer/key identity. Envelope bytes are canonical and their schemas are strict.

Ed25519 signs ASCII `CivicTrace:disclosure-manifest:v2`, one NUL byte, then the
canonical manifest bytes.
Canonical JSON is UTF-8, sorted ASCII keys, compact separators, no duplicate keys,
NaN or floats in the manifest; signed manifest fields are bounded ASCII strings,
integers, arrays and objects. Archive metadata is deterministic. Application
builds require a configured private key matching an active workspace key; no
unsigned v2 package is disclosed. Private keys are never placed in DB records,
logs or packages. Legacy v1/weak snapshot signatures are explicitly unsupported
by the v2 verifier, not grandfathered into verified/trusted results.

## External trust and hostile verification

`cryptographically_consistent` means exhaustive integrity/signature checks pass
against the envelope's public key, but identity is not externally established.
`trusted_signer` additionally requires a separately supplied operator trust policy
matching signer identity, key ID and full SHA-256 key fingerprint/public key.
`invalid` covers structural, signature, revoked-key or policy-identity failures.
Package data and client flags never populate the trust policy. Rotation is an
explicit list of current/historical trusted keys; revocation is explicit. CLI
trust comes from an external policy file; API trust is operator configuration.
Neither status asserts factual truth or independently proves human judgment.

The verifier enforces compressed/declared/streamed byte, member-count, compression
ratio and JSON-depth limits before reading attacker-sized content. Duplicate,
unsafe, ambiguous, renamed, missing or extra entries and unsupported/encrypted/
symlink archives are rejected. JSON shapes and the embedded schema are checked
against the trusted local contract. Every content digest and the canonical
manifest signature is verified. Verification writes no extracted files and
returns safe structured failure codes, not attacker content or private values.

Final-artifact scanning is a server build guarantee against its internal
protected-value policy, including JSON/HTML text and isolated PDF text/metadata.
Offline cryptographic verification cannot infer unknown sensitive originals or
certify that the signed investigation is factually true.
