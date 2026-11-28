import { defineConfig } from "@playwright/test";
import { resolve } from "node:path";

// Opt-in only: *.journey.ts is deliberately outside the default spec/test match.
// scripts/p1-browser.py owns the disposable schema, real services and teardown.
const runDir = process.env.P1_BROWSER_RUN_DIR;

export default defineConfig({
  testDir: "./e2e/p1",
  testMatch: "**/*.journey.ts",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 180_000,
  expect: { timeout: 20_000 },
  outputDir: resolve(runDir ?? "../../test-results/p1-browser", "artifacts"),
  reporter: runDir
    ? [["list"], ["json", { outputFile: resolve(runDir, "playwright-results.json") }]]
    : [["list"]],
  projects: [{ name: "chromium", use: { browserName: "chromium" } }],
  use: {
    baseURL: "http://127.0.0.1:3000",
    viewport: { width: 1600, height: 1100 },
    extraHTTPHeaders: {
      "x-test-issuer": "p1-browser-disposable",
      "x-test-subject": process.env.P1_BROWSER_SUBJECT ?? "unconfigured-p1-browser",
    },
    trace: "on",
    screenshot: "only-on-failure",
  },
});
