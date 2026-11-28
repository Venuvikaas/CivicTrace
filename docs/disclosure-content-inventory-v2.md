# Disclosure-content inventory v2

Authoritative executable contract: `civictrace/domain/package_contract.py`
(`SCHEMA_DOCUMENT`, closed shapes, unknown fields rejected). Builder projection:
`application/disclosure_snapshot.py`. Deterministic field handles and policy:
`application/disclosure.py`. Both builder and offline verifier validate the same
version; embedded schemas are compared to the trusted local contract, not used
as attacker-supplied validation instructions.

**A:** included narrative, subject to approved whole-field redaction.
**B:** excluded, absent from public files.
**C:** operational metadata, explicitly included and validated; a protected value
here blocks disclosure rather than rewriting identities, arithmetic or digests.

## Files

| Member | Class and rule |
|---|---|
| `snapshot.json` | A/C projection below; canonical UTF-8 JSON |
| `report.html` | A/C exact projected leaves, escaped passive text only; fixed template |
| `report.pdf` | A/C complete native text from the same passive report; constant sanitized metadata; canonical generated-PDF profile |
| `schemas/disclosure-v2.json` | C trusted local schema copy, signed content digest |
| `manifest.json` | C versioned canonical inventory, schema/policy, snapshot/material/review identities, renderer and public signer metadata |
| `signature.json` | C detached Ed25519 signature and duplicated identity/digest checked against the signed manifest |
| Source files, PDFs/images, attachments, binaries | B; no original or derivative binary source downloads inside the archive |

Exactly six fixed ASCII names. The four content members have signed path/media/
length/SHA-256 entries. Manifest and signature form a fixed validated two-member
authentication envelope, avoiding impossible self-hashing. ZIP names never derive
from source filenames. Builder timestamps are constant; no acquisition dates are
inferred from ZIP metadata. Compression/container representation is not evidence
of authorship or chronology.

## Complete snapshot field policy

`[]` means every record in a schema-bounded collection. All keys themselves are
operational, bounded ASCII; matching protected values in keys block disclosure.

| JSON path / field set | Class |
|---|---|
| Root `schema`, `inventory_version`, `disclosure_policy`, `material_digest`, `review_snapshot_id`, `package_profile` | C |
| `case.title`, `purpose`, `access_basis` | A |
| `case.id`, `period[]`, `jurisdiction_pack`, `disclosure_status`, `status` | C |
| `corpus_manifest[].access_basis`, `original_filename`, `publisher_uri` | A; URI is text, never a renderer resource |
| `corpus_manifest[].source_id`, `source_type`, `duplicate_bytes` | C |
| `corpus_manifest[].versions[].version_id`, `version_no`, `artifact_sha256`, `size_bytes`, `detected_mime`, `acquired_at`, `asserted_publisher_date`, `asserted_effective_date`, `status`, `processing_status` | C |
| `claims[].title`, `wording` | A |
| `claims[].claim_id`, `state`, `version_no`, `versions[].id`, `versions[].version_no` | C |
| `claims[].requirements[].rationale`, `search_scope` | A |
| Requirement `key`, `expected_class`, `required`, `coverage` | C |
| `claims[].links[].id`, `role`, `status`, `target_type`, `target_id`, `source_version_id`, `reviewer`, `visual_verified` | C; current authoritative confirmations rechecked by ADR 023 |
| Current computation `id`, `recipe`, `recipe_version`, `code_version`, `state`, `inputs` and all nested citation/value/provenance fields, `outputs`, `tolerance`, `params`, `result_digest` | C; bounded arithmetic maps, no opaque object coercion |
| Current computation `assumptions[]`, `warnings[]` | A; masking is explicit and never recomputes arithmetic |
| Alternative `text`, `category` | A |
| Alternative `id`, `status` | C |
| Review `reasons` | A |
| Review `id`, `review_type`, `decision`, `reviewer` | C; historical labels are not current quorum |
| Dispute `statement` | A |
| Dispute `id`, `status` | C; disqualifying open disputes block release |
| `targets[handle].text` | A; latest extraction generation and accepted region correction; uncited extraction is explicitly context, not confirmation |
| Target `target_type`, `target_id`, `source_version_id`, optional `confidence`, `bbox[]`, `row`, `col`, `perceptual_hash` | C; image bytes excluded |
| `source_control[].id`, `claim_id`, `input_role`, `status`, `selected`, `reviewer` | C; current authoritative controls checked separately from history |
| `redactions[].target_type`, `target_id`, `pattern`, `approved_by` | C; public transformation ledger only |
| `corrections[].reason`, `retractions[].reason`, `authority` | A |
| Correction `prior_version_id`, `new_version_id`; retraction `id`, `target_type` | C |
| `limitations[]`, `provenance.processing_profile`, `router`, `reconciliation_code`, `models` | C fixed scope statements/version labels; no model output is factual authority |
| `supersedes.package_id`, `package_hash` (or empty object) | C historical linkage |
| `disclosure.policy`, `redacted_fields`, `excluded[]` | C transformation/scope summary |
| `audit_excerpt` | C always empty; no claim of a disclosed verifiable audit chain |
| `claims[].assertion`, prior computation heads, prior extraction generations, raw OCR/model outputs, storage paths, audit before/after/reasons, redaction literals/rationale/internal fingerprints, private signing material | B |

Every serialized scalar is enumerated with its JSON pointer, record-identity-based
stable handle, current claim-version/content fingerprint and redactability. Array
reordering cannot lend a redaction to a different source or review. Field targets
on extracted evidence also bind current processing provenance. Public IDs never
contain a digest of sensitive original values; internal content fingerprints stay
in authorized inventory/append-only persistence.

## Transformation and final inspection

Approved values remove whole matching narrative fields as `[REDACTED]`, including
repeated alternate representations. The policy recognizes Unicode NFKC/casefold,
zero-width formatting, HTML entities, percent encoding, supported JSON-string
escapes and one valid textual base64 layer. Excessive nested encoding fails
closed. Default finding rules detect emails and formatted phone candidates;
bare quantities/dates are not inferred to be phones. Generated UUID/hash/date
operational values have field-format exemptions from phone heuristics, not from
explicitly approved protected literals. Other sensitive data needs explicit human
classification/literal approval; this is not universal automated PII discovery.

Pending, stale, unbound, changed-content or ineligible-reviewer decisions block.
Unsupported operational transformations block. Protected literals/original reasons
remain internal, never the public ledger. Known configured signing-secret hex/
base64 echoes are blocked rather than disclosed.

Before storage, inspect exact JSON/HTML and isolated native PDF text, constant
metadata, all bounded decoded streams and canonical PDF framing. No comments,
orphan streams, active operators, images, attachments, links or unexpected metadata
are accepted. Compare exact expected wrapped report text, preserving word
boundaries. Scan envelope/schema/fixed names separately; verify signed content
digests bind the already scanned immutable bytes. No post-sign string replacement.

An offline verifier authenticates this inventory and disclosed arithmetic, not
unknown sensitive originals, authorization history, factual truth or human judgment.
Externally trusted signer identity is distinct from cryptographic consistency.
