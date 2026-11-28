# Frontend verification

Use the repository's existing supported Node runtime. From apps/web:

```powershell
npm run lint -- --max-warnings=0
npm run typecheck
npm test
npm run build
```

The production entry point is .next/standalone/start.cjs. Use an explicit disposable
localhost presentation profile, not live issuer credentials, for stubbed browser
journeys. Start the built server on loopback/port 3000 in a separate terminal:

```powershell
$env:HOSTNAME="127.0.0.1"
$env:PORT="3000"
$env:CIVICTRACE_BROWSER_AUTH="disabled"
$env:CIVICTRACE_API_BASE_URL="http://127.0.0.1:8000/api/v1"
node .next/standalone/start.cjs
```

Then run the browser presentation suite from apps/web:

```powershell
npx --no-install playwright test --config=playwright.config.ts --workers=2
```

The tests use synthetic API presentation fixtures, not a real sign-in provider or
evidence cryptographic verification. Workspace hydration includes the actual server
document, browser storage-only selection, reload and explicit switch. The existing
local-AI browser profile is explicitly skipped when not configured; an isolated
offline GPU benchmark does not activate that browser/runtime profile.

Stop the server you started after verification. Do not kill unrelated listeners.
The real API/native-PDF P1 runner is separate (scripts/p1-browser.py) and requires
strict Linux processing unless an explicitly reviewed, newly generated synthetic
fixture profile pins its exact hashes. Never substitute Riverside or existing
runtime store/database files. The local verification ledger describes the exact
temporary two-PDF profile actually exercised on Windows.

Frontend unit fixtures do not certify authorization, review gates, RLS, identity,
cryptography, OS containment or production operation. Preserve those independent
acceptance records, and record current package audit results separately.
