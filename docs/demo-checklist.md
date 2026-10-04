# CivicTrace Demo Checklist — canonical happy path

Preconditions: API on `:8000`, web on `:3000` (`make dev`), fresh database (or a seeded demo workspace/case with the canonical pack).

| # | Action (exact) | Expected visible state |
|---|---|---|
| 1 | Open `/` | `CivicTrace Cases - Phase 0` heading; `status` line visible |
| 2 | Workspace setup: fill `workspace id`, click `Use workspace` | `workspace-id` shows the id; setup prompt disappears |
| 3 | Go to `/cases/<id>/sources` | `Source viewer` heading |
| 4 | Select `source` → version via `source version` dropdown | `document-viewer` visible; region boxes (e.g. `region-box-reg-1`) overlay |
| 5 | Click a region box | Candidate panel shows `candidate-source-version`, `candidate-page`, `candidate-region` |
| 6 | Go to `/cases/<id>/claims` | `Claim board` heading |
| 7 | Fill `claim title`, click `New quantity-variance claim` | `claims-message` shows `created claim <id>`; title appears in the list |
| 8 | Open the claim detail | `claim-title` shows the title; versions list wording + reason |
| 9 | Propose link: `link-source`, `link-source-version`, `link-role`=`supports`, `link-propose` | `link-status-*` shows `proposed` |
| 10 | Fill `link-reason-*`, click `link-confirm-*` | Status becomes `confirmed`; `link-provenance-*` shows the source version |
| 11 | Review queue → open claim | `challenge-claim-title` matches; `readiness-state` shows `ready for challenge`; confirmed link visible |
| 12 | `snapshot-prepare` | `snapshot-id` present; `snapshot-fresh` shows `fresh` |
| 13 | Render a challenge decision (`challenge_approved` or `request_evidence`) | Decision recorded; state transition visible |
| 14 | Open `/cases/<id>/ai` | `AI proposals` heading; either proposals listed or the explicit unavailable/manual message plus `ai-proposals-empty` |
| 15 | Approve claim/redaction as authorized role | Status changes; unauthorized roles get 403 (fail closed) |
| 16 | Open `/cases/<id>/export` | `Export package` heading; `export-gates-clear` (“No unmet readiness gates reported.”) |
| 17 | Load claim (`export-claim-id` + `export-load-claim`), request export, download zip | Package DTO with digests/signature; zip downloads when ready |
| 18 | `python scripts/verify_package.py --package <zip>` | `VERIFIED` (integrity holds; unsigned dev packages warn honestly) |

Abort criteria: any 4xx/5xx that is not an intentional negative check; stop and fall back to `make demo` + `make verify-package`.
