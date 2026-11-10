/** Fixed-origin API transport. Authentication/authorization remain backend decisions. */
import { browserAuthEnabled } from "./auth/config";
import { configuredApiOrigin } from "./auth/api-origin";
export { configuredApiOrigin } from "./auth/api-origin";
const requestHeaders = new Set([
  "accept", "accept-language", "authorization", "content-type", "if-match",
  "if-none-match", "range", "if-range", "x-correlation-id",
]);

function unavailable(): Response {
  return Response.json({ type: "https://civictrace.example/problems/api_unavailable",
    title: "API Unavailable", code: "api_unavailable", detail: "The API is unavailable.", status: 503 }, {
    status: 503, headers: { "Cache-Control": "private, no-store", "Content-Type": "application/problem+json" },
  });
}

export async function forwardApiRequest(request: Request): Promise<Response> {
  try {
    const incoming = new URL(request.url);
    if (!incoming.pathname.startsWith("/api/v1/")) return new Response(null, { status: 404 });
    const target = new URL(incoming.pathname + incoming.search, configuredApiOrigin());
    const headers = new Headers();
    for (const [name, value] of request.headers) {
      const development = process.env.NODE_ENV !== "production"
        && (name === "x-test-issuer" || name === "x-test-subject");
      if (requestHeaders.has(name) || development) headers.set(name, value);
    }
    if (process.env.NODE_ENV === "production"
      && /^Bearer\s+fake:/i.test(headers.get("authorization") ?? "")) headers.delete("authorization");
    let browserAuth: import("./auth/browser").BrowserAuth | undefined;
    if (browserAuthEnabled()) {
      const { runtimeAuth } = await import("./auth/browser");
      browserAuth = await runtimeAuth();
      const token = await browserAuth.authorizeApi(request);
      if (token instanceof Response) return token;
      // The browser cannot select another identity by supplying an Authorization header.
      headers.set("authorization", `Bearer ${token}`);
    }
    const init: RequestInit & { duplex?: "half" } = {
      method: request.method, headers, redirect: "manual", cache: "no-store",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(120_000)]),
    };
    if (request.method !== "GET" && request.method !== "HEAD" && request.body) {
      init.body = request.body;
      init.duplex = "half";
    }
    const upstream = await fetch(target, init);
    const responseHeaders = new Headers(upstream.headers);
    // Native fetch decodes compressed responses. Never forward stale framing.
    for (const name of ["connection", "transfer-encoding", "content-length", "content-encoding", "set-cookie"]) {
      responseHeaders.delete(name);
    }
    responseHeaders.set("cache-control", "private, no-store");
    const response = new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
    if (browserAuth && upstream.status === 401) await browserAuth.upstreamDenied(request, response);
    return response;
  } catch {
    return unavailable(); // No URL, token, raw exception, or sensitive claims in errors/logs.
  }
}
