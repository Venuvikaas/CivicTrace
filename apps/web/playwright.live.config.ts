import { defineConfig } from "@playwright/test";

/* Live-backend Playwright config (Phase-12 release gap T4).
 *
 * Unlike the default config (fully stubbed API routes), this config runs a
 * minimal journey against a REAL local backend: API on :8000 (SQLite file
 * DB, AUTH_MODE=fake) + Next dev on :3000 proxying /api/v1/* to the API.
 * Seeding happens only through public HTTP endpoints in globalSetup
 * (./e2e/live/setup.ts); no database inserts, no invented state.
 *
 * Run from apps/web so the pinned @playwright/test (1.63.0) executes the
 * run; run locally with the API already up, or let webServer boot the web tier:
 *   DATABASE_URL=sqlite:////tmp/live-e2e.db AUTH_MODE=fake \
 *     uvicorn apps.api.main:app --port 8000 &
 *   cd apps/web &&
 *   NEXT_PUBLIC_API_BASE_URL=http://localhost:8000/api/v1 \
 *   NEXT_PUBLIC_TEST_ISSUER=live-e2e NEXT_PUBLIC_TEST_SUBJECT=reviewer \
 *     npx playwright test --config playwright.live.config.ts
 */
export default defineConfig({
  testDir: "./e2e/live",
  globalSetup: "./e2e/live/setup.ts",
  // Generous for cold CI compiles of each page on first hit.
  timeout: 120000,
  use: { baseURL: "http://localhost:3000" },
  webServer: {
    command: "npm run dev",
    url: "http://localhost:3000",
    reuseExistingServer: true,
    timeout: 180000,
    env: {
      NEXT_PUBLIC_API_BASE_URL: "http://localhost:8000/api/v1",
      NEXT_PUBLIC_TEST_ISSUER: "live-e2e",
      NEXT_PUBLIC_TEST_SUBJECT: "reviewer",
    },
  },
});
