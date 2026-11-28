/** Test-only HTTPS adapter around the actual auth handlers and API proxy.
 * It does not exercise Next.js routing, browser automation or a deployment ingress.
 */
import { readFileSync } from "node:fs";
import { createServer } from "node:https";
import { Readable } from "node:stream";
import { handleAuth } from "../lib/auth/browser";
import { browserAuthConfig } from "../lib/auth/config";
import { connectRedis } from "../lib/auth/store";
import { forwardApiRequest } from "../lib/server-api-proxy";

interface FixtureConfig { env: Record<string, string>; port: number; cert: string; key: string }
const config: FixtureConfig = JSON.parse(readFileSync(process.argv[2], "utf8"));
const allowed = new Set(["CIVICTRACE_BROWSER_AUTH", "CIVICTRACE_APP_ORIGIN", "CIVICTRACE_OIDC_ISSUER",
  "CIVICTRACE_OIDC_CLIENT_ID", "CIVICTRACE_OIDC_CLIENT_SECRET", "CIVICTRACE_OIDC_API_AUDIENCE",
  "CIVICTRACE_SESSION_REDIS_URL", "CIVICTRACE_SESSION_ENCRYPTION_KEY", "CIVICTRACE_API_BASE_URL"]);
for (const [key, value] of Object.entries(config.env)) {
  if (!allowed.has(key)) throw new Error("Unexpected fixture setting.");
  process.env[key] = value;
}
if (process.argv[3] === "--redis-probe") {
  try { await connectRedis(browserAuthConfig()); console.log('{"connected":true}'); process.exit(0); }
  catch { console.log('{"connected":false}'); process.exit(1); }
}
const origin = browserAuthConfig().origin;
const server = createServer({ cert: readFileSync(config.cert), key: readFileSync(config.key) }, async (req, res) => {
  try {
    const url = new URL(req.url || "/", origin);
    const headers = new Headers();
    for (const [key, value] of Object.entries(req.headers)) {
      if (value !== undefined) headers.set(key, Array.isArray(value) ? value.join(", ") : value);
    }
    const init: RequestInit & { duplex?: "half" } = { method: req.method, headers };
    if (req.method !== "GET" && req.method !== "HEAD") {
      init.body = Readable.toWeb(req) as ReadableStream<Uint8Array>;
      init.duplex = "half";
    }
    const request = new Request(url, init);
    const actions = { "/auth/login": "login", "/auth/callback": "callback", "/auth/session": "status", "/auth/logout": "logout" } as const;
    const action = actions[url.pathname as keyof typeof actions];
    const response = url.pathname === "/__fixture/ready" ? Response.json({ ready: true })
      : action ? await handleAuth(request, action)
      : url.pathname.startsWith("/api/v1/") ? await forwardApiRequest(request)
      : new Response(null, { status: 404 });
    res.statusCode = response.status;
    for (const [key, value] of response.headers) if (key !== "set-cookie") res.setHeader(key, value);
    const cookies = response.headers.getSetCookie();
    if (cookies.length) res.setHeader("set-cookie", cookies);
    if (response.body) {
      const reader = response.body.getReader();
      try { for (;;) { const item = await reader.read(); if (item.done) break; res.write(item.value); } }
      finally { reader.releaseLock(); }
    }
    res.end();
  } catch { res.writeHead(503, { "content-type": "application/json" }); res.end('{"code":"fixture_unavailable"}'); }
});
server.listen(config.port, "127.0.0.1", () => console.log('{"ready":true}'));
