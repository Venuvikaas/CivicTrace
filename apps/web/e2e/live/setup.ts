import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";

/* Global setup for the live-backend Playwright config.
 *
 * Seeds ONLY through public HTTP endpoints (workspace -> case -> pack),
 * then records the ids for specs in .ids.json (gitignored, never committed).
 * Polls the API's unauthenticated OpenAPI document until it is reachable so
 * a slow API boot fails fast with a clear error instead of hanging a spec.
 */

const API = process.env.E2E_API_BASE ?? "http://localhost:8000/api/v1";
const ISSUER = process.env.E2E_TEST_ISSUER ?? "live-e2e";
const SUBJECT = process.env.E2E_TEST_SUBJECT ?? "reviewer";
const IDS_PATH = process.env.E2E_IDS_PATH ?? join(__dirname, ".ids.json");
// Server-side workspace seeding for the web tier (read by
// app/layout.tsx -> WorkspaceProvider initialWorkspaceId).
const WEB_ENV_LOCAL_PATH = join(__dirname, "..", "..", ".env.local");
const WEB_WORKSPACE_ENV_KEY = "NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID";

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      "x-test-issuer": ISSUER,
      "x-test-subject": SUBJECT,
      ...(init?.headers ?? {}),
    },
  });
  if (!response.ok) {
    throw new Error(`seed ${init?.method ?? "GET"} ${path}: HTTP ${response.status}`);
  }
  return (await response.json()) as T;
}

async function waitForApi(): Promise<void> {
  const deadline = Date.now() + 90000;
  let lastError = "";
  while (Date.now() < deadline) {
    try {
      // The API serves its contract at /api/v1/openapi.json
      // (apps/api/main.py openapi_url); derive it from the API base so
      // E2E_API_BASE overrides keep working.
      const response = await fetch(`${API}/openapi.json`);
      if (response.ok) return;
      lastError = `HTTP ${response.status}`;
    } catch (error) {
      lastError = error instanceof Error ? error.message : String(error);
    }
    await new Promise((resolve) => setTimeout(resolve, 2000));
  }
  throw new Error(`live API never became reachable: ${lastError}`);
}

async function globalSetup(): Promise<void> {
  await waitForApi();
  const workspace = await api<{ id: string }>("/workspaces", {
    method: "POST",
    body: JSON.stringify({ name: "live-e2e workspace" }),
  });
  seedWebWorkspaceEnv(workspace.id);
  // Claim templates come from the canonical pack; seeding is idempotent
  // per fresh database (each CI run uses a throwaway SQLite file).
  await api(`/packs/seed?workspace_id=${workspace.id}`, { method: "POST" });
  const kase = await api<{ id: string }>(
    `/workspaces/${workspace.id}/cases`,
    {
      method: "POST",
      body: JSON.stringify({ title: "live e2e case", purpose: "canonical live journey" }),
    },
  );
  writeFileSync(
    IDS_PATH,
    JSON.stringify({ workspaceId: workspace.id, caseId: kase.id, issuer: ISSUER, subject: SUBJECT }, null, 2),
  );
  // eslint-disable-next-line no-console
  console.log(`live-e2e seeded case ${kase.id} (ids: ${IDS_PATH})`);
}

/* Seed the web tier's server-side workspace id.
 *
 * Case pages require the workspace id during render, while localStorage
 * hydration happens in a client effect — so storage alone cannot satisfy a
 * full page load (first render throws before the effect runs). The app's
 * blessed mechanism is server seeding: app/layout.tsx reads
 * NEXT_PUBLIC_CIVICTRACE_WORKSPACE_ID into WorkspaceProvider. Playwright
 * boots webServer AFTER globalSetup, so writing the key into the
 * (gitignored) apps/web/.env.local here lets `next dev` pick it up
 * natively. Only this one line is managed; all other .env.local content
 * is preserved verbatim. With reuseExistingServer, restart the dev server
 * after setup so it reloads env.
 */
function seedWebWorkspaceEnv(workspaceId: string): void {
  let existing = "";
  try {
    existing = readFileSync(WEB_ENV_LOCAL_PATH, "utf-8");
  } catch {
    existing = "";
  }
  const kept = existing
    .split("\n")
    .filter((line) => line.trim() !== "" && !line.trim().startsWith(`${WEB_WORKSPACE_ENV_KEY}=`));
  kept.push(`${WEB_WORKSPACE_ENV_KEY}=${workspaceId}`);
  writeFileSync(WEB_ENV_LOCAL_PATH, `${kept.join("\n")}\n`);
}

export default globalSetup;
export { IDS_PATH };
