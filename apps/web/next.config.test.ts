import { afterEach, expect, test, vi } from "vitest";

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules(); });

test("default transport uses loopback and has no rewrite bypass", async () => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", undefined);
  const { default: config } = await import("./next.config");
  const { configuredApiOrigin } = await import("./lib/server-api-proxy");
  expect(configuredApiOrigin()).toBe("http://127.0.0.1:8000");
  expect(config.rewrites).toBeUndefined();
});

test("explicit API origin is preserved", async () => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8010/api/v1/");
  const { default: config } = await import("./next.config");
  const { configuredApiOrigin } = await import("./lib/server-api-proxy");
  expect(configuredApiOrigin()).toBe("http://127.0.0.1:8010");
  expect(config.rewrites).toBeUndefined();
});

test("malformed configuration gives actionable error", async () => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "/api/v1");
  await expect(import("./next.config")).rejects.toThrow(/absolute http\(s\) URL ending in \/api\/v1/);
});
