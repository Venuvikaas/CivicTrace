import type { NextConfig } from "next";
import { configuredApiOrigin } from "./lib/server-api-proxy";

// Validate at build/start. The explicit app/api/v1/[...path] route performs
// streaming transport and production header filtering. An external rewrite would
// precede a dynamic catch-all route and bypass that filter.
configuredApiOrigin();

const config: NextConfig = { reactStrictMode: true };
export default config;
