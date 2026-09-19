import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    environment: "jsdom",
    // Playwright specs run via `make test-e2e`, not vitest.
    exclude: ["**/node_modules/**", "**/dist/**", "e2e/**"],
  },
});
