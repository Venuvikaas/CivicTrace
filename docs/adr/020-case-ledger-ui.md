# ADR 020 — Case Ledger UI foundation and Slice 3

**Implementation decision:** the web workbench uses a presentation-only
Case Ledger layer: warm paper/ink tokens, a serif display face, mono metadata,
ruled panels, and stamped status badges. The visual system is implemented with
Tailwind 4.3.3 (`tailwindcss` + `@tailwindcss/postcss`, CSS-first `@theme`
tokens in `apps/web/app/globals.css`); there is no generated
`tailwind.config.*`. The layer adds no domain commands and does not approve,
confirm, close, or export anything. Domain-affecting writes still go through the
existing API calls.

**Implementation decision:** Slice 3 uses native controls rather than adding
Radix UI or TanStack Query. The register and create form need semantic links,
a labelled text input, buttons, and the existing `apiFetch` effect; the
reconstructed foundation therefore does not add runtime dependencies beyond
Tailwind. Radix and TanStack remain the intended workbench stack for later
interaction-heavy slices (dialogs, menus, paged/query caching) and are deferred
rather than removed from the roadmap.

**Implementation decision:** the register is built only from fields returned by
`GET /workspaces/{workspace_id}/cases` (`id`, `title`, `status`, and optional
`disclosure_status`). The create action keeps the existing
`POST /workspaces/{workspace_id}/cases` payload (`{title}`) unchanged. A link to
the new case is rendered only when the success response contains a string `id`;
otherwise the page states that no case link is available. No client-side
validation, optimistic approval state, or fabricated scope/disclosure metadata
is introduced.

**Implementation decision:** loading, empty, error, unauthorized, and forbidden
states remain explicit. Access denied is rendered as access denied, never as an
empty register. All pre-existing test IDs remain, including `cases-empty`,
`new-case-message`, `access-denied`, `app-header`, `app-nav`, `app-main`,
`workspace-id`, `workspace-setup`, `workspace-badge`, `case-nav`,
`case-nav-empty`, and `ai-unavailable-banner`. The membership-gated empty text,
workspace setup text, case-navigation placeholder, and AI-unavailable banner
text are also retained. New IDs are limited to `case-row-{id}` and
`new-case-created`.

**Implementation decision:** the PDF viewer and canonical geometry are out of
scope for this UI layer. No `components/viewer` file, coordinate utility,
overlay, or backend file is changed. Region positions remain governed by
ADR 007 (PDF points, origin top-left after normalized rotation); shell styling
must not alter viewer canvas sizing or overlay scaling.

**Implementation decision:** verification is by focused unit tests, typecheck,
stubbed Playwright journeys, screenshots at desktop/mobile widths, and a
production build with `NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID` set. On 2026-10-22
the suite reported 113/113 unit tests passing, typecheck passing, 4/4 focused
Playwright tests passing (register, empty register, creation, forbidden), and
16 passing plus 1 skipped in the 17-test non-live Playwright suite. The live
spec was excluded because its `e2e/live/.ids.json` fixture is missing. The
production build with `NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID=ws-build` passes;
without it, workspace-dependent static routes fail prerendering (observed on
`/cases`) because `useWorkspaceId` deliberately refuses to invent a workspace.
ESLint is not installed or configured, and no axe audit was run; the stubbed
Playwright suite is not live-backend evidence.
