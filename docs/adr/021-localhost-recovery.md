# ADR 021 — P0 localhost recovery

**Implementation decision:** reuse the existing SQLite/file-store development
architecture for Windows localhost. `scripts/local_dev.py` provides explicit
setup, new-file-only initialization, diagnostics, loopback API/web startup and
an opt-in real-HTTP case smoke. It reads existing configuration without writing
environment files. Existing databases are never initialized/upgraded by it.
PostgreSQL migrations, RLS, production authentication and worker repairs remain
outside P0. PaddleOCR/PaddlePaddle become the optional `ocr` extra, consistent
with the existing lazy adapter; native PDF remains installed.

**Implementation decision:** workspace status is initializing, setup or ready.
The `/cases` layout gates every dependent page. Server and first client render
agree; storage is read after hydration. Stored user choice overrides an optional
initial seed so switching survives hard navigation. Selection grants no access.
Changing workspace remounts page state. Missing selection has an explicit setup
view, not a render exception.

**Implementation decision:** retain Next rewrites with a validated IPv4-loopback
default. Readiness checks database/schema/local directory, returns 503 for
missing prerequisites and states its limited scope; it creates no schema/store.
Error views distinguish API/proxy failure from authorization and offer startup
diagnostics. Keep portable and Windows-emitted development type paths without
duplicates to avoid Next 16 rewriting tsconfig on Windows startup.

Verification: workspace SSR/hydration/switch units, disposable startup tests,
build without a seed, actual direct/proxied HTTP and opt-in P0 browser tests.
These are localhost acceptance checks, not production/full-system certification.
