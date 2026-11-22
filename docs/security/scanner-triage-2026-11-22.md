# Source scanner triage — 22 November 2026

This records implementation triage. It is not independent security approval or
acceptance of a production vulnerability. Raw image findings and all production
gates remain open.

The initial PR #3 workflow identified a real AES-GCM authentication-tag issue in
the web auth store. Six tests reproduced acceptance of truncated tags (4, 8, 12,
13, 14 and 15 bytes). The repair requires a 12-byte IV and 16-byte tag and configures
both cipher and decipher with `authTagLength: 16`. All 66 affected auth tests,
web lint and typecheck passed. The rebuilt image passed the existing 34-case local
HTTPS browser and container matrix. This does not verify a real external issuer.

The source-security wrapper previously omitted Trivy's `--exit-code 1`. A clean
process exit was therefore insufficient evidence of no findings. The wrapper
now requests a failing exit code for high/critical findings; it retains the
scanner's existing vulnerability/secret coverage. Its regression and a real
synthetic vulnerable-manifest probe must pass before this repair is accepted.

Semgrep's auto rules flagged safeguarded psycopg composition, a constant model
module list, fixed loopback HTTP transport fixtures and pytest-generated XML
under owned fixture roots. Scoped annotations explain those exact call sites.
They do not suppress SQLAlchemy SQL, arbitrary imports, external HTTP requests
or uploaded XML elsewhere.

Five findings occur in frozen migrations. No migration bytes, comments or
fingerprints may change. The fresh Semgrep gate retains raw JSON and recognizes
only the exact rule, path, start/end lines and whole-file SHA-256 in
`semgrep-reviewed-migrations.json`. Reasons identify the fixed table/suffix enums
or the derived SHA-256 fingerprint. Entries expire on 22 December 2026. Unknown
findings, changed files, expired entries and scanner errors block. This mechanism
accepts no pre-existing report as a clearance token.

Gitleaks 8.30.1 reproduced 16 `generic-api-key` findings across complete Git
ancestry. They concern two documented API resource UUIDs, twelve public
artifact/source SHA-256 values and two uses of the `Ed25519PrivateKey` Python type
name. The twelve hashes are recomputed from the referenced files before adding
anchored exact-value patterns. There is no path exclusion, generic UUID/hash
allowance or credential-shaped wildcard. A fresh synthetic credential detection
probe and a complete-history rescan are required to validate this triage.

CI installs Semgrep in its own virtualenv so its dependency resolver cannot
replace the API's Starlette version. The security checkout reads complete Git
history. The legacy privileged Compose profile is explicitly a negative refusal
check; a separate newly owned PostgreSQL fixture runs the real ordered migrations
and uses `ct_runtime` plus `ct_identity` for positive API/browser checks. CI
readiness does not establish production PostgreSQL, Redis, OIDC, TLS, secrets,
backups, signing-key recovery, containment or release authority.

Primary scanner references:
[Semgrep CLI](https://docs.semgrep.dev/cli-reference),
[Gitleaks configuration](https://github.com/gitleaks/gitleaks#configuration),
[Trivy exit-code behavior](https://trivy.dev/docs/latest/configuration/reporting/).
