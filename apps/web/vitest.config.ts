import { defineConfig } from "vitest/config";

export default defineConfig({
  esbuild: { jsx: "automatic" },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./lib/test-setup.ts"],
    // Playwright specs run via `make test-e2e`, not vitest.
    exclude: ["**/node_modules/**", "**/dist/**", "e2e/**"],
  },
});
