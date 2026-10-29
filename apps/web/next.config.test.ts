import { afterEach, expect, test, vi } from "vitest";

afterEach(() => { vi.unstubAllEnvs(); vi.resetModules(); });

test("default rewrite uses loopback without a workspace seed", async () => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", undefined);
  const { default: config } = await import("./next.config");
  expect(await config.rewrites!()).toEqual([
    { source: "/api/v1/:path*", destination: "http://127.0.0.1:8000/api/v1/:path*" },
  ]);
});

test("explicit API origin is preserved", async () => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8010/api/v1/");
  const { default: config } = await import("./next.config");
  expect(await config.rewrites!()).toEqual([
    { source: "/api/v1/:path*", destination: "http://127.0.0.1:8010/api/v1/:path*" },
  ]);
});

test("malformed configuration gives actionable error", async () => {
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "/api/v1");
  await expect(import("./next.config")).rejects.toThrow(/absolute http\(s\) URL ending in \/api\/v1/);
});
