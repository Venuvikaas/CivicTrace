# Runbook: local development

## Start a populated demo

After the dependency setup below, start the fictional Riverside investigation
from the repository root.

`.\.venv-local\Scripts\python.exe scripts/guided_demo.py --processing synthetic`

On Linux, use the installed project Python environment. The default strict
profile requires rootless Podman and a local immutable processor image
configured through `CIVICTRACE_PROCESSING_IMAGE`. See the
[processing isolation runbook](processing-isolation.md). On a Linux or WSL2
host where rootless Podman is already working, build, check and launch from
the repository root.

```bash
podman --remote=false build --file deploy/processing/Containerfile \
  --tag localhost/civictrace-processor:local-demo .
image_id=$(podman --remote=false image inspect --format '{{.Id}}' \
  localhost/civictrace-processor:local-demo)
export CIVICTRACE_PROCESSING_IMAGE="sha256:${image_id#sha256:}"
.venv-local/bin/python scripts/guided_demo.py --check-processing
.venv-local/bin/python scripts/guided_demo.py --processing strict
```

The preflight prints a failure code if the Linux runtime or image is
unavailable. A passing preflight confirms runtime prerequisites and image
configuration. The launch then exercises actual processing. Use your
installed project environment if it has a different name.

The launcher starts the API and web app on loopback, creates a separate
SQLite database and filesystem store, and processes the five demo PDFs through
the API job runner. It sets the initial workspace and prints the case URL.
The explicit synthetic profile pins the generated fixture bytes and uses
development identity. Simulated proposals are the default. The optional local
summary model runs in the same isolated development profile.

Press Ctrl+C to stop the session. Each launch uses a fresh directory under
`var/local` and retains previous sessions. Ports 8000 and 3000 must be free.

## Enable local AI summaries

The guided demo supports Qwen3-4B-Instruct-2507 in Q4_K_M format on Linux x86-64
or WSL2 with an NVIDIA driver compatible with CUDA 12.8. It uses the existing
Python and Node 24 setup. Allow about 5 GB of free disk space for the verified
model and runtime, including the provisioning archives.

From Linux or WSL2, provision the pinned files once. Keep the directory on your
Linux filesystem, owned by your user and protected from writes by other users.
The download uses public artifacts and requires no provider credentials.

```bash
(
  set -eu
  umask 077
  model_dir="$HOME/.local/share/civictrace/summary-b12923"
  mkdir -p "$model_dir"
  cd "$model_dir"

  fetch_verified() {
    name="$1"
    url="$2"
    digest="$3"
    if [ ! -f "$name" ]; then
      curl -fLSs --retry 2 -C - "$url" -o "$name.part"
      printf '%s  %s\n' "$digest" "$name.part" | sha256sum -c
      mv "$name.part" "$name"
    else
      printf '%s  %s\n' "$digest" "$name" | sha256sum -c
    fi
  }

  weights=Qwen3-4B-Instruct-2507-Q4_K_M.gguf
  model=https://huggingface.co/unsloth/Qwen3-4B-Instruct-2507-GGUF/resolve
  revision=a06e946bb6b655725eafa393f4a9745d460374c9
  fetch_verified "$weights" "$model/$revision/$weights" \
    3605803b982cb64aead44f6c1b2ae36e3acdb41d8e46c8a94c6533bc4c67e597

  release=https://github.com/ggml-org/llama.cpp/releases/download/b12923
  runtime=llama-b12923-bin-ubuntu-cuda-12.8-x64.tar.gz
  cuda=cudart-llama-b12923-bin-ubuntu-cuda-12.8-x64.tar.gz
  fetch_verified "$runtime" "$release/$runtime" \
    027855f8fe69f927b78001b5ccbf77b814cb49e69415c72557a9cf497f643e3b
  fetch_verified "$cuda" "$release/$cuda" \
    87f6b042dee18af1ef697dcd7191267d153812e2cc3b9c8a51faf6ed10ed1ed5
  tar -xzf "$runtime" --skip-old-files
  tar -xzf "$cuda" --skip-old-files
)
```

The launch command takes the directory explicitly. Replace `.venv-local` with
your existing project environment if it has a different name.

```bash
.venv-local/bin/python scripts/guided_demo.py --processing synthetic \
  --local-summary-dir "$HOME/.local/share/civictrace/summary-b12923"
```

Open the case URL printed by the launcher. Go to **Claims**, open the claim,
and select source passages under **Evidence links → Local evidence summary**.
Select **Generate local summary**, then open each evidence link. Accept the
summary only after checking it against the sources and recording a reason.
Citation validation checks the selected evidence identity and current lineage.
The reviewer checks whether the evidence supports the statement.

The registry reports whether the verified local artifacts are ready. A missing
or changed artifact, unavailable driver, exceeded budget, timeout, cancellation,
or invalid output keeps the manual workflow available. The API records the model
revision, runtime, settings, timing and proposal outcome. Proposals are hidden
when their cited evidence is no longer eligible. No inference request leaves
the machine. The subprocess uses the installed host OS libraries and NVIDIA
driver, and is available only in the explicitly configured development profile.

In the WSL2 smoke run on an RTX 5060 Laptop GPU, the browser generated a
summary of the synthetic 1200 m and 1260 m excerpts in 2.9 seconds of API
time. Total GPU memory peaked at 4133 MiB, including a 162 MiB starting
baseline. The citation opened the evidence link, the reviewer accepted the
summary, and a separate attempt recorded cancellation. This is a single
workflow check. Model quality and performance across cases still require
evaluation.

## Windows localhost profile (P0)

Run from the repository root with Python 3.12+ and Node 24 LTS (24.15+).
This reuses the existing SQLite/filesystem manual profile; no Docker, GNU Make,
cloud credentials, GPU or OCR model download is required.

### First setup — explicit dependency installation and new database creation

```powershell
python scripts/local_dev.py setup
.\.venv-local\Scripts\python.exe scripts/local_dev.py init-db
.\.venv-local\Scripts\python.exe scripts/local_dev.py doctor
```

`setup` installs `.[dev]` in `.venv-local` and uses `npm ci` when the web
dependencies are absent. PaddleOCR/PaddlePaddle are optional (`.[ocr]`),
consistent with the existing lazy OCR adapter.

`init-db` creates only a **new** SQLite file at `var/local/civictrace.db`, using
the existing development `create_all` model, plus `var/local/store`. It refuses
existing databases, PostgreSQL, and database paths outside `var/local`.
It never deletes data, upgrades schemas, runs migrations, or seeds business data.
After initialization, reuse the database and run `doctor`; do not delete it to
make initialization pass. Existing database upgrades need separate approval.

### Start services in two terminals

Terminal 1:

```powershell
.\.venv-local\Scripts\python.exe scripts/local_dev.py api
```

Terminal 2, also from the repository root:

```powershell
.\.venv-local\Scripts\python.exe scripts/local_dev.py web
```

Open **http://127.0.0.1:3000**. Keep this browser origin consistent: localhost
and 127.0.0.1 have different localStorage. Ctrl+C stops a foreground service.
The web launcher checks API readiness first. Existing processes are never stopped.

### Configuration and preservation

Root `.env` is read if present; process variables take precedence.
`--env-file <path>` explicitly selects another existing file. No environment
files are written. Do not copy `.env.example` just for this profile: that example
selects PostgreSQL, which needs separately provisioned services and schema.
Existing PostgreSQL/S3/OIDC settings are preserved, not silently replaced.

When unset, process-local defaults are:

| Variable | Default |
|---|---|
| `DATABASE_URL` | Absolute SQLite URL for `var/local/civictrace.db` |
| `CIVICTRACE_STORE` | `filesystem` |
| `CIVICTRACE_STORE_PATH` | Absolute `var/local/store` |
| `CIVICTRACE_OCR` | `heuristic` |
| `AUTH_MODE` | `fake` — existing development identity mechanism |
| `NEXT_PUBLIC_API_BASE_URL` | `http://127.0.0.1:8000/api/v1` |

Services bind to loopback. This is development authentication, not real OIDC or
a production profile. API and browser must use the same configured identity.
No identity headers or tokens are manufactured by the launcher.

Normal startup requires no workspace environment seed. The optional
`NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID` is only an initial default; a saved user
selection takes precedence. `/cases` shows setup until hydration/selection is
complete. Selecting an ID does not grant access; backend authorization remains
authoritative.

### Direct API, proxy, and case smoke

```powershell
curl.exe --noproxy "*" http://127.0.0.1:8000/api/v1/health/live
curl.exe --noproxy "*" http://127.0.0.1:8000/api/v1/health/ready
curl.exe --noproxy "*" http://127.0.0.1:3000/api/v1/health/live
curl.exe --noproxy "*" http://127.0.0.1:3000/api/v1/health/ready
.\.venv-local\Scripts\python.exe scripts/local_dev.py smoke --confirm-write
```

The opt-in smoke creates a real workspace, lists its empty register, creates a
case through Next's proxy, and lists/reads it back. It prints API-returned IDs;
enter that workspace ID into the UI. Alternatively create a workspace using
`/api/v1/docs` under the same identity. Smoke data is retained. Without
`--confirm-write`, no smoke records are created.

### Verify a quantity inside an extracted line

In a processed case, open Reconcile and choose the source version, page, and
region or table cell. In Value verification, highlight the complete number and
unit in Extracted text and select **Use highlighted quantity**. Enter a reason
and confirm visual inspection when required. Create the record and select it
in Existing verification. The selected record fills the calculation's quantity.
Use **Show cited text** or **Inspect citation** on a saved result to see the
original passage, page and parent bounding box. Review the controlling-source
decision when switching to a different occurrence.

Span offsets count Unicode code points in the stored normalized extraction,
starting at zero and excluding the end. The proof binds those offsets to the
source and extraction digest. A stale source requires a fresh selection.
Use the supported units and number formats, including grouped commas and a
decimal point. Ambiguous comma decimals and partial quantities are rejected.
An accepted correction keeps its existing whole-value verification workflow.

Fresh local databases include the span column. PostgreSQL requires migration
`0017_evidence_text_spans`. To evaluate this feature alongside a preexisting
local SQLite database, start with a separate SQLite profile or have the
database owner apply the additive migration to a backed-up copy. The original
legacy profile requires the new column for verification and review to proceed.

### Focused checks

```powershell
.\.venv-local\Scripts\python.exe -m pytest -q tests/test_p0_local_dev.py tests/test_api_health.py tests/test_phase1_cases_api.py tests/test_phase1_authz.py
npm test --prefix apps/web -- --pool=forks --poolOptions.forks.singleFork
npm run build --prefix apps/web
node apps/web/node_modules/@playwright/test/cli.js test --config apps/web/playwright.p0.config.ts localhost.spec.ts
```

The live browser command needs both services and Playwright Chromium already
installed, and creates its own real local records. It uses no API stubs or
environment-file seeding. Default Playwright regressions exclude opt-in live
tests. `backend-outage.spec.ts` is a separate opt-in drill: stop only your own API,
set `P0_EXPECT_API_OUTAGE=1` and `P0_WORKSPACE_ID` to an actual API-returned ID,
run it with the P0 config, then restart the API. Browser installation is a
separate explicit dependency download.

### Diagnosing failures

- Missing dependencies: run `setup` and use the `.venv-local` interpreter.
- Missing schema/database: run `doctor`; initialize only a new local file.
- Missing/unwritable store: correct `CIVICTRACE_STORE_PATH` or provision it
  without replacing existing contents.
- API unavailable: inspect the API terminal and proxy URL, then run `doctor`.
- No workspace: select an actual API-returned ID; 401/403/404 still require
  correct identity, grants and scope.

Readiness returns 503 for missing database/schema/local storage. A 200 checks
only manual-workbench prerequisites, not workers, Redis, S3, OCR, AI, review,
reconciliation, redaction or exports. Broader audit findings remain outside P0.

## Other profiles

Existing Make/Compose/PostgreSQL commands retain their audit limitations.
Do not initialize existing databases or run migrations without authorization.
Keycloak, Redis and MinIO are not prerequisites for the local manual profile.
