import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./e2e",
  testIgnore: ["**/live/**", "**/p0/**", "**/investigation/**", "**/verified-local/**"],
  use: { baseURL: "http://localhost:3000" },
});
