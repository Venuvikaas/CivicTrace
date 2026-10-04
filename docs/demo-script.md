# CivicTrace Demo Script (2–3 minutes)

Live walkthrough of the canonical reviewer journey. Every step below uses real UI elements verified in the codebase; bracketed names are exact on-screen labels and headings.

## 0:00 — Open CivicTrace (15s)

Open the app. The landing page shows **"CivicTrace Cases - Phase 0"** with a status line. Say: *"CivicTrace is a claim-centric evidence workbench — every claim links to the exact document region supporting it, and nothing consequential happens without human approval."*

## 0:15 — Select a case (15s)

Confirm the workspace when prompted (**Workspace setup** → enter the workspace id → **Use workspace**). Open a case. Point out the case navigation: sources, claims, challenge, reconcile, AI, export.

## 0:30 — Open a source document (20s)

Go to **Source viewer**. Pick a **source** and **source version** from the dropdowns. The **document viewer** renders the artifact with overlay boxes (e.g. `region-box-reg-1`). Say: *"Sources ingest once as immutable originals — the viewer shows regions the pipeline extracted, each with provenance back to its source version."*

## 0:50 — Show the evidence region (15s)

Click a region box. The candidate panel shows source version, page, and region id. Emphasize: regions carry page coordinates, normalized text, and confidence — citable units, not screenshots.

## 1:05 — Link evidence to a claim (30s)

Open the **Claim board**, create a claim via the **claim title** field and **New quantity-variance claim** (`created claim …` confirms it). Open the claim detail and propose an evidence link: choose link source/version/role (`supports`), **link-propose**, add a reason, **link-confirm**. Status moves `proposed → confirmed`, and link provenance shows the source version. Say: *"Links are explicit, role-typed, and confirmed — never inferred silently."*

## 1:35 — Enter review / challenge (25s)

Open the review queue, open the claim, and check **readiness-state** (`ready for challenge`). Prepare a snapshot (**snapshot-prepare** → snapshot id, `fresh`). Render a **challenge_approved** or **request_evidence** decision. Say: *"Challenges freeze a snapshot first, so disputes are judged against fixed evidence — and every transition runs server-side."*

## 2:00 — Show the AI / private-mode distinction (20s)

Open **AI proposals**. With no model configured it states AI is unavailable and the manual workflow remains — then note the deterministic `fake-assistant-v1` path used in evaluation, and that real-model ids fail closed with `model_unavailable`. Say: *"AI proposes; it can never confirm, approve, or compute. The whole workflow you just saw works with no model at all."*

## 2:20 — Approve, redact, export (25s)

As the authorized role, approve the claim/redaction (redaction approval is a separate gate from export approval). In **Export package**, load the claim, confirm readiness gates are clear, request the export, and download the signed zip.

## 2:45 — Verify the package + close on trust (15s+)

Run `python scripts/verify_package.py --package <file>` — offline verification re-checks hashes and signature without trusting the server. Close: *"Deterministic software computed and enforced; authorized humans judged and approved — and the package proves it without taking our word for anything."*

## If something goes wrong live

Fall back to the recorded evidence: `make demo` (core profile, prints PASS), `make verify-package PACKAGE=build/canonical.zip`, and the hosted CI run `37196119440` (7/7 green, 344 passed).

## Reference screenshots

Captured with Playwright/Chromium against the real local stack (API on SQLite + `next dev` via the pinned Playwright webServer; each shot is preceded by assertions on the visible state, so the images show verified UI, not mockups):

- `assets/01-status.png` — landing page (`CivicTrace Cases - Phase 0`, status line)
- `assets/02-workspace.png` — workspace confirmed (`workspace-id` badge)
- `assets/03-claims-board.png` — Claim board after creating a claim through the real form
