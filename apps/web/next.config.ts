import type { NextConfig } from "next";
import { configuredApiOrigin } from "./lib/server-api-proxy";
import { browserAuthConfig, browserAuthEnabled } from "./lib/auth/config";

// Validate at build/start. The explicit app/api/v1/[...path] route performs
// streaming transport and production header filtering. An external rewrite would
// precede a dynamic catch-all route and bypass that filter.
configuredApiOrigin();
if (browserAuthEnabled()) browserAuthConfig();

const config: NextConfig = { reactStrictMode: true, output: "standalone", outputFileTracingRoot: __dirname };
export default config;
