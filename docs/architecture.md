# CivicTrace Architecture

One paragraph: CivicTrace is a modular monolith. A Next.js workbench talks to a FastAPI backend whose `application/` layer exposes one command per domain operation; pure `domain/` modules own all consequential rules (amendment precedence, reconciliation arithmetic, retrieval fusion, review state machines); `infrastructure/` holds replaceable adapters (extraction, OCR, embeddings, object storage, OIDC, sandbox); background work runs through Dramatiq actors on Redis; and an offline evaluation harness with locked datasets and gates measures retrieval quality without ever touching production state.

## Component diagram

```mermaid
flowchart TB
    Browser([Reviewer browser])
    subgraph WEB["apps/web (Next.js, :3000)"]
        direction TB
        Pages[Case pages:\nsources · claims · challenge\nreconcile · search · ai · export]
        Lib[lib/: api client · workspace-context\napi-state · validation]
        Proxy[Next rewrites /api/v1/* → API]
    end
    subgraph API["apps/api (FastAPI, :8000)"]
        direction TB
        Main[main.py: composition root]
        Deps[deps.py: principal + AuthorizedContext]
        R[11 routers:\ncases · claims · corpus · retrieval\nreconcile · control · review\nai · semantic · export · processing]
        Prob[errors.py: Problem Details + metrics]
    end
    subgraph APP["civictrace/application"]
        Commands[ingest · cases · claims · corpus\nretrieval · reconcile · control\nreview · ai · semantic · export]
    end
    subgraph DOM["civictrace/domain (pure, no I/O)"]
        Rules[identity · corpus · processing\nclaims · retrieval (RRF fusion)\nreconcile · control · review · ai_ops\nreconcile · audit · export rules]
    end
    subgraph INFRA["civictrace/infrastructure"]
        direction TB
        Extract[extract.py: isolated parser facade]
        OCR2[processor appliance: native PDF/image/CSV\nexplicit unavailable model OCR]
        SEM[semantic_providers: fake /\nreal embedding + rerank adapters]
        OIDC[oidc.py fake issuer /\noidc_real.py Keycloak + JWKS]
        STORE[storage.py: fs driver /\nS3 driver]
        SB[processing_runner.py: trusted supervisor\nrootless Linux OCI / fail closed]
        DBM[(SQLAlchemy models)]
    end
    subgraph DATA["persistence"]
        PG[(PostgreSQL + pgvector\n+ RLS policies)]
        SQLITE[(SQLite — tests,\ndemo, evals)]
        S3[(object store)]
    end
    subgraph WORK["civictrace/workers"]
        Actors[dramatiq actors:\nprocess_ingest · process_extract · process_ocr]
        Q[(Redis queue)]
    end
    subgraph EVALV["evals/"]
        DS[canonical@v1 datasets\n+ splits + ledger]
        GATES[gates.yaml floors]
        RUN[runner.py + reports/]
    end
    subgraph PKG["export / verify"]
        Sign[Ed25519 signing +\nkey rotation]
        Verify[scripts/verify_package.py\noffline check]
    end

    Browser --> Pages
    Pages --> Lib --> Proxy --> Main
    Main --> Deps --> R
    R --> Commands
    Commands --> Rules
    Commands --> Extract & OCR2 & SEM & OIDC & STORE & SB & DBM
    DBM --> PG & SQLITE
    STORE --> S3
    Commands --> Actors
    Actors <--> Q
    EVALV -.->|measures via public API| R
    R --> Sign --> Verify
```

## Request / data flow

```mermaid
sequenceDiagram
    participant B as Browser
    participant W as Next.js (rewrite)
    participant A as FastAPI router
    participant D as deps: principal + AuthorizedContext
    participant C as application command
    participant R as domain rule
    participant P as persistence

    B->>W: GET /api/v1/cases/{id}/claims?workspace_id=…
    W->>A: proxy to backend (same path)
    A->>D: resolve principal (OIDC / fake) + membership → 403/404 if none
    D->>C: authorized context (user, workspace, case)
    C->>R: validate transition / compute / fuse
    R-->>C: decision or computed value
    C->>P: scoped queries (RLS context set on Postgres)
    P-->>C: rows
    C-->>B: DTO JSON (+ x-correlation-id)
```

Every request carries `workspace_id` (and usually `case_id`); routers set the Postgres RLS context before any query; membership failures return 403, unknown scopes return 404, and problem details follow RFC 9457.

## Evidence provenance flow

```mermaid
flowchart LR
    UP[upload session:\ndeclare → bytes → finalize] --> ORIG[(OriginalArtifact\nsha256, immutable)]
    ORIG --> SRC[Source\ntype + access basis]
    SRC --> SV[SourceVersion\nv1, v2, … supersedes links]
    SV --> PG2[pages]
    PG2 --> REG[Region\npage + bbox + text + conf]
    PG2 --> CELL[TableCell\nrow/col + value]
    PG2 --> IMG[ImageRegion]
    REG & CELL & IMG --> LINK[EvidenceLink\nclaim-version ↔ target\nrole + status + reviewer]
    LINK --> CONFIRM[propose → confirm / reject]
```

Originals are never mutated or deleted by the pipeline; duplicates share the artifact with an explicit `duplicate_of_artifact_id`; every derivative points back to its source version, and every link records who confirmed it and why.

## Review / authorization flow

Roles: `case_lead`, `reviewer`, `disclosure_reviewer`, `viewer` (+ workspace membership). Claim versions move `draft → ... → approved_for_export` only through review commands; challenges freeze snapshots (`active → decided`, alternatives `proposed → rejected | plausible | unresolved`, disputes `open → resolved | withdrawn`); redactions require `redact_approve` and export approval requires `disclosure_reviewer`. The UI renders state; transitions execute server-side only.

## AI boundary

```mermaid
flowchart LR
    AI[AI adapters + semantic providers] -. propose only .-> APP2[application commands]
    APP2 --> AUTHZ[authorization + audit]
    AUTHZ --> STATE[(authoritative state)]
    AI -.-x STATE
    style AI fill:#fff3e0
```

AI may propose candidates (claims, links, summaries, embeddings). It cannot confirm evidence, approve claims, approve redactions/exports, resolve disputes, or compute money/dates/units. Unavailable models fail closed (`model_unavailable`); the manual path always works.

## Export / verification flow

Export request → approval (disclosure role) → package build (manifest + per-file hashes + Ed25519 signature + supersession links) → zip download → **offline** `scripts/verify_package.py` re-checks hashes and signature without trusting the server. Key rotation is supported; redaction approval is a separate gate from export approval.

## Evaluation architecture

`evals/datasets/canonical/v1` (hash-pinned JSONL + splits + `test_split_runs.json` ledger) → `evals/runner.py` (drives the real API over HTTP with throwaway stores) → per-task reports + summary → `evals/gates.yaml` floors (recall, MRR, nDCG, route F1, abstention, slice floors). Dev split runs in CI; the locked test split allows one recorded run per release tag (`make eval-release`), enforced fail-closed by the ledger — currently unexecuted by design. Retrieval uses a deterministic extraction profile (`CIVICTRACE_OCR=heuristic`, recorded per report); ranking ties resolve by stable corpus order, never random IDs.

## Trust model — why this architecture avoids blindly trusting an LLM

### Untrusted files (ADR027)

The trusted API/worker keeps identity, RLS context, store access, audit and signing.
It passes only an authorized, size/hash-bound request over pipes to a separately
restricted rootless Linux Podman appliance. No DB/store/signing adapter, host mount,
runtime socket, app environment or caller-selected path/command enters the parser.
Closed, bounded observations are revalidated and imported under fresh authorization
and active-generation checks; observations cannot confirm evidence or review.

Windows strict mode fails closed. The explicitly pinned unsafe synthetic profile
is compatibility-only, not a sandbox. Actual Linux containment is blocked/unverified
on this development host. See the processing inventory, runbook and verification
ledger; historical Phase 3 descriptions are not OS-enforcement evidence.

1. **Advisory-only AI placement.** Model output enters exclusively as proposals through validated commands; there is no code path from model output to authoritative state.
2. **Deterministic core.** Money, dates, units, tolerances, hashes, access control, and export verification are computed by pure, tested domain functions — never by a model call.
3. **Provenance by construction.** Every fact carries its source chain; the UI and exports display provenance, not bare assertions.
4. **Authorization before computation.** Principals resolve first; workspace/case capabilities gate every command; Postgres RLS enforces isolation at the storage layer too.
5. **Human judgment at consequential transitions.** Review, challenge, redaction approval, and export approval all require authorized human actions, recorded with reasons.
6. **Independently verifiable outputs.** Signed packages verify offline; eval reports bind dataset hash, git SHA, and model identity; the release manifest binds hashes, never claims.
