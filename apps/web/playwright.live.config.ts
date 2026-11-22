import { defineConfig } from "@playwright/test";

/* Live-backend Playwright config (Phase-12 release gap T4).
 *
 * Unlike the default config (fully stubbed API routes), this config runs a
 * minimal journey against a REAL local backend: API on :8000 (migrated disposable PostgreSQL, AUTH_MODE=fake) + Next dev on :3000 proxying /api/v1/* to the API.
 * Seeding happens only through public HTTP endpoints in globalSetup
 * (./e2e/live/setup.ts); no database inserts, no invented state.
 *
 * Run from apps/web so the pinned @playwright/test (1.63.0) executes the
 * run; run locally with the API already up, or let webServer boot the web tier:
 *   python scripts/verify_ci_postgres_probe.py --bin /usr/lib/postgresql/16/bin
 *     --parent /tmp --live-browser
 */
const webBase = process.env.E2E_WEB_BASE ?? "http://127.0.0.1:3000";
const webUrl = new URL(webBase);
if (webUrl.protocol !== "http:" || webUrl.hostname !== "127.0.0.1"
  || !webUrl.port || webUrl.username || webUrl.password || webUrl.pathname !== "/"
  || webUrl.search || webUrl.hash) throw new Error("Live fixture needs a dedicated loopback URL.");

export default defineConfig({
  testDir: "./e2e/live",
  globalSetup: "./e2e/live/setup.ts",
  // Generous for cold CI compiles of each page on first hit.
  timeout: 120000,
  use: { baseURL: webBase },
  webServer: {
    command: `npm run dev -- --hostname 127.0.0.1 --port ${Number(webUrl.port)}`,
    url: webBase,
    reuseExistingServer: false,
    timeout: 180000,
    env: {
      NEXT_PUBLIC_API_BASE_URL: process.env.E2E_API_BASE ?? "http://127.0.0.1:8000/api/v1",
      NEXT_PUBLIC_TEST_ISSUER: "live-e2e",
      NEXT_PUBLIC_TEST_SUBJECT: "reviewer",
    },
  },
});
