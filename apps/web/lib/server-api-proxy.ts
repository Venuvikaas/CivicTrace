/** Fixed-origin API transport. Authentication/authorization remain backend decisions. */
const requestHeaders = new Set([
  "accept", "accept-language", "authorization", "content-type", "if-match",
  "if-none-match", "range", "if-range", "x-correlation-id",
]);

export function configuredApiOrigin(): string {
  try {
    const configured = new URL(process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1");
    if (!['http:', 'https:'].includes(configured.protocol)
      || configured.pathname.replace(/\/+$/, "") !== "/api/v1"
      || configured.username || configured.password || configured.search || configured.hash) {
      throw new Error("invalid API base");
    }
    return configured.origin;
  } catch {
    throw new Error("NEXT_PUBLIC_API_BASE_URL must be an absolute http(s) URL ending in /api/v1, without credentials, a query, or a fragment.");
  }
}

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
    return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
  } catch {
    return unavailable(); // No URL, token, raw exception, or sensitive claims in errors/logs.
  }
}
