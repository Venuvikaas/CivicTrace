import type { NextConfig } from "next";

// Same-origin API proxy (T1): browser requests to /api/v1/* are rewritten
// to the backend so no backend CORS middleware is required. Server
// components keep using NEXT_PUBLIC_API_BASE_URL directly.
const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8000/api/v1";
let apiUrl: URL;
try {
  apiUrl = new URL(apiBase);
  if (
    !["http:", "https:"].includes(apiUrl.protocol)
    || apiUrl.pathname.replace(/\/+$/, "") !== "/api/v1"
    || apiUrl.search || apiUrl.hash || apiUrl.username || apiUrl.password
  ) {
    throw new Error("invalid API base");
  }
} catch {
  throw new Error(
    "NEXT_PUBLIC_API_BASE_URL must be an absolute http(s) URL ending in /api/v1, "
    + "without credentials, a query, or a fragment. For localhost use http://127.0.0.1:8000/api/v1.",
  );
}
const apiOrigin = apiUrl.origin;

const config: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` }];
  },
};
export default config;
