import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

const runDir = process.env.SECURE_EXPORT_RUN_DIR;
if (!runDir) throw new Error("Run through scripts/secure_export_browser.py; existing services cannot be reused.");

export default defineConfig({
  testDir: "./e2e/secure-export",
  testMatch: "**/*.journey.ts", // Default Playwright spec/test discovery excludes these.
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 360_000,
  expect: { timeout: 20_000 },
  outputDir: resolve(runDir, "artifacts"),
  reporter: [["list"], ["json", { outputFile: resolve(runDir, "playwright-results.json") }]],
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  use: {
    baseURL: "http://127.0.0.1:3000",
    viewport: { width: 1600, height: 1100 },
    trace: "on",
    screenshot: "only-on-failure",
  },
});
