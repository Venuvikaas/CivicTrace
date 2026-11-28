import { defineConfig } from "@playwright/test";

// Opt-in real API tests: no global seeding, API stubs, or env-file writes.
export default defineConfig({
  testDir: "./e2e/p0",
  workers: 1,
  timeout: 180000,
  use: { baseURL: "http://127.0.0.1:3000" },
});
