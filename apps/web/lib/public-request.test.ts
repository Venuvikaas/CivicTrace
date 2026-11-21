// @vitest-environment node
import { randomBytes } from "node:crypto";
import { expect, test, vi } from "vitest";
import { withPublicOrigin } from "./public-request";

function environment(): Record<string, string> {
  return { CIVICTRACE_BROWSER_AUTH: "oidc", CIVICTRACE_APP_ORIGIN: "https://civictrace.test",
    CIVICTRACE_OIDC_ISSUER: "https://issuer.test", CIVICTRACE_OIDC_CLIENT_ID: "fixture-web",
    CIVICTRACE_OIDC_CLIENT_SECRET: "test-only-client-secret", CIVICTRACE_OIDC_API_AUDIENCE: "fixture-api",
    CIVICTRACE_SESSION_REDIS_URL: "rediss://redis.test", CIVICTRACE_SESSION_ENCRYPTION_KEY: randomBytes(32).toString("base64url") };
}
function incoming(headers: Record<string, string> = {}, suffix = "/auth/callback?code=fixture&state=opaque") {
  return new Request("https://127.0.0.1:39111" + suffix, { headers: {
    host: "civictrace.test", "x-forwarded-host": "civictrace.test", "x-forwarded-proto": "https", ...headers } });
}

test("the public origin comes from configuration while callback path and query survive", async () => {
  const handler = vi.fn(async (request: Request) => Response.json({ url: request.url }));
  const result = await withPublicOrigin(incoming(), handler, environment());
  expect(await result.json()).toEqual({ url: "https://civictrace.test/auth/callback?code=fixture&state=opaque" });
});
const attacks: Record<string, string>[] = [
  { host: "foreign.test" }, { host: "civictrace.test@foreign.test" }, { host: "civictrace.test/ignored" },
  { host: "civictrace.test,foreign.test" }, { host: "" }, { "x-forwarded-host": "foreign.test" },
  { "x-forwarded-host": "" }, { "x-forwarded-proto": "http" },
  { "x-forwarded-proto": "https,http" }, { "x-forwarded-proto": "" },
];
test.each(attacks)("inconsistent ingress metadata refuses before the handler: %j", async headers => {
  const handler = vi.fn();
  const result = await withPublicOrigin(incoming(headers), handler, environment());
  expect(result.status).toBe(403);
  expect(handler).not.toHaveBeenCalled();
});
test("valid authority case/default port are normalized without trusting other forwarded headers", async () => {
  const handler = vi.fn(async (request: Request) => Response.json({ url: request.url }));
  const result = await withPublicOrigin(incoming({ host: "CIVICTRACE.TEST:443", "x-forwarded-host": "civictrace.test:443",
    forwarded: "host=foreign.test;proto=http", "x-forwarded-port": "39111" }, "//foreign.test/api/v1/probe"), handler, environment());
  expect((await result.json()).url).toBe("https://civictrace.test//foreign.test/api/v1/probe");
});
test("binary request streams, method, origin and cancellation signal survive adaptation", async () => {
  const controller = new AbortController();
  const bytes = new Uint8Array([0, 255, 1, 200]);
  const request = new Request(incoming({}, "/api/v1/upload").url, { method: "POST", body: bytes,
    headers: { host: "civictrace.test", "x-forwarded-host": "civictrace.test", "x-forwarded-proto": "https",
      origin: "https://civictrace.test", "x-civictrace-csrf": "proof" }, signal: controller.signal });
  const handler = async (adapted: Request) => {
    expect(adapted.method).toBe("POST");
    expect(adapted.headers.get("origin")).toBe("https://civictrace.test");
    expect(new Uint8Array(await adapted.arrayBuffer())).toEqual(bytes);
    controller.abort();
    expect(adapted.signal.aborted).toBe(true);
    return new Response(null, { status: 204 });
  };
  expect((await withPublicOrigin(request, handler, environment())).status).toBe(204);
});
test("disabled browser auth preserves the original development request", async () => {
  const request = new Request("http://127.0.0.1:3000/api/v1/cases");
  const handler = vi.fn(async (adapted: Request) => { expect(adapted).toBe(request); return new Response(); });
  expect((await withPublicOrigin(request, handler, { CIVICTRACE_BROWSER_AUTH: "disabled" })).status).toBe(200);
});
test("configuration and downstream errors are sanitized", async () => {
  const result = await withPublicOrigin(incoming(), vi.fn(), { ...environment(), CIVICTRACE_OIDC_CLIENT_SECRET: "" });
  expect(result.status).toBe(503);
  expect(await result.text()).not.toContain("rediss:");
});
