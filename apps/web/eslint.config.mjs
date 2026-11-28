import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";

export default defineConfig([
  ...nextVitals,
  ...nextTypescript,
  globalIgnores([
    "**/node_modules/**",
    ".next/**",
    "out/**",
    "build/**",
    "dist/**",
    "coverage/**",
    "test-results/**",
    "playwright-report/**",
    "blob-report/**",
    "next-env.d.ts",
    "**/*.tsbuildinfo",
    "**/fixtures/**",
    "**/var/**",
    "**/runtime/**",
    "**/.cache/**",
    "**/.env",
    "**/.env.*",
    "**/secrets/**",
    "**/.secrets/**",
    "**/*.db",
    "**/*.sqlite",
    "**/*.sqlite3",
    "**/*.pem",
    "**/*.key",
  ]),
]);
