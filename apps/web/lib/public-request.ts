/** Adapt Next's internal request URL to the fixed public origin behind TLS ingress.
 * Ingress must overwrite Host/X-Forwarded-Host/X-Forwarded-Proto and hide the backend.
 * Headers are checked against configuration; they never select an origin or issuer.
 */
import { browserAuthConfig, browserAuthEnabled } from "./auth/config";

function refused(status: 403 | 503): Response {
  return Response.json({ status, code: status === 403 ? "request_origin_rejected" : "authentication_unavailable",
    title: status === 403 ? "Request rejected" : "Authentication unavailable",
    detail: "The request could not be completed." }, { status,
    headers: { "Cache-Control": "private, no-store", "Content-Type": "application/problem+json" } });
}

function matchesHost(value: string | null, origin: URL): boolean {
  if (!value || /[\s,/@\\?#]/.test(value)) return false;
  try { return new URL("https://" + value).origin === origin.origin; }
  catch { return false; }
}

export async function withPublicOrigin(request: Request, handler: (request: Request) => Promise<Response>,
  env: Readonly<Record<string, string | undefined>> = process.env): Promise<Response> {
  try {
    if (browserAuthEnabled(env)) {
      const origin = new URL(browserAuthConfig(env).origin);
      if (!matchesHost(request.headers.get("host"), origin)
        || !matchesHost(request.headers.get("x-forwarded-host"), origin)
        || request.headers.get("x-forwarded-proto") !== "https") return refused(403);
      const incoming = new URL(request.url);
      // Assign path/query independently so // paths cannot select another authority.
      const canonical = new URL(origin);
      canonical.pathname = incoming.pathname;
      canonical.search = incoming.search;
      const init: RequestInit & { duplex?: "half" } = {
        method: request.method, headers: request.headers, signal: request.signal,
      };
      if (request.body !== null) { init.body = request.body; init.duplex = "half"; }
      request = new Request(canonical, init);
    }
    return await handler(request);
  } catch { return refused(503); }
}
