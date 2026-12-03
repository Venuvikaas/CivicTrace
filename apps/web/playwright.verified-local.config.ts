import { defineConfig } from "@playwright/test";

// Explicit live-only suite. Run the HTTP demo builder and loopback services first.
export default defineConfig({
  testDir: "./e2e/verified-local",
  workers: 1,
  timeout: 180000,
  expect: { timeout: 15000 },
  use: { launchOptions: { executablePath: process.env.CIVICTRACE_CHROMIUM }, baseURL: "http://127.0.0.1:3000", viewport: { width: 1440, height: 1100 } },
});
