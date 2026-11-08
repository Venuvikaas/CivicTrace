// @vitest-environment node
import { afterEach, expect, test, vi } from "vitest";
import { forwardApiRequest } from "./server-api-proxy";

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

test("production transport strips fake credentials, development and hop-by-hop headers", async () => {
  vi.stubEnv("NODE_ENV", "production");
  const fetcher = vi.fn(async () => Response.json({ ok: true }));
  vi.stubGlobal("fetch", fetcher);
  const result = await forwardApiRequest(new Request("http://localhost/api/v1/cases?workspace_id=ws", {
    headers: { "X-Test-Issuer": "dev", "X-Test-Subject": "admin", Authorization: "Bearer fake:dev:admin", "X-Operations": "true" },
  }));
  expect(result.status).toBe(200);
  const headers = new Headers((fetcher.mock.calls[0] as unknown as [URL, RequestInit])[1].headers);
  expect([...headers.keys()]).not.toContain("x-test-subject");
  expect(headers.has("x-test-issuer")).toBe(false);
  expect(headers.has("authorization")).toBe(false);
  expect(headers.has("x-operations")).toBe(false);
});

test.each([401, 403, 404, 422])("upstream HTTP %s is preserved, never empty success", async (status) => {
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ code: "denied" }, { status })));
  const result = await forwardApiRequest(new Request("http://localhost/api/v1/claims/id"));
  expect(result.status).toBe(status);
  expect(await result.json()).toEqual({ code: "denied" });
});

test("development forwards explicit identities; real bearers and stream bodies reach only configured origin", async () => {
  vi.stubEnv("NODE_ENV", "development");
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/api/v1");
  let seenUrl = "";
  let seenHeaders = new Headers();
  let seenBody = "";
  vi.stubGlobal("fetch", vi.fn(async (url: URL, init: RequestInit) => {
    seenUrl = String(url);
    seenHeaders = new Headers(init.headers);
    seenBody = await new Response(init.body).text();
    return new Response(new Uint8Array([80, 75]), { headers: { "content-disposition": "attachment; filename=package.zip" } });
  }));
  const result = await forwardApiRequest(new Request("http://localhost/api/v1/exports/verify?workspace_id=ws", {
    method: "POST", headers: { "x-test-subject": "local", Authorization: "Bearer transport-fixture" }, body: "actual-bytes",
  }));
  expect(seenUrl).toBe("http://127.0.0.1:8000/api/v1/exports/verify?workspace_id=ws");
  expect(seenHeaders.get("x-test-subject")).toBe("local");
  expect(seenHeaders.get("authorization")).toBe("Bearer transport-fixture");
  expect(seenBody).toBe("actual-bytes");
  expect(new Uint8Array(await result.arrayBuffer())).toEqual(new Uint8Array([80, 75]));
  expect(result.headers.get("content-disposition")).toContain("package.zip");
  expect(result.headers.get("cache-control")).toBe("private, no-store");
});

test("network/configuration failures never echo secrets", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => { throw new Error("secret-token-value"); }));
  const result = await forwardApiRequest(new Request("http://localhost/api/v1/cases"));
  expect(result.status).toBe(503);
  expect(await result.text()).not.toContain("secret-token-value");
});
