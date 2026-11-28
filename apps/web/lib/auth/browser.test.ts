// @vitest-environment node
import { randomBytes } from "node:crypto";
import { afterEach, describe, expect, test, vi } from "vitest";
import { BrowserAuth, CSRF_COOKIE, CSRF_HEADER, LOGIN_COOKIE, SESSION_COOKIE, handleAuth, safeReturnTo } from "./browser";
import { browserAuthConfig, type BrowserAuthConfig } from "./config";
import type { LoginRecord } from "./oidc";
import { AuthStore, type AtomicStore } from "./store";

afterEach(() => { vi.unstubAllEnvs(); });

export function config(): BrowserAuthConfig {
  return { origin: "https://civictrace.test", issuer: "https://issuer.test", clientId: "web-client",
    clientSecret: "synthetic-client-secret", apiAudience: "civictrace-api", scopes: "openid profile email",
    idTokenAlgorithm: "RS256", redisUrl: "rediss://redis.test:6379", encryptionKey: randomBytes(32) };
}

class MemoryRaw implements AtomicStore {
  values = new Map<string, string>();
  async put(key: string, value: string) { this.values.set(key, value); }
  async get(key: string) { return this.values.get(key) ?? null; }
  async take(key: string) { const value = this.values.get(key) ?? null; this.values.delete(key); return value; }
  async delete(key: string) { this.values.delete(key); }
}

function harness() {
  const settings = config();
  const raw = new MemoryRaw();
  const store = new AuthStore(raw, settings);
  let now = Math.floor(Date.now() / 1000);
  const records: LoginRecord[] = [];
  const exchange = vi.fn(async () => ({ accessToken: "synthetic-oauth-access-secret", subject: "reviewer-1", displayName: "Reviewer", expiresAt: now + 120 }));
  const auth = new BrowserAuth(settings, store, {
    async authorization(record) { records.push(record); return settings.issuer + "/authorize?state=" + record.state; }, exchange,
  }, () => now);
  return { settings, raw, store, records, exchange, auth, advance: (seconds: number) => { now += seconds; } };
}

function cookies(response: Response): string {
  return response.headers.getSetCookie().filter(x => !x.includes("Max-Age=0;")).map(x => x.split(";")[0]).join("; ");
}
function mutation(h: ReturnType<typeof harness>, path: string, jar = "", headers: Record<string, string> = {}, body = "") {
  return new Request(h.settings.origin + path, { method: "POST", headers: {
    origin: h.settings.origin, cookie: jar, "content-type": "application/x-www-form-urlencoded", ...headers,
  }, body });
}
async function begin(h: ReturnType<typeof harness>) {
  const response = await h.auth.login(mutation(h, "/auth/login", "", {}, "returnTo=%2Fcases%3Fview%3Dmine"));
  expect(response.status).toBe(303);
  return { response, jar: cookies(response), record: h.records.at(-1)! };
}
async function signedIn(h: ReturnType<typeof harness>, priorJar = "") {
  const started = await begin(h);
  const response = await h.auth.callback(new Request(h.settings.origin + "/auth/callback?code=fixture&state=" + started.record.state,
    { headers: { cookie: [started.jar, priorJar].filter(Boolean).join("; ") } }));
  expect(response.status).toBe(303);
  expect(response.headers.get("location")).toBe(h.settings.origin + "/cases?view=mine");
  return { response, jar: cookies(response), csrf: cookies(response).split("; ").find(x => x.startsWith(CSRF_COOKIE + "="))!.split("=")[1] };
}

describe("opaque shared browser sessions", () => {
  test.each([4, 8, 12, 13, 14, 15])("rejects an otherwise valid record with a truncated %i-byte GCM tag", async length => {
    const h = harness();
    await h.store.put("session", "truncated-tag", { subject: "synthetic-reviewer" }, 120);
    const [key, record] = Array.from(h.raw.values.entries())[0];
    const [iv, tag, ciphertext] = record.split(".");
    const truncated = Buffer.from(tag, "base64url").subarray(0, length).toString("base64url");
    h.raw.values.set(key, [iv, truncated, ciphertext].join("."));
    expect(await h.store.get("session", "truncated-tag")).toBeNull();
    expect(h.raw.values.has(key)).toBe(false);
  });

  test("tokens stay server-side, cookies are secured and public status is private", async () => {
    const h = harness();
    const logged = await signedIn(h);
    expect(logged.jar).not.toContain("synthetic-oauth-access-secret");
    for (const value of h.raw.values.values()) expect(value).not.toContain("synthetic-oauth-access-secret");
    for (const value of logged.response.headers.getSetCookie()) {
      expect(value).toContain("Secure"); expect(value).toContain("Path=/"); expect(value).not.toContain("Domain=");
      if (!value.startsWith(CSRF_COOKIE)) expect(value).toContain("HttpOnly");
    }
    const status = await h.auth.status(new Request(h.settings.origin + "/auth/session", { headers: { cookie: logged.jar } }));
    expect(status.status).toBe(200);
    expect(status.headers.get("cache-control")).toBe("private, no-store");
    const body = await status.text();
    expect(body).toContain("Reviewer"); expect(body).not.toContain("accessToken"); expect(body).not.toContain(logged.csrf);
  });

  test("login is a same-origin POST and form bodies are bounded", async () => {
    const h = harness();
    expect((await h.auth.login(new Request(h.settings.origin + "/auth/login"))).status).toBe(405);
    expect((await h.auth.login(mutation(h, "/auth/login", "", { origin: "https://attacker.test" }))).status).toBe(403);
    expect((await h.auth.login(mutation(h, "/auth/login", "", { "sec-fetch-site": "cross-site" }))).status).toBe(403);
    expect((await h.auth.login(mutation(h, "/auth/login", "", {}, "x=" + "a".repeat(4096)))).status).toBe(400);
    expect(h.records).toHaveLength(0);
  });

  test.each(["wrong-state", "duplicate-state", "duplicate-code", "missing-code"])("callback rejects %s before exchange and consumes the attempt", async attack => {
    const h = harness(); const started = await begin(h);
    const url = new URL(h.settings.origin + "/auth/callback");
    url.searchParams.set("code", "fixture"); url.searchParams.set("state", started.record.state);
    if (attack === "wrong-state") url.searchParams.set("state", randomBytes(32).toString("base64url"));
    if (attack === "duplicate-state") url.searchParams.append("state", started.record.state);
    if (attack === "duplicate-code") url.searchParams.append("code", "other");
    if (attack === "missing-code") url.searchParams.delete("code");
    const response = await h.auth.callback(new Request(url, { headers: { cookie: started.jar } }));
    expect(response.headers.get("location")).toContain("error=sign_in_failed");
    expect(h.exchange).not.toHaveBeenCalled();
    expect(await h.store.get("login", started.jar.split("=")[1])).toBeNull();
  });

  test("a callback can be exchanged once; expired attempts fail", async () => {
    const h = harness(); const started = await begin(h);
    const url = h.settings.origin + "/auth/callback?code=fixture&state=" + started.record.state;
    await h.auth.callback(new Request(url, { headers: { cookie: started.jar } }));
    const replay = await h.auth.callback(new Request(url, { headers: { cookie: started.jar } }));
    expect(replay.headers.get("location")).toContain("sign_in_failed");
    expect(h.exchange).toHaveBeenCalledTimes(1);
    const next = await begin(h); h.advance(301);
    await h.auth.callback(new Request(h.settings.origin + "/auth/callback?code=fixture&state=" + next.record.state, { headers: { cookie: next.jar } }));
    expect(h.exchange).toHaveBeenCalledTimes(1);
  });

  test("racing callbacks consume one shared attempt", async () => {
    const h = harness(); const started = await begin(h);
    const url = h.settings.origin + "/auth/callback?code=fixture&state=" + started.record.state;
    await Promise.all([0, 1].map(() => h.auth.callback(new Request(url, { headers: { cookie: started.jar } }))));
    expect(h.exchange).toHaveBeenCalledTimes(1);
  });

  test("an unauthenticated response cannot erase an in-progress login cookie", async () => {
    const h = harness(); const started = await begin(h);
    const status = await h.auth.status(new Request(h.settings.origin + "/auth/session", { headers: { cookie: started.jar } }));
    expect(status.status).toBe(401);
    expect(status.headers.getSetCookie().some(value => value.startsWith(LOGIN_COOKIE + "="))).toBe(false);
    const callback = await h.auth.callback(new Request(h.settings.origin + "/auth/callback?code=fixture&state=" + started.record.state,
      { headers: { cookie: started.jar } }));
    expect(callback.headers.get("location")).toBe(h.settings.origin + "/cases?view=mine");
    expect(h.exchange).toHaveBeenCalledTimes(1);
  });

  test("session IDs rotate and old cookies are revoked on logout", async () => {
    const h = harness(); const first = await signedIn(h); const second = await signedIn(h, first.jar);
    expect(first.jar).not.toBe(second.jar);
    const request = (jar: string) => new Request(h.settings.origin + "/api/v1/cases", { headers: { cookie: jar } });
    expect((await h.auth.authorizeApi(request(first.jar)) as Response).status).toBe(401);
    expect(await h.auth.authorizeApi(request(second.jar))).toBe("synthetic-oauth-access-secret");
    expect((await h.auth.logout(mutation(h, "/auth/logout", second.jar))).status).toBe(403);
    const out = await h.auth.logout(mutation(h, "/auth/logout", second.jar, { [CSRF_HEADER]: second.csrf }));
    expect(out.status).toBe(303);
    expect((await h.auth.authorizeApi(request(second.jar)) as Response).status).toBe(401);
  });

  test("expired, duplicate and forged session cookies cannot authenticate", async () => {
    const h = harness(); const logged = await signedIn(h);
    const request = (jar: string) => new Request(h.settings.origin + "/api/v1/cases", { headers: { cookie: jar, authorization: "Bearer attacker-selected" } });
    expect((await h.auth.authorizeApi(request(logged.jar + "; " + logged.jar)) as Response).status).toBe(401);
    expect((await h.auth.authorizeApi(request(SESSION_COOKIE + "=" + randomBytes(32).toString("base64url"))) as Response).status).toBe(401);
    h.advance(121);
    expect((await h.auth.authorizeApi(request(logged.jar)) as Response).status).toBe(401);
  });

  test.each(["missing", "wrong", "cross-origin", "cross-site"])("browser mutation rejects %s CSRF proof", async attack => {
    const h = harness(); const logged = await signedIn(h);
    const headers: Record<string, string> = { [CSRF_HEADER]: logged.csrf };
    if (attack === "missing") delete headers[CSRF_HEADER];
    if (attack === "wrong") headers[CSRF_HEADER] = randomBytes(32).toString("base64url");
    if (attack === "cross-origin") headers.origin = "https://attacker.test";
    if (attack === "cross-site") headers["sec-fetch-site"] = "cross-site";
    expect((await h.auth.authorizeApi(mutation(h, "/api/v1/cases", logged.jar, headers)) as Response).status).toBe(403);
    expect(await h.auth.authorizeApi(mutation(h, "/api/v1/cases", logged.jar, { [CSRF_HEADER]: logged.csrf }))).toBe("synthetic-oauth-access-secret");
  });

  test("upstream authentication denial revokes the session", async () => {
    const h = harness(); const logged = await signedIn(h);
    const request = new Request(h.settings.origin + "/api/v1/cases", { headers: { cookie: logged.jar } });
    const denied = new Response(null, { status: 401 });
    await h.auth.upstreamDenied(request, denied);
    expect(denied.headers.getSetCookie().every(x => x.includes("Max-Age=0"))).toBe(true);
    expect((await h.auth.authorizeApi(request) as Response).status).toBe(401);
  });

  test("encrypted records cannot be moved to another session key", async () => {
    const h = harness(); await signedIn(h);
    const [entry] = [...h.raw.values.entries()].filter(([key]) => key.includes(":session:"));
    const newId = randomBytes(32).toString("base64url");
    await h.store.put("session", newId, { fixture: true }, 120);
    const target = [...h.raw.values.keys()].find(key => key.includes(":session:") && key !== entry[0])!;
    h.raw.values.set(target, entry[1]);
    expect(await h.store.get("session", newId)).toBeNull();
  });
});

test.each(["//attacker.test", "https://attacker.test", "/\\attacker.test", "/%2fattacker.test", "/auth/callback", "/login"])("return location %s stays local", value => {
  expect(safeReturnTo(value, "https://civictrace.test")).toBe("/cases");
});

test("configuration and unavailable authentication fail closed without secret output", async () => {
  vi.stubEnv("CIVICTRACE_BROWSER_AUTH", "oidc");
  vi.stubEnv("CIVICTRACE_OIDC_CLIENT_SECRET", "synthetic-secret-must-not-echo");
  expect(() => browserAuthConfig()).toThrow();
  const response = await handleAuth(new Request("https://civictrace.test/auth/session"), "status");
  expect(response.status).toBe(503); expect(await response.text()).not.toContain("synthetic-secret-must-not-echo");
});
