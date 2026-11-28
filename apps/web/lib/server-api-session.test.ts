// @vitest-environment node
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { forwardApiRequest } from "./server-api-proxy";
import { runtimeAuth, type BrowserAuth } from "./auth/browser";

vi.mock("./auth/browser", () => ({ runtimeAuth: vi.fn() }));
const authorizeApi = vi.fn();
const upstreamDenied = vi.fn();
beforeEach(() => {
  vi.stubEnv("CIVICTRACE_BROWSER_AUTH", "oidc");
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "http://127.0.0.1:8000/api/v1");
  vi.mocked(runtimeAuth).mockResolvedValue({ authorizeApi, upstreamDenied } as unknown as BrowserAuth);
});
afterEach(() => { vi.resetAllMocks(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

test("cookie sessions select server credentials and strip all browser credential/cookie metadata", async () => {
  authorizeApi.mockResolvedValue("server-token");
  const fetcher = vi.fn(async () => Response.json({ ok: true }));
  vi.stubGlobal("fetch", fetcher);
  const result = await forwardApiRequest(new Request("https://civictrace.test/api/v1/cases", {
    headers: { authorization: "Bearer attacker-token", cookie: "opaque-cookie", "x-civictrace-csrf": "csrf", "x-operations": "yes" },
  }));
  expect(result.status).toBe(200);
  const headers = new Headers((fetcher.mock.calls[0] as unknown as [URL, RequestInit])[1].headers);
  expect(headers.get("authorization")).toBe("Bearer server-token");
  expect(headers.has("cookie")).toBe(false); expect(headers.has("x-civictrace-csrf")).toBe(false);
  expect(headers.has("x-operations")).toBe(false);
});
test.each([401, 403])("session denial %s stops before forwarding any body", async status => {
  authorizeApi.mockResolvedValue(Response.json({ code: "denied" }, { status }));
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  const result = await forwardApiRequest(new Request("https://civictrace.test/api/v1/cases", { method: "POST", body: "sensitive-request" }));
  expect(result.status).toBe(status); expect(fetcher).not.toHaveBeenCalled();
});
test("an unavailable session store cannot fall back to a supplied bearer", async () => {
  authorizeApi.mockRejectedValue(new Error("redis-credential-must-not-echo"));
  const fetcher = vi.fn(); vi.stubGlobal("fetch", fetcher);
  const result = await forwardApiRequest(new Request("https://civictrace.test/api/v1/cases", { headers: { authorization: "Bearer client-token" } }));
  expect(result.status).toBe(503); expect(await result.text()).not.toContain("redis-credential");
  expect(fetcher).not.toHaveBeenCalled();
});
test.each([401, 403])("upstream %s is preserved and only 401 revokes a browser session", async status => {
  authorizeApi.mockResolvedValue("server-token");
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ code: "denied" }, { status })));
  const result = await forwardApiRequest(new Request("https://civictrace.test/api/v1/cases"));
  expect(result.status).toBe(status);
  expect(upstreamDenied).toHaveBeenCalledTimes(status === 401 ? 1 : 0);
});
