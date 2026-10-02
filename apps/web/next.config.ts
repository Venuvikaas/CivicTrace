import type { NextConfig } from "next";

// Same-origin API proxy (T1): browser requests to /api/v1/* are rewritten
// to the backend so no backend CORS middleware is required. Server
// components keep using NEXT_PUBLIC_API_BASE_URL directly.
const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1";
const apiOrigin = apiBase.replace(/\/api\/v1\/?$/, "").replace(/\/+$/, "") || "http://localhost:8000";

const config: NextConfig = {
  reactStrictMode: true,
  async rewrites() {
    return [{ source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` }];
  },
};
export default config;
