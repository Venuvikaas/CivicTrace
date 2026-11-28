import { browserAuthEnabled } from "./config";

/** Runtime-only upstream origin; public legacy configuration remains supported. */
export function configuredApiOrigin(): string {
  try {
    const value = process.env.CIVICTRACE_API_BASE_URL ?? process.env.NEXT_PUBLIC_API_BASE_URL;
    if (browserAuthEnabled() && !value) throw new Error("Explicit API base required for browser sessions");
    const configured = new URL(value ?? "http://127.0.0.1:8000/api/v1");
    if (!['http:', 'https:'].includes(configured.protocol)
      || configured.pathname.replace(/\/+$/, "") !== "/api/v1"
      || configured.username || configured.password || configured.search || configured.hash) throw new Error("Invalid API base");
    if (browserAuthEnabled() && configured.protocol !== "https:"
      && !["127.0.0.1", "localhost", "[::1]"].includes(configured.hostname)) throw new Error("API tokens require TLS outside loopback");
    return configured.origin;
  } catch {
    throw new Error("CIVICTRACE_API_BASE_URL (or legacy NEXT_PUBLIC_API_BASE_URL) must be an absolute http(s) URL ending in /api/v1, without credentials, a query, or a fragment. Browser sessions require an explicit base and TLS outside loopback.");
  }
}
