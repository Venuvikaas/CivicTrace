// @vitest-environment node
import { afterEach, expect, test, vi } from "vitest";
import { configuredApiOrigin } from "./api-origin";

afterEach(() => vi.unstubAllEnvs());
test("server-only API configuration wins and remains a runtime setting", () => {
  vi.stubEnv("CIVICTRACE_BROWSER_AUTH", "disabled");
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://legacy.test/api/v1");
  vi.stubEnv("CIVICTRACE_API_BASE_URL", "https://private.test/api/v1");
  expect(configuredApiOrigin()).toBe("https://private.test");
  vi.stubEnv("CIVICTRACE_API_BASE_URL", "https://changed.test/api/v1");
  expect(configuredApiOrigin()).toBe("https://changed.test");
});
test("browser sessions require an explicit API target", () => {
  vi.stubEnv("CIVICTRACE_BROWSER_AUTH", "oidc");
  vi.stubEnv("CIVICTRACE_API_BASE_URL", undefined);
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", undefined);
  expect(() => configuredApiOrigin()).toThrow(/explicit base/);
});
test("browser tokens require TLS outside loopback", () => {
  vi.stubEnv("CIVICTRACE_BROWSER_AUTH", "oidc");
  vi.stubEnv("CIVICTRACE_API_BASE_URL", "http://api.internal/api/v1");
  expect(() => configuredApiOrigin()).toThrow(/TLS outside loopback/);
  vi.stubEnv("CIVICTRACE_API_BASE_URL", "https://api.internal/api/v1");
  expect(configuredApiOrigin()).toBe("https://api.internal");
});
test("invalid configured upstream credentials are never echoed", () => {
  vi.stubEnv("CIVICTRACE_API_BASE_URL", "https://user:synthetic-secret@private.test/api/v1");
  expect(() => configuredApiOrigin()).toThrow(/without credentials/);
  try { configuredApiOrigin(); }
  catch (error) { expect(String(error)).not.toContain("synthetic-secret"); }
});
